package com.openvibes.daytrail

import android.app.DatePickerDialog
import androidx.compose.foundation.*
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.geometry.*
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.*
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
fun Today(selected: String, onDay: (String) -> Unit) {
    val work = LocalWork.current
    val c = LocalContext.current
    Fetch("days/$selected") { raw ->
        val day = remember(raw) { Day(raw) }
        val date = day.date
        var entry by remember { mutableStateOf(false) }
        val change = { offset: Long -> onDay(date.plusDays(offset).toString()) }
        Box(
            Modifier.pointerInput(date) {
                var dx = 0f
                detectHorizontalDragGestures(
                    onDragStart = { dx = 0f },
                    onDragEnd = {
                        if (dx > 64.dp.toPx()) change(-1) else if (dx < -64.dp.toPx()) change(1)
                    },
                ) { _, amount ->
                    dx += amount
                }
            }
        ) {
            Page {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    TextButton(onClick = { change(-1) }) { Text("‹ Prev") }
                    TextButton(
                        onClick = {
                            DatePickerDialog(
                                    c,
                                    { _, y, m, d -> onDay(LocalDate.of(y, m + 1, d).toString()) },
                                    date.year,
                                    date.monthValue - 1,
                                    date.dayOfMonth,
                                )
                                .show()
                        }
                    ) {
                        Text(date.format(DateTimeFormatter.ofPattern("EEE, d MMM yyyy")))
                    }
                    TextButton(onClick = { change(1) }) { Text("Next ›") }
                }
                Label(
                    if (raw.optBoolean("is_today")) "TODAY" else raw.str("weekday").uppercase(),
                    Sand,
                )
                Heading(day.headline)
                if (raw.str("story").isNotBlank()) Text(raw.str("story"))
                val stats =
                    listOf(
                        "artefacts",
                        "commits",
                        "lines_added",
                        "lines_removed",
                        "files_touched",
                        "sessions",
                        "projects",
                        "bytes",
                    )
                stats.chunked(2).forEach { pair ->
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        pair.forEach { k ->
                            val value = day.stats.optLong(k)
                            PanelBox(Modifier.weight(1f)) {
                                Label(k.replace('_', ' ').replaceFirstChar(Char::uppercase))
                                Text(
                                    if (k == "bytes")
                                        android.text.format.Formatter.formatShortFileSize(c, value)
                                    else value.toString(),
                                    style = MaterialTheme.typography.headlineSmall,
                                    color =
                                        when (k) {
                                            "lines_added" -> Added
                                            "lines_removed" -> Removed
                                            else -> Ink
                                        },
                                )
                                Label(
                                    if (k == "bytes")
                                        delta(value, day.previous.optLong(k)) {
                                            android.text.format.Formatter.formatShortFileSize(c, it)
                                        }
                                    else delta(value, day.previous.optLong(k))
                                )
                                Label(averageDelta(value, day.average.optDouble(k, 0.0)))
                            }
                        }
                    }
                }
                Attribution(day.stats)
                ActivityStrip(raw.obj("hourly"))
                Fetch("changes", mapOf("scan" to "last")) { ChangeCard(Changes(it)) }
                Heading("Projects")
                if (raw.rows("projects").isEmpty()) Label("No active projects")
                raw.rows("projects").forEach { project ->
                    PanelBox {
                        TextButton(onClick = { work.go("project:${project.getInt("id")}") }) {
                            Text(project.str("name"))
                        }
                        if (project.str("summary").isNotBlank()) Text(project.str("summary"))
                        Label(
                            "${plural(project.optInt("commits"),"commit")} · ${plural(project.optInt("artefacts"),"artefact")}"
                        )
                        project.strings("commit_subjects").forEach { Label("• $it", Ink) }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            project.rows("thumbs").forEach {
                                Photo(
                                    it.str("thumb_url"),
                                    "Project artefact",
                                    Modifier.size(48.dp).clickable { work.item(it.getInt("id")) },
                                )
                            }
                        }
                    }
                }
                Heading("Artefacts · ${raw.optInt("artefacts_total")}")
                Gallery(day.items)
                Heading("Agent sessions")
                if (raw.rows("sessions").isEmpty()) Label("No sessions")
                raw.rows("sessions").forEach { SessionRow(it) }
                Heading("Work log")
                raw.rows("entries").forEach { e ->
                    PanelBox {
                        Text(e.str("title"))
                        Label(
                            listOf(e.str("by"), e.str("project"))
                                .filter(String::isNotBlank)
                                .joinToString(" · ")
                        )
                        if (e.str("details").isNotEmpty()) Text(e.str("details"))
                    }
                }
                OutlinedButton(onClick = { entry = true }) { Text("Add work-log entry") }
                Row(Modifier.horizontalScroll(rememberScrollState())) {
                    listOf("projects", "computers", "settings").forEach {
                        TextButton(onClick = { work.go(it) }) {
                            Text(it.replaceFirstChar(Char::uppercase))
                        }
                    }
                }
            }
        }
        if (entry) EntryDialog(date) { entry = false }
    }
}

@Composable
private fun Attribution(stats: JSONObject) {
    var mode by remember { mutableStateOf("All") }
    val files = stats.obj("by_made_by").counts()
    val commits = stats.obj("commits_by").counts()
    val values =
        agents.keys
            .associateWith {
                (if (mode != "Commits") files[it] ?: 0 else 0) +
                    (if (mode != "Files") commits[it] ?: 0 else 0)
            }
            .filterValues { it > 0 }
    PanelBox {
        Heading("Who made it")
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("All", "Files", "Commits").forEach {
                FilterChip(mode == it, { mode = it }, label = { Text(it) })
            }
        }
        Row(Modifier.fillMaxWidth().height(10.dp).background(Raised, Corner)) {
            values.forEach { (name, v) ->
                Spacer(
                    Modifier.fillMaxHeight().weight(v.toFloat()).background(agents.getValue(name))
                )
            }
        }
        if (values.isEmpty()) Label("No activity")
        values.forEach { (name, v) ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Maker(name)
                Label(v.toString())
            }
        }
    }
}

@Composable
private fun ActivityStrip(hourly: JSONObject) {
    val rows =
        agents.mapNotNull { (k, color) ->
            hourly.optJSONArray(k)?.let { a -> color to List(24) { a.optInt(it) } }
        }
    val totals = List(24) { h -> rows.sumOf { it.second[h] } }
    PanelBox {
        Heading("24-hour activity")
        Canvas(
            Modifier.fillMaxWidth().height(48.dp).semantics {
                contentDescription = totals.mapIndexed { i, n -> "$i hours: $n" }.joinToString()
            }
        ) {
            val width = size.width / 24
            val unit = size.height / (totals.maxOrNull()?.coerceAtLeast(1) ?: 1)
            for (h in 0..23) {
                var y = size.height
                drawRect(Raised, Offset(h * width, 0f), Size(width * .8f, size.height))
                rows.forEach { (color, hours) ->
                    val height = unit * hours[h]
                    y -= height
                    drawRect(color, Offset(h * width, y), Size(width * .8f, height))
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            listOf("00", "06", "12", "18", "24").forEach { Label(it) }
        }
    }
}

@Composable
private fun ChangeCard(changes: Changes) {
    var open by remember { mutableStateOf(false) }
    val work = LocalWork.current
    PanelBox {
        TextButton(onClick = { open = !open }) { Text("Since last scan  ${if(open) "▴" else "▾"}") }
        val t = changes.totals
        Text(
            "${t.optInt("added")} new · ${t.optInt("changed")} changed · ${t.optInt("removed")} removed"
        )
        if (open)
            changes.devices.forEach { device ->
                Text(device.str("device"), color = Sand)
                device.rows("projects").forEach { p ->
                    Label(p.str("project").ifBlank { "Loose files" })
                    listOf("added", "changed", "removed").forEach { state ->
                        p.rows(state).forEach { i ->
                            TextButton(onClick = { work.item(i.getInt("id")) }) {
                                Text("$state · ${i.str("name")}")
                            }
                        }
                    }
                }
            }
    }
}

@Composable
private fun EntryDialog(date: LocalDate, close: () -> Unit) {
    val work = LocalWork.current
    val scope = rememberCoroutineScope()
    var title by remember { mutableStateOf("") }
    var details by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { if (!busy) close() },
        title = { Text("Log work · $date") },
        text = {
            Column {
                OutlinedTextField(title, { title = it }, label = { Text("Title") })
                OutlinedTextField(details, { details = it }, label = { Text("Details") })
                ActionError(error)
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy && title.isNotBlank(),
                onClick = {
                    busy = true
                    scope.launch {
                        try {
                            work.api.write(
                                "entries",
                                json(
                                    "title" to title.trim(),
                                    "details" to details,
                                    "day" to date.toString(),
                                ),
                            )
                            work.refresh()
                            close()
                        } catch (e: Exception) {
                            error = e.localizedMessage.orEmpty()
                        } finally {
                            busy = false
                        }
                    }
                },
            ) {
                Text("Save")
            }
        },
        dismissButton = { TextButton(onClick = close, enabled = !busy) { Text("Cancel") } },
    )
}
