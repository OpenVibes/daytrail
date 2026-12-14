package com.openvibes.daytrail

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import coil.ImageLoader
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

val Ground = Color(0xff0f0e0c)
val Panel = Color(0xff171513)
val Raised = Color(0xff1e1c19)
val Line = Color(0xff2a2723)
val Ink = Color(0xffede8e0)
val Muted = Color(0xff9a938a)
val Sand = Color(0xffe3c08d)
val Added = Color(0xff7bd88f)
val Removed = Color(0xffe5786d)
val Corner = RoundedCornerShape(8.dp)
val agents =
    linkedMapOf(
        "you" to Sand,
        "claude" to Color(0xffd9896a),
        "codex" to Color(0xff8fb3ff),
        "gemini" to Color(0xff7fd1c7),
        "agy" to Color(0xffb9a3e8),
        "opencode" to Color(0xffc9c27a),
        "unknown" to Color(0xff6f6a63),
    )
val kinds = listOf("video", "image", "app", "document", "audio", "model", "3d", "archive", "data")

@Composable
fun Theme(content: @Composable () -> Unit) =
    MaterialTheme(
        colorScheme =
            darkColorScheme(
                primary = Sand,
                onPrimary = Ground,
                secondary = Sand,
                background = Ground,
                surface = Panel,
                onSurface = Ink,
                onBackground = Ink,
                onSurfaceVariant = Muted,
                outline = Line,
                surfaceVariant = Raised,
                secondaryContainer = Raised,
                onSecondaryContainer = Sand,
                error = Removed,
            ),
        shapes =
            Shapes(
                extraSmall = Corner,
                small = Corner,
                medium = Corner,
                large = Corner,
                extraLarge = Corner,
            ),
        content = content,
    )

class Workspace(
    val api: Api,
    val store: Store,
    val images: ImageLoader,
    val go: (String) -> Unit,
    val item: (Int) -> Unit,
    val scan: (Int?) -> Unit,
    val logout: () -> Unit,
) {
    var version by mutableIntStateOf(0)

    fun refresh() {
        version++
    }
}

val LocalWork = staticCompositionLocalOf<Workspace> { error("Sign in first") }

@Composable
fun Heading(text: String) =
    Text(text, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)

@Composable
fun Label(text: String, color: Color = Muted) =
    Text(text, color = color, style = MaterialTheme.typography.bodySmall)

@Composable
fun PanelBox(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(Corner)
            .background(Panel)
            .border(1.dp, Line, Corner)
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
        content = content,
    )
}

@Composable
fun Page(content: @Composable ColumnScope.() -> Unit) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
        content = content,
    )
}

@Composable
fun Choices(label: String, options: Map<String, String>, choice: String, select: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        FilterChip(
            selected = choice.isNotEmpty(),
            onClick = { open = true },
            label = { Text(options[choice]?.let { "$label · $it" } ?: label) },
        )
        DropdownMenu(open, { open = false }, Modifier.heightIn(max = 340.dp)) {
            DropdownMenuItem(
                text = { Text("All") },
                onClick = {
                    open = false
                    select("")
                },
            )
            options.forEach { (id, name) ->
                DropdownMenuItem(
                    text = { Text(name) },
                    onClick = {
                        open = false
                        select(id)
                    },
                )
            }
        }
    }
}

@Composable
fun Fetch(
    path: String,
    params: Map<String, String> = emptyMap(),
    content: @Composable (JSONObject) -> Unit,
) {
    val work = LocalWork.current
    var data by remember(work, path, params) { mutableStateOf<JSONObject?>(null) }
    var error by remember(work, path, params) { mutableStateOf("") }
    LaunchedEffect(work, path, params, work.version) {
        try {
            data = work.api.get(path, params)
            error = ""
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Could not load this page"
        }
    }
    Column {
        if (error.isNotEmpty()) {
            Text(error, color = Removed)
            TextButton(onClick = work::refresh) { Text("Retry") }
        }
        data?.let { content(it) }
            ?: if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth()) else Unit
    }
}

@Composable
fun Photo(
    path: String,
    description: String,
    modifier: Modifier,
    fit: ContentScale = ContentScale.Crop,
) {
    val work = LocalWork.current
    Box(modifier.clip(Corner).background(Raised), contentAlignment = Alignment.Center) {
        if (path.isBlank()) Label(description)
        else
            AsyncImage(
                model = work.api.imageUrl(path),
                imageLoader = work.images,
                contentDescription = description,
                contentScale = fit,
                modifier = Modifier.fillMaxSize(),
            )
    }
}

@Composable
fun Maker(name: String) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Spacer(Modifier.size(8.dp).background(agents[name] ?: Muted, RoundedCornerShape(50)))
        Label(name)
    }
}

@Composable
fun Thumb(item: Item, modifier: Modifier = Modifier) {
    val work = LocalWork.current
    Column(
        modifier.clip(Corner).background(Panel).clickable { work.item(item.id) }.padding(6.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Box {
            Photo(item.thumb, item.kind, Modifier.fillMaxWidth().aspectRatio(1.55f))
            val badge =
                listOf(
                        item.kind,
                        item.subkind.takeUnless { it == item.kind }.orEmpty(),
                        item.meta.str("version"),
                        if (item.meta.has("duration"))
                            "${shortNumber(item.meta.optDouble("duration"))}s"
                        else "",
                    )
                    .filter(String::isNotBlank)
            Box(
                Modifier.align(Alignment.BottomStart)
                    .background(Ground, Corner)
                    .padding(horizontal = 5.dp)
            ) {
                Label(badge.joinToString(" · "), Sand)
            }
        }
        Text(
            item.name,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            style = MaterialTheme.typography.bodyMedium,
        )
        Maker(item.author)
    }
}

@Composable
fun Gallery(items: List<Item>) {
    if (items.isEmpty()) Label("No artefacts")
    else
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(items, key = { it.id }) { Thumb(it, Modifier.width(152.dp)) }
        }
}

@Composable
fun SessionRow(s: JSONObject) {
    var open by remember(s.str("id")) { mutableStateOf(false) }
    PanelBox(Modifier.clickable { open = !open }) {
        Maker(s.str("agent"))
        Text(s.str("title").ifBlank { "Untitled session" }, fontWeight = FontWeight.Medium)
        Label(
            listOf(
                    s.str("project"),
                    s.str("device"),
                    plural(s.strings("files_written").size, "file"),
                )
                .filter(String::isNotBlank)
                .joinToString(" · ")
        )
        if (open) {
            Label("${whenText(s.str("started_at"))} — ${whenText(s.str("ended_at"))}")
            s.strings("files_written").forEach { Label(it, Ink) }
        }
    }
}

@Composable
fun ActionError(error: String) {
    if (error.isNotBlank()) Text(error, color = Removed)
}
