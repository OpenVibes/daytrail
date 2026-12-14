package com.openvibes.daytrail

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.*
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import coil.ImageLoader
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.retryWhen
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private var launch by mutableStateOf<Intent?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) launch = intent
        setContent {
            Theme {
                Surface(modifier = Modifier.fillMaxSize(), color = Ground) {
                    val store = remember { Store(this) }
                    var api by remember { mutableStateOf(store.api()) }
                    var prompt by rememberSaveable { mutableStateOf(false) }
                    val permission =
                        rememberLauncherForActivityResult(
                            ActivityResultContracts.RequestPermission()
                        ) {}
                    if (api == null)
                        SignIn(store, launch) { server, result ->
                            store.save(server, result)
                            api = store.api()
                            prompt =
                                Build.VERSION.SDK_INT >= 33 &&
                                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                                        PackageManager.PERMISSION_GRANTED
                        }
                    else
                        key(api) {
                            Home(api!!, store, launch, { launch = null }) {
                                Jobs.stop(this)
                                store.clear()
                                api = null
                                launch = null
                            }
                        }
                    if (prompt && api != null)
                        AlertDialog(
                            onDismissRequest = { prompt = false },
                            title = { Text("Daytrail notifications") },
                            text = {
                                Text("Get scan results and your evening summary on this phone.")
                            },
                            confirmButton = {
                                TextButton(
                                    onClick = {
                                        prompt = false
                                        permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                                    }
                                ) {
                                    Text("Allow notifications")
                                }
                            },
                            dismissButton = {
                                TextButton(onClick = { prompt = false }) { Text("Later") }
                            },
                        )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        launch = intent
    }
}

@Composable
private fun SignIn(store: Store, intent: Intent?, signed: (String, JSONObject) -> Unit) {
    var server by rememberSaveable { mutableStateOf(store.server) }
    var email by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var owner by remember(server) { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(server) {
        delay(450)
        owner =
            runCatching { Api(Api.normalize(server)).get("auth/state").getBoolean("needs_owner") }
                .getOrDefault(false)
    }
    suspend fun submit(create: Boolean) {
        busy = true
        error = ""
        try {
            val base = Api.normalize(server)
            val api = Api(base)
            if (api.get("auth/state").getBoolean("needs_owner") && !create) {
                owner = true
                return
            }
            val body = json("email" to email.trim(), "password" to password)
            if (!create) body.put("device", "Daytrail Android")
            signed(base, api.write(if (create) "auth/register" else "auth/login", body))
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Sign-in failed"
        } finally {
            busy = false
        }
    }
    LaunchedEffect(intent) {
        if (BuildConfig.DEBUG && intent?.hasExtra("test_server") == true) {
            server = intent.getStringExtra("test_server").orEmpty()
            email = intent.getStringExtra("test_email").orEmpty()
            password = intent.getStringExtra("test_password").orEmpty()
            if (email.isNotBlank() && password.isNotEmpty()) submit(false)
        }
    }
    Page {
        Spacer(Modifier.height(40.dp))
        Heading("Daytrail")
        Text("Every day leaves a trail.", color = Sand)
        PanelBox {
            Text(
                if (owner) "Create the owner account" else "Sign in to your server",
                style = MaterialTheme.typography.titleMedium,
            )
            OutlinedTextField(
                server,
                { server = it },
                Modifier.fillMaxWidth(),
                singleLine = true,
                label = { Text("Server address") },
                placeholder = { Text("http://100.64.0.1:8940") },
            )
            OutlinedTextField(
                email,
                { email = it },
                Modifier.fillMaxWidth(),
                singleLine = true,
                label = { Text("Email") },
            )
            OutlinedTextField(
                password,
                { password = it },
                Modifier.fillMaxWidth(),
                singleLine = true,
                label = { Text("Password") },
                visualTransformation = PasswordVisualTransformation(),
            )
            if (owner) Label("Use at least 10 characters for the owner password.")
            ActionError(error)
            Button(
                onClick = { scope.launch { submit(owner) } },
                enabled =
                    !busy && server.isNotBlank() && email.isNotBlank() && password.isNotEmpty(),
            ) {
                Text(
                    if (busy) "Connecting…"
                    else if (owner) "Create the owner account" else "Sign in"
                )
            }
        }
    }
}

private val tabs =
    linkedMapOf(
        "today" to Icons.Outlined.Today,
        "calendar" to Icons.Outlined.CalendarMonth,
        "library" to Icons.Outlined.PhotoLibrary,
        "agents" to Icons.Outlined.Group,
    )

private fun String.title() = replaceFirstChar { it.uppercase() }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Home(
    api: Api,
    store: Store,
    intent: Intent?,
    consumed: () -> Unit,
    logout: () -> Unit,
) {
    val c = LocalContext.current
    val scope = rememberCoroutineScope()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val images = remember(api) { ImageLoader.Builder(c).okHttpClient(api.mediaClient).build() }
    DisposableEffect(images) { onDispose { images.shutdown() } }
    var route by rememberSaveable { mutableStateOf("today") }
    var previous by rememberSaveable { mutableStateOf("today") }
    var day by rememberSaveable { mutableStateOf("today") }
    var item by rememberSaveable { mutableStateOf<Int?>(null) }
    var sheet by rememberSaveable { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var status by remember { mutableStateOf(emptyList<JSONObject>()) }
    var counts by remember { mutableStateOf(emptyMap<Int, JSONObject>()) }
    var now by remember { mutableStateOf(Instant.now()) }
    var result by remember { mutableStateOf(store.prefs.getString("result", "").orEmpty()) }
    fun go(to: String) {
        if (to.startsWith("day:")) {
            val date = runCatching { LocalDate.parse(to.substringAfter(':')) }.getOrNull() ?: return
            day = date.toString()
            if (route != "today") previous = route
            route = "today"
        } else if (to.startsWith("item:")) item = to.substringAfter(':').toIntOrNull()
        else if (
            to in tabs ||
                to in listOf("projects", "computers", "settings") ||
                to.matches(Regex("project:[0-9]+"))
        ) {
            if (to != route) previous = route
            route = to
            if (to == "today") day = "today"
        }
    }
    suspend fun sync() {
        status = api.get("scan/status").rows("devices")
        Scans.reconcile(c)
        result = store.prefs.getString("result", "").orEmpty()
    }
    fun scan(id: Int?) {
        sheet = true
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try {
                message = Scans.request(c, api, id)
                sync()
            } catch (e: Exception) {
                message = e.localizedMessage ?: "Scan request failed"
            } finally {
                busy = false
            }
        }
    }
    val work = remember(api) { Workspace(api, store, images, ::go, { item = it }, ::scan, logout) }
    fun active(d: JSONObject) = liveScan(d, now)
    val active = status.any(::active)
    LaunchedEffect(api) {
        Notify.channels(c)
        Jobs.evening(c)
        if (store.prefs.getBoolean("live", false))
            ContextCompat.startForegroundService(c, Intent(c, LiveService::class.java))
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            launch {
                while (isActive) {
                    try {
                        sync()
                    } catch (e: ApiError) {
                        if (e.code == 401) {
                            logout()
                            return@launch
                        }
                    } catch (_: java.io.IOException) {}
                    now = Instant.now()
                    delay(if (sheet || status.any(::active)) 2500 else 30000)
                }
            }
            api.stream()
                .retryWhen { _, _ ->
                    delay(2000)
                    true
                }
                .collect { event ->
                    when (val type = event.str("type")) {
                        "scan.progress" ->
                            counts = counts + (event.optInt("device_id") to event.obj("counts"))
                        "scan.started",
                        "scan.requested",
                        "scan.finished",
                        "device.online",
                        "device.offline",
                        "device.changed" -> {
                            if (type == "scan.started") counts = counts - event.optInt("device_id")
                            runCatching { sync() }
                            if (type == "scan.finished" || type.startsWith("device."))
                                work.refresh()
                        }
                        "day.updated",
                        "changed",
                        "entry.changed",
                        "item.changed" -> work.refresh()
                    }
                }
        }
    }
    LaunchedEffect(intent) {
        if (intent == null) return@LaunchedEffect
        if (intent.action == "com.openvibes.daytrail.TODAY") {
            item = null
            sheet = false
            go("today")
        }
        if (BuildConfig.DEBUG) {
            intent.getStringExtra("test_open")?.let {
                item = null
                sheet = false
                if (it == "scan") scan(null) else go(it)
            }
            when (intent.getStringExtra("test_notify")) {
                "scan" ->
                    Notify.post(c, "scans", ScanResult(12, 3, 2, 0).message, "12 new · 3 changed")
                "summary" ->
                    runCatching {
                        val d = Day(api.get("days/today"))
                        Notify.post(c, "summary", d.headline, eveningSummary(d.stats))
                    }
            }
        }
        consumed()
    }
    BackHandler(!sheet && item == null && (route != "today" || day != "today")) {
        if (route == "today") {
            day = "today"
            route = if (previous == "calendar") "calendar" else "today"
        } else {
            route = if (route.startsWith("project:")) previous else "today"
            previous = "today"
        }
    }
    CompositionLocalProvider(LocalWork provides work) {
        Scaffold(
            containerColor = Ground,
            topBar = {
                TopAppBar(
                    title = {
                        Column {
                            Text("Daytrail")
                            if (!active && result.isNotEmpty()) Label(result, Sand)
                        }
                    },
                    actions = {
                        IconButton(onClick = { if (active || busy) sheet = true else scan(null) }) {
                            if (active || busy)
                                CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp)
                            else Icon(Icons.Outlined.DocumentScanner, "Scan")
                        }
                        Box {
                            IconButton(onClick = { menu = true }) {
                                Icon(Icons.Outlined.MoreVert, "More")
                            }
                            DropdownMenu(menu, { menu = false }) {
                                listOf("projects", "computers", "settings").forEach {
                                    DropdownMenuItem(
                                        text = { Text(it.title()) },
                                        onClick = {
                                            menu = false
                                            go(it)
                                        },
                                    )
                                }
                            }
                        }
                    },
                )
            },
            bottomBar = {
                NavigationBar(containerColor = Panel) {
                    tabs.forEach { (name, icon) ->
                        NavigationBarItem(
                            route == name,
                            { go(name) },
                            icon = { Icon(icon, null) },
                            label = { Text(name.title()) },
                        )
                    }
                }
            },
        ) { padding ->
            Box(Modifier.fillMaxSize().padding(padding)) {
                key(route) {
                    when {
                        route == "today" -> Today(day) { day = it }
                        route == "calendar" -> CalendarScreen()
                        route == "library" -> Library()
                        route == "agents" -> Agents()
                        route == "projects" -> Projects()
                        route.startsWith("project:") -> ProjectDetail(route.substringAfter(':'))
                        route == "computers" -> Computers()
                        route == "settings" -> Settings()
                    }
                }
            }
        }
        item?.let { id -> ModalBottomSheet(onDismissRequest = { item = null }) { ItemDetail(id) } }
        if (sheet)
            ModalBottomSheet(onDismissRequest = { sheet = false }) {
                Column(
                    Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Heading("Scan progress")
                    if (message.isNotEmpty()) Text(message)
                    status.forEach { d ->
                        val id = d.optInt("device_id")
                        val running = active(d)
                        val count = counts[id] ?: d.obj("scan").obj("counts")
                        val scan = d.obj("last_scan")
                        PanelBox {
                            Text(d.str("name"))
                            Label(
                                when {
                                    running && d.optBoolean("scanning") ->
                                        "${count.optInt("seen")} seen · ${count.optInt("added")} new · ${count.optInt("changed")} changed"
                                    running -> "Waiting for scanner…"
                                    d.str("scan_requested_at").isNotBlank() ->
                                        "Queued · waiting for computer"
                                    d.optBoolean("scanning") ->
                                        "Scanner still running · live wait ended"
                                    else ->
                                        listOf(
                                                if (d.optBoolean("online")) "Online" else "Offline",
                                                scan.str("status"),
                                                whenText(scan.str("finished_at")),
                                            )
                                            .filter(String::isNotBlank)
                                            .joinToString(" · ")
                                }
                            )
                            if (running) LinearProgressIndicator(Modifier.fillMaxWidth())
                            else if (scan.str("status") == "done") {
                                val finished = scan.obj("counts")
                                Label(
                                    "${finished.optInt("added")} new · ${finished.optInt("changed")} changed"
                                )
                            }
                        }
                    }
                    if (result.isNotBlank()) Text(result, color = Sand)
                    TextButton(onClick = { sheet = false }) { Text("Close") }
                }
            }
    }
}
