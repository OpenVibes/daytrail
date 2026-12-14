package com.openvibes.daytrail

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.*
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.*
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import java.time.*
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

private val heat =
    listOf(Raised, Color(0xff483d30), Color(0xff705c44), Color(0xff987d59), Color(0xffbea079), Sand)

@Composable
fun CalendarScreen() {
    var kind by rememberSaveable { mutableStateOf("") }
    var who by rememberSaveable { mutableStateOf("") }
    val work = LocalWork.current
    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Heading("Calendar")
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Choices("Kind", kinds.associateWith { it }, kind) { kind = it }
            Choices("Made by", agents.keys.associateWith { it }, who) { who = it }
        }
        Fetch("calendar", mapOf("kind" to kind, "made_by" to who)) { raw ->
            val cal = remember(raw) { CalendarData(raw) }
            val months =
                generateSequence(YearMonth.from(cal.end)) { it.minusMonths(1) }
                    .takeWhile { it >= YearMonth.from(cal.start) }
                    .toList()
            Text(
                "${plural(cal.streak.optInt("current"),"day")} in a row · best ${plural(cal.streak.optInt("best"),"day")}"
            )
            Row(
                Modifier.padding(top = 6.dp, bottom = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Label("Less")
                heat.forEach { Spacer(Modifier.size(12.dp).background(it, Corner)) }
                Label("More")
            }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(months) { month ->
                    PanelBox {
                        Text(month.format(DateTimeFormatter.ofPattern("MMMM yyyy")), color = Sand)
                        Row(Modifier.fillMaxWidth()) {
                            listOf("M", "T", "W", "T", "F", "S", "S").forEach {
                                Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                                    Label(it)
                                }
                            }
                        }
                        val first = month.atDay(1)
                        val offset = first.dayOfWeek.value - 1
                        val cells = (offset + month.lengthOfMonth() + 6) / 7
                        val days =
                            (1..month.lengthOfMonth()).map(month::atDay).filter {
                                it >= cal.start && it <= cal.end
                            }
                        Box(Modifier.fillMaxWidth().height((cells * 38).dp)) {
                            Canvas(Modifier.fillMaxSize()) {
                                for (date in days) {
                                    val i = offset + date.dayOfMonth - 1
                                    val width = size.width / 7
                                    val height = size.height / cells
                                    drawRoundRect(
                                        heat[cal.levels[date] ?: 0],
                                        Offset(i % 7 * width + 2, i / 7 * height + 2),
                                        Size(width - 4, height - 4),
                                        CornerRadius(4.dp.toPx()),
                                    )
                                }
                            }
                            Column {
                                repeat(cells) { week ->
                                    Row(Modifier.weight(1f)) {
                                        repeat(7) { weekday ->
                                            val n = week * 7 + weekday - offset + 1
                                            val date =
                                                if (n in 1..month.lengthOfMonth()) month.atDay(n)
                                                else null
                                            val enabled = date != null && date in days
                                            Box(
                                                Modifier.weight(1f)
                                                    .fillMaxHeight()
                                                    .then(
                                                        if (enabled)
                                                            Modifier.clickable {
                                                                    work.go("day:$date")
                                                                }
                                                                .semantics {
                                                                    contentDescription =
                                                                        "$date, activity level ${cal.levels[date] ?: 0}"
                                                                }
                                                        else Modifier
                                                    ),
                                                contentAlignment = Alignment.Center,
                                            ) {
                                                if (enabled)
                                                    Label(
                                                        n.toString(),
                                                        if ((cal.levels[date] ?: 0) >= 3) Ground
                                                        else Ink,
                                                    )
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun Library() {
    val work = LocalWork.current
    var search by rememberSaveable { mutableStateOf("") }
    var term by remember { mutableStateOf("") }
    var kind by rememberSaveable { mutableStateOf("") }
    var sub by rememberSaveable { mutableStateOf("") }
    var device by rememberSaveable { mutableStateOf("") }
    var project by rememberSaveable { mutableStateOf("") }
    var who by rememberSaveable { mutableStateOf("") }
    LaunchedEffect(search) {
        delay(250)
        term = search.trim()
    }
    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Heading("Library")
        OutlinedTextField(
            search,
            { search = it },
            Modifier.fillMaxWidth(),
            singleLine = true,
            label = { Text("Search names, paths, captions") },
        )
        Fetch("items/facets") { facets ->
            Row(
                Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Choices("Kind", facets.obj("kinds").counts().keys.associateWith { it }, kind) {
                    kind = it
                    sub = ""
                }
                val subs =
                    facets
                        .obj("subkinds")
                        .counts()
                        .keys
                        .filter { kind.isEmpty() || it.startsWith("$kind.") }
                        .map { it.substringAfter('.') }
                        .distinct()
                Choices("Subkind", subs.associateWith { it }, sub) { sub = it }
                Choices(
                    "Computer",
                    facets.rows("devices").associate { it.str("id") to it.str("name") },
                    device,
                ) {
                    device = it
                }
                Choices("Project", facets.strings("projects").associateWith { it }, project) {
                    project = it
                }
                Choices("Made by", facets.obj("made_by").counts().keys.associateWith { it }, who) {
                    who = it
                }
            }
        }
        val params =
            mapOf(
                "q" to term,
                "kind" to kind,
                "subkind" to sub,
                "device" to device,
                "project" to project,
                "made_by" to who,
            )
        key(params) {
            var items by remember { mutableStateOf(listOf<Item>()) }
            var cursor by remember { mutableStateOf("") }
            var next by remember { mutableStateOf("") }
            var total by remember { mutableIntStateOf(0) }
            var error by remember { mutableStateOf("") }
            var busy by remember { mutableStateOf(true) }
            var retry by remember { mutableIntStateOf(0) }
            key(work.version) {
                LaunchedEffect(Unit) {
                    cursor = ""
                    next = ""
                }
                LaunchedEffect(cursor, retry) {
                    busy = true
                    error = ""
                    try {
                        val data = work.api.get("items", params + ("cursor" to cursor))
                        val page = data.rows("items").map(::Item)
                        items = if (cursor.isEmpty()) page else (items + page).distinctBy { it.id }
                        total = data.getInt("total")
                        next = data.str("next_cursor")
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        error = e.localizedMessage.orEmpty()
                    } finally {
                        busy = false
                    }
                }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (error.isNotEmpty()) {
                ActionError(error)
                TextButton(onClick = { retry++ }) { Text("Retry") }
            }
            Label(plural(total, "artefact"))
            LazyVerticalGrid(
                GridCells.Adaptive(140.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(items, key = { it.id }) { Thumb(it) }
                if (next.isNotBlank())
                    item(span = { GridItemSpan(maxLineSpan) }) {
                        OutlinedButton(onClick = { cursor = next }, enabled = !busy) {
                            Text("Load more")
                        }
                    }
            }
        }
    }
}

@Composable
fun ItemDetail(id: Int) {
    val clipboard = LocalClipboardManager.current
    Fetch("items/$id") { raw ->
        val item = remember(raw) { Item(raw.getJSONObject("item")) }
        val d = item.data
        Page {
            Heading(item.name)
            Photo(item.thumb, item.kind, Modifier.fillMaxWidth().height(160.dp), ContentScale.Fit)
            if (item.strip.isNotEmpty())
                Photo(
                    item.strip,
                    "Four video frames",
                    Modifier.fillMaxWidth().aspectRatio(5f),
                    ContentScale.Fit,
                )
            Maker(item.author)
            Label(d.str("made_by_evidence"))
            if (d.str("caption").isNotBlank()) Text(d.str("caption"))
            PanelBox {
                listOf("kind", "subkind", "device", "project", "made_at", "first_seen", "last_seen")
                    .forEach { field ->
                        if (d.str(field).isNotEmpty())
                            Text(
                                "${field.replace('_',' ').replaceFirstChar(Char::uppercase)} · ${if (field.endsWith("_at") || field.endsWith("_seen")) whenText(d.str(field)) else d.str(field)}"
                            )
                    }
                Label(
                    "${android.text.format.Formatter.formatShortFileSize(LocalContext.current,d.optLong("size"))} · ${if(d.optInt("copies")==1) "1 extra copy" else "${d.optInt("copies")} extra copies"}"
                )
                item.meta.keys().forEach { field ->
                    Label("${field.replace('_',' ')} · ${item.meta.str(field)}", Ink)
                }
            }
            Text(d.str("path"))
            OutlinedButton(onClick = { clipboard.setText(AnnotatedString(d.str("path"))) }) {
                Text("Copy path")
            }
            d.strings("copy_paths").forEach { Label(it) }
            item.session?.let {
                Heading("Session")
                SessionRow(it)
            }
        }
    }
}

@Composable
fun Agents() {
    var date by rememberSaveable { mutableStateOf("today") }
    Page {
        Heading("Agents")
        Fetch("agents/summary", mapOf("days" to "30")) { data ->
            Text("Last 30 days", color = Sand)
            val totals = data.obj("agents")
            totals.keys().forEach { name ->
                val row = totals.obj(name)
                PanelBox {
                    Maker(name)
                    Text(
                        "${plural(row.optInt("sessions"),"session")} · ${plural(row.optInt("prompts"),"prompt")} · ${plural(row.optInt("files_written"),"file")}"
                    )
                    Label(
                        "${tokens(row.optLong("tokens"))} tokens · ${plural(row.optInt("commits"),"commit")} · ${plural(row.optInt("artefacts"),"artefact")}"
                    )
                }
            }
        }
        Fetch("days/$date") { raw ->
            val day = LocalDate.parse(raw.str("day"))
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(onClick = { date = day.minusDays(1).toString() }) { Text("‹ Prev") }
                Text(day.toString())
                TextButton(onClick = { date = day.plusDays(1).toString() }) { Text("Next ›") }
            }
            val sessions = raw.rows("sessions")
            if (sessions.isEmpty()) Label("No sessions on this day")
            sessions.forEach { SessionRow(it) }
        }
    }
}
