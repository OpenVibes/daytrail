package com.openvibes.daytrail

import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import okhttp3.Request
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Opt in only while the disposable loopback demo is running. */
class DemoIntegrationTest {
    @Test
    fun loginBrowseStreamScanAndLogout() {
        assumeTrue(System.getenv("DAYTRAIL_TEST_DEMO") == "1")
        runBlocking {
            val server = Api.normalize("http://127.0.0.1:8942")
            val public = Api(server)
            assertFalse(public.get("auth/state").getBoolean("needs_owner"))
            val login =
                public.write(
                    "auth/login",
                    json(
                        "email" to "demo@example.com",
                        "password" to "demo-password-1",
                        "device" to "Android demo test",
                    ),
                )
            val api = Api(server, login.getString("token"))
            try {
                val day = Day(api.get("days/today"))
                assertEquals(day.date, CalendarData(api.get("calendar")).end)
                assertTrue(api.get("items/facets").obj("kinds").has("video"))
                val item =
                    Item(
                        api.get("items", mapOf("kind" to "video", "limit" to "1"))
                            .rows("items")
                            .single()
                    )
                val detail = Item(api.get("items/${item.id}").getJSONObject("item"))
                for (path in listOf(detail.strip, "/api/v1/items/${item.id}/strip")) {
                    val request = Request.Builder().url(api.imageUrl(path)!!).build()
                    api.mediaClient.newCall(request).execute().use {
                        assertEquals(200, it.code)
                        assertEquals("image/jpeg", it.header("Content-Type"))
                    }
                }
                val device =
                    api.get("devices").rows("devices").first { it.str("scanner_version") == "demo" }
                val deviceId = device.getInt("id")
                val before =
                    api.get("scans", mapOf("device" to deviceId.toString())).rows("scans").maxOf {
                        it.getInt("id")
                    }
                val types = mutableSetOf<String>()
                val finish = async {
                    withTimeout(20000) {
                        api.stream()
                            .filter { it.optInt("device_id") == deviceId }
                            .onEach { types.add(it.str("type")) }
                            .first { it.str("type") == "scan.finished" }
                    }
                }
                // A successful GET after the listener starts allows its HTTP handshake to complete.
                delay(400)
                val receipt =
                    api.write("scans/request", json("device_ids" to JSONArray(listOf(deviceId))))
                val at = receipt.rows("devices").single().str("scan_requested_at")
                val event = finish.await()
                val history = api.get("scans", mapOf("device" to deviceId.toString())).rows("scans")
                val scan = requestedScan(history, before, at)
                assertEquals(event.getInt("scan_id"), scan!!.getInt("id"))
                assertTrue(
                    types.containsAll(listOf("scan.started", "scan.progress", "scan.finished"))
                )
                assertEquals(event.obj("counts").getInt("added"), scanResult(listOf(scan))!!.added)
            } finally {
                api.write("auth/logout")
            }
        }
    }
}
