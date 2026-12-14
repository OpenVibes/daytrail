package com.openvibes.daytrail

import java.time.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class DaytrailTest {
    private fun fixture(name: String) =
        JSONObject(javaClass.getResource("/$name.json")!!.readText())

    @Test
    fun demoDay() {
        val day = Day(fixture("day"))
        assertEquals(day.data.getInt("artefacts_total"), day.items.size)
        assertEquals(14, day.stats.getInt("commits"))
        assertEquals(day.date.minusDays(1).toString(), day.data.obj("previous").str("day"))
        assertEquals(4.14, day.average.getDouble("artefacts"), 0.001)
        assertEquals(24, day.data.obj("hourly").getJSONArray("you").length())
        assertTrue(day.headline.isNotBlank())
        assertTrue(day.data.rows("sessions").any { it.strings("files_written").isNotEmpty() })
    }

    @Test
    fun demoCalendar() {
        val raw = fixture("calendar")
        val calendar = CalendarData(raw)
        assertEquals(
            365,
            java.time.temporal.ChronoUnit.DAYS.between(calendar.start, calendar.end) + 1,
        )
        assertEquals(4, calendar.levels[calendar.end])
        assertEquals(12, calendar.streak.getInt("best"))
        val days = raw.rows("days")
        val scores = days.map { it.getDouble("score") }
        days.forEach { assertEquals(it.getInt("level"), heatLevel(it.getDouble("score"), scores)) }
    }

    @Test
    fun demoChanges() {
        val changes = Changes(fixture("changes"))
        assertEquals(5, changes.totals.getInt("added"))
        val added =
            changes.devices.flatMap { it.rows("projects") }.flatMap { it.rows("added") }.map(::Item)
        assertEquals(5, added.size)
        assertEquals(2, changes.devices.size)
    }

    @Test
    fun demoVideoDetail() {
        val item = Item(fixture("item").getJSONObject("item"))
        assertEquals("video", item.kind)
        assertEquals(1920, item.meta.getInt("width"))
        assertTrue(item.thumb.startsWith("/api/v1/items/"))
        assertTrue(item.strip.contains("/strip?"))
        assertEquals("codex", item.session!!.str("agent"))
        assertTrue(item.data.str("first_seen").endsWith("Z"))
    }

    @Test
    fun demoComputers() {
        val devices = fixture("devices").rows("devices").map(::Computer)
        assertEquals(2, devices.size)
        assertTrue(devices.all { it.online })
        assertEquals(setOf("mac", "linux"), devices.map { it.data.str("os") }.toSet())
        assertTrue(devices.all { it.lastScan?.str("status") == "done" })
    }

    @Test
    fun optionalMediaAndSession() {
        val d =
            json(
                "id" to 4,
                "kind" to "video",
                "name" to "Example",
                "has_strip" to true,
                "thumb_url" to JSONObject.NULL,
            )
        val item = Item(d)
        assertTrue(item.thumb.isEmpty())
        assertNull(item.session)
        assertEquals("/api/v1/items/4/strip", item.strip)
    }

    @Test
    fun heatmapUsesNonzeroRankAndHandlesTies() {
        val scores = listOf(0.0, 1.0, 2.0, 2.0, 4.0, 5.0)
        assertEquals(listOf(0, 1, 3, 3, 4, 5), scores.map { heatLevel(it, scores) })
        assertEquals(0, heatLevel(1.0, emptyList()))
    }

    @Test
    fun deltas() {
        assertEquals("+3 vs yesterday", delta(7, 4))
        assertEquals("-2 vs yesterday", delta(2, 4))
        assertEquals("0 vs yesterday", delta(0, 0))
        assertEquals("+367 MB vs yesterday", delta(416_000_000, 49_000_000) { "${it / 1_000_000} MB" })
        assertEquals("2× your average", averageDelta(10, 5.0))
        assertEquals("0.5× your average", averageDelta(2, 4.0))
        assertEquals("7-day average 0", averageDelta(1, 0.0))
    }

    @Test
    fun summaryUsesActualCounts() {
        assertEquals(
            "3 videos · 2 apps · 41 commits",
            eveningSummary(json("by_kind" to json("video" to 3, "app" to 2), "commits" to 41)),
        )
        assertEquals("1 session", eveningSummary(json("sessions" to 1)))
        assertEquals("No activity recorded today.", eveningSummary(JSONObject()))
    }

    private fun scan(
        id: Int,
        trigger: String,
        status: String,
        at: String = "2026-01-02T12:00:01Z",
    ) =
        json(
            "id" to id,
            "trigger" to trigger,
            "status" to status,
            "started_at" to at,
            "counts" to json("added" to 3, "changed" to 1),
        )

    @Test
    fun onlyFirstMatchingRequestedScanCounts() {
        val scans =
            listOf(
                scan(13, "button", "done"),
                scan(12, "button", "running"),
                scan(11, "schedule", "done"),
                scan(10, "button", "done"),
            )
        assertNull(requestedScan(scans, 10, ""))
        scans[1].put("status", "done")
        assertEquals(12, requestedScan(scans, 10, "")!!.getInt("id"))
        assertNull(requestedScan(scans, 10, "2026-01-03T00:00:00Z"))
    }

    @Test
    fun completionWaitsForEveryRequestedDevice() {
        val done = scan(2, "button", "done")
        assertNull(scanResult(emptyList()))
        assertNull(scanResult(listOf(done, null)))
        assertEquals(
            "Scan done: 6 new things on 2 computers",
            scanResult(listOf(done, done))!!.message,
        )
        val partial = scanResult(listOf(done, scan(3, "button", "failed")))!!
        assertEquals(1, partial.failed)
        assertEquals("3 new · 1 changed · 1 failed", partial.short)
    }

    @Test
    fun nextEveningUsesLocalWallTimeAcrossClockChange() {
        val now = ZonedDateTime.parse("2026-03-07T21:00:00-05:00[America/New_York]")
        val next = nextEvening(now, 1260)
        assertEquals(LocalTime.of(21, 0), next.toLocalTime())
        assertEquals(23, Duration.between(now, next).toHours())
        assertEquals(now.toLocalDate(), nextEvening(now.minusHours(2), 1260).toLocalDate())
    }

    @Test
    fun boundsLiveWaitWithoutLosingOfflineQueue() {
        val now = Instant.parse("2026-01-02T12:00:00Z")
        val row =
            json(
                "online" to true,
                "scan_requested_at" to now.toString(),
                "scan_wait_until" to now.plusSeconds(60).toString(),
            )
        assertTrue(liveScan(row, now))
        assertFalse(liveScan(row, now.plusSeconds(61)))
        row.put("online", false)
        assertFalse(liveScan(row, now))
    }

    @Test
    fun installCommandQuotesValuesAndSelectsMacRunner() {
        val command = installLine("https://example.invalid", "example-key", "mac")
        assertTrue(command.contains("'https://example.invalid/scanner.py'"))
        assertTrue(
            command.contains(
                "/usr/bin/python3 ~/.local/bin/daytrail-scan login 'https://example.invalid'"
            )
        )
        assertTrue(command.endsWith("install-service"))
    }

    @Test
    fun localTimesAndTokens() {
        val zone = ZoneId.of("Asia/Kolkata")
        val today = LocalDate.of(2026, 12, 15)
        assertEquals("Today 04:03", whenText("2026-12-14T22:33:16Z", zone, today))
        assertEquals("Yesterday 09:00", whenText("2026-12-14T03:30:00Z", zone, today))
        assertEquals("2 Dec 05:30", whenText("2026-12-02T00:00:00Z", zone, today))
        assertEquals("16 Dec 2025", whenText("2025-12-16T00:00:00Z", zone, today))
        assertEquals("No completed scan", whenText("No completed scan", zone, today))
        assertEquals("", whenText("", zone, today))
        assertEquals("950", tokens(950))
        assertEquals("12.4K", tokens(12_400))
        assertEquals("1.8M", tokens(1_786_000))
        assertEquals("2M", tokens(2_000_000))
    }
}
