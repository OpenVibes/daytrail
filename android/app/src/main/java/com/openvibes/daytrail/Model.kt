package com.openvibes.daytrail

import java.time.Instant
import java.time.LocalDate
import java.util.Locale
import kotlin.math.ceil
import org.json.JSONObject

fun JSONObject.str(key: String) = if (isNull(key)) "" else getString(key)

fun JSONObject.obj(key: String): JSONObject = optJSONObject(key) ?: JSONObject()

fun JSONObject.rows(key: String): List<JSONObject> {
    val a = optJSONArray(key) ?: return emptyList()
    return List(a.length()) { a.getJSONObject(it) }
}

fun JSONObject.strings(key: String): List<String> {
    val a = optJSONArray(key) ?: return emptyList()
    return List(a.length()) { a.getString(it) }
}

fun JSONObject.counts() = keys().asSequence().associateWith { optInt(it) }

fun json(vararg fields: Pair<String, Any>) =
    JSONObject().apply { fields.forEach { put(it.first, it.second) } }

fun plural(n: Int, label: String) = "$n $label" + if (n == 1) "" else "s"

/** "Today 04:03", "Yesterday 22:33", "14 Dec 22:33" or "14 Dec 2025" in the phone's zone; the text itself if it isn't a timestamp. */
fun whenText(iso: String, zone: java.time.ZoneId = java.time.ZoneId.systemDefault(), today: LocalDate = LocalDate.now(zone)): String {
    if (iso.isBlank()) return ""
    val t = runCatching { Instant.parse(iso).atZone(zone) }.getOrNull() ?: return iso
    val hm = String.format(Locale.ROOT, "%02d:%02d", t.hour, t.minute)
    val d = t.toLocalDate()
    val mon = d.month.getDisplayName(java.time.format.TextStyle.SHORT, Locale.ENGLISH)
    return when {
        d == today -> "Today $hm"
        d == today.minusDays(1) -> "Yesterday $hm"
        d.year == today.year -> "${d.dayOfMonth} $mon $hm"
        else -> "${d.dayOfMonth} $mon ${d.year}"
    }
}

/** 950 -> "950", 12_400 -> "12.4K", 1_786_000 -> "1.8M". */
fun tokens(n: Long): String = when {
    n >= 1_000_000 -> "${shortNumber(n / 1_000_000.0)}M"
    n >= 1_000 -> "${shortNumber(n / 1_000.0)}K"
    else -> "$n"
}

data class Item(val data: JSONObject) {
    val id = data.getInt("id")
    val name = data.getString("name")
    val kind = data.getString("kind")
    val subkind = data.str("subkind")
    val author = data.str("made_by")
    val meta = data.obj("meta")
    val thumb =
        data.str("thumb_url").ifBlank {
            if (data.optBoolean("has_thumb")) "/api/v1/items/$id/thumb" else ""
        }
    val strip =
        data.str("strip_url").ifBlank {
            if (data.optBoolean("has_strip")) "/api/v1/items/$id/strip" else ""
        }
    val session = data.optJSONObject("session")
}

data class Day(val data: JSONObject) {
    val date = LocalDate.parse(data.getString("day"))
    val headline = data.getString("headline")
    val stats = data.getJSONObject("stats")
    val previous = data.getJSONObject("previous").getJSONObject("stats")
    val average = data.getJSONObject("average7")
    val items = data.rows("artefacts").map(::Item)
}

fun heatLevel(score: Double, scores: List<Double>): Int {
    val nonzero = scores.filter { it > 0 }
    if (score <= 0 || nonzero.isEmpty()) return 0
    return ceil(5.0 * nonzero.count { it <= score } / nonzero.size).toInt().coerceIn(1, 5)
}

class CalendarData(data: JSONObject) {
    val end = LocalDate.parse(data.getString("to"))
    val start = LocalDate.parse(data.getString("from"))
    val streak = data.getJSONObject("streak")
    private val days = data.rows("days")
    private val scores = days.map { it.getDouble("score") }
    val levels =
        days.associate {
            LocalDate.parse(it.getString("day")) to
                (if (it.has("level")) it.getInt("level").coerceIn(0, 5)
                else heatLevel(it.getDouble("score"), scores))
        }
}

class Changes(data: JSONObject) {
    val totals = data.getJSONObject("totals")
    val devices = data.rows("devices")
}

data class Computer(val data: JSONObject) {
    val id = data.getInt("id")
    val name = data.getString("name")
    val online = data.getBoolean("online")
    val lastScan = data.optJSONObject("last_scan")
}

fun shortNumber(n: Double): String = String.format(Locale.ROOT, "%.1f", n).removeSuffix(".0")

fun delta(value: Long, yesterday: Long, show: (Long) -> String = Long::toString): String {
    val diff = value - yesterday
    return (if (diff > 0) "+" else if (diff < 0) "-" else "") + show(kotlin.math.abs(diff)) + " vs yesterday"
}

fun averageDelta(value: Long, mean: Double): String =
    when {
        mean > 0 -> "${shortNumber(value / mean)}× your average"
        value == 0L -> "At your average"
        else -> "7-day average 0"
    }

fun eveningSummary(stats: JSONObject): String {
    val kinds = stats.obj("by_kind").counts()
    val labels =
        listOf("video", "app", "image", "document", "audio", "model", "3d", "archive", "data")
    val parts =
        labels
            .mapNotNull { k ->
                kinds[k]
                    ?.takeIf { it > 0 }
                    ?.let {
                        plural(
                            it,
                            when (k) {
                                "data" -> "data file"
                                "3d" -> "3D file"
                                else -> k
                            },
                        )
                    }
            }
            .toMutableList()
    if (stats.optInt("commits") > 0) parts += plural(stats.getInt("commits"), "commit")
    if (parts.isEmpty() && stats.optInt("sessions") > 0)
        parts += plural(stats.getInt("sessions"), "session")
    return parts.joinToString(" · ").ifEmpty { "No activity recorded today." }
}

// A request is device-scoped. Scans from before the request, scheduled scans,
// and running scans cannot complete it. Oldest matching button scan wins.
fun requestedScan(history: List<JSONObject>, afterId: Int, requestedAt: String): JSONObject? =
    history
        .filter {
            it.getInt("id") > afterId &&
                it.str("trigger") == "button" &&
                (requestedAt.isEmpty() || it.str("started_at") >= requestedAt)
        }
        .minByOrNull { it.getInt("id") }
        ?.takeIf { it.str("status") in setOf("done", "failed") }

data class ScanResult(val added: Int, val changed: Int, val devices: Int, val failed: Int) {
    val short = "$added new · $changed changed" + if (failed > 0) " · $failed failed" else ""
    val message =
        "Scan done: ${plural(added, "new thing")} on ${plural(devices - failed, "computer")}" +
            if (failed > 0) " · $failed failed" else ""
}

fun scanResult(scans: List<JSONObject?>): ScanResult? {
    if (scans.isEmpty() || scans.any { it == null }) return null
    val done = scans.filterNotNull().filter { it.str("status") == "done" }
    return ScanResult(
        done.sumOf { it.obj("counts").optInt("added") },
        done.sumOf { it.obj("counts").optInt("changed") },
        scans.size,
        scans.size - done.size,
    )
}

fun liveScan(device: JSONObject, now: Instant): Boolean {
    if (!device.optBoolean("online")) return false
    if (!device.optBoolean("scanning") && device.str("scan_requested_at").isEmpty()) return false
    if (!device.has("scan_wait_until")) return true // Older v1 servers omit the bound.
    return runCatching { Instant.parse(device.str("scan_wait_until")).isAfter(now) }
        .getOrDefault(false)
}
