package com.openvibes.daytrail

import android.app.TimePickerDialog
import android.content.Intent
import android.provider.Settings as AndroidSettings
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.*
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import java.util.Locale
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
private fun ProjectCard(p: JSONObject, action: (() -> Unit)? = null) {
    PanelBox(if (action == null) Modifier else Modifier.clickable(onClick = action)) {
        Heading(p.str("name"))
        Label(
            (p.strings("devices") + p.str("branch")).filter(String::isNotBlank).joinToString(" · ")
        )
        val totals = p.obj("totals")
        Text(
            "${plural(totals.optInt("artefacts"),"artefact")} · ${plural(totals.optInt("commits"),"commit")} · ${plural(totals.optInt("sessions"),"session")}"
        )
        val values = p.optJSONArray("sparkline")
        if (values != null && values.length() > 1) {
            val max = (0 until values.length()).maxOf { values.optInt(it) }.coerceAtLeast(1)
            Canvas(
                Modifier.fillMaxWidth().height(34.dp).semantics {
                    contentDescription = "Activity over the last 30 days"
                }
            ) {
                fun point(i: Int) =
                    Offset(
                        i * size.width / (values.length() - 1),
                        size.height - 2 - (size.height - 4) * values.optInt(i) / max,
                    )
                for (i in 1 until values.length()) drawLine(
                    Sand,
                    point(i - 1),
                    point(i),
                    2.dp.toPx(),
                )
            }
        }
    }
}

@Composable
fun Projects() {
    val work = LocalWork.current
    Page {
        Heading("Projects")
        Fetch("projects") { data ->
            val projects = data.rows("projects")
            if (projects.isEmpty()) Label("No projects yet")
            projects.forEach { p ->
                ProjectCard(p) { work.go("project:${p.getInt("id")}") }
                Spacer(Modifier.height(8.dp))
            }
        }
    }
}

@Composable
fun ProjectDetail(id: String) {
    val work = LocalWork.current
    Fetch("projects/$id") { data ->
        Page {
            val p = data.getJSONObject("project")
            ProjectCard(p)
            p.strings("paths").forEach { Label(it) }
            Heading("Active days")
            data.rows("days").forEach { row ->
                PanelBox(Modifier.clickable { work.go("day:${row.str("day")}") }) {
                    Text(row.str("day"), color = Sand)
                    if (row.str("summary").isNotBlank()) Text(row.str("summary"))
                    Label("${row.optInt("commits")} commits · ${row.optInt("artefacts")} artefacts")
                }
            }
            Heading("Commits")
            data.rows("commits").forEach { row ->
                PanelBox {
                    Text(row.str("subject"))
                    Maker(row.str("author_kind"))
                    Label(
                        "${row.str("day")} · ${row.str("sha").take(8)} · +${row.optInt("insertions")} / −${row.optInt("deletions")}"
                    )
                }
            }
            Heading("Artefacts")
            Gallery(data.rows("artefacts").map(::Item))
            Heading("Sessions")
            data.rows("sessions").forEach { SessionRow(it) }
        }
    }
}

@Composable
private fun Toggle(label: String, on: Boolean, enabled: Boolean = true, change: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(on, change, enabled = enabled)
    }
}

@Composable
fun Computers() {
    var add by remember { mutableStateOf(false) }
    Page {
        Heading("Computers")
        OutlinedButton(onClick = { add = true }) { Text("Add a computer") }
        Fetch("devices") { data ->
            val devices = data.rows("devices")
            if (devices.isEmpty()) Label("Add a computer to start scanning.")
            devices.forEach {
                key(it.getInt("id")) {
                    DeviceCard(Computer(it))
                    Spacer(Modifier.height(8.dp))
                }
            }
        }
    }
    if (add) AddComputer { add = false }
}

@Composable
private fun DeviceCard(device: Computer) {
    val work = LocalWork.current
    val scope = rememberCoroutineScope()
    val d = device.data
    var hours by
        remember(d.str("auto_every_hours")) {
            mutableStateOf(shortNumber(d.optDouble("auto_every_hours", 3.0)))
        }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    fun patch(body: JSONObject) {
        busy = true
        error = ""
        scope.launch {
            try {
                work.api.write("devices/${device.id}", body, "PATCH")
                work.refresh()
            } catch (e: Exception) {
                error = e.localizedMessage.orEmpty()
            } finally {
                busy = false
            }
        }
    }
    PanelBox {
        Heading(device.name)
        Label(if (device.online) "Online" else "Offline", if (device.online) Added else Muted)
        Label(
            "Last scan · " +
                (device.lastScan?.str("finished_at")?.takeIf(String::isNotBlank)?.let(::whenText)
                    ?: "No completed scan")
        )
        OutlinedButton(onClick = { work.scan(device.id) }) { Text("Scan now") }
        Toggle("Computer enabled", d.optBoolean("enabled"), !busy) { patch(json("enabled" to it)) }
        OutlinedTextField(
            hours,
            { hours = it },
            label = { Text("Scan interval in hours · 0 for manual") },
            singleLine = true,
        )
        TextButton(
            onClick = { hours.toDoubleOrNull()?.let { patch(json("auto_every_hours" to it)) } },
            enabled = !busy && hours.toDoubleOrNull()?.let { it.isFinite() && it >= 0 } == true,
        ) {
            Text("Save interval")
        }
        Toggle("Read agent logs", d.optBoolean("read_agent_logs"), !busy) {
            patch(json("read_agent_logs" to it))
        }
        ActionError(error)
    }
}

fun installLine(server: String, token: String, os: String): String {
    fun quote(value: String) = "'" + value.replace("'", "'\"'\"'") + "'"
    val bin = "~/.local/bin/daytrail-scan"
    val run = if (os == "mac") "/usr/bin/python3 $bin" else bin
    return "mkdir -p ~/.local/bin && curl -fsS ${quote("$server/scanner.py")} -o $bin && chmod +x $bin && $run login ${quote(server)} --key ${quote(token)} && $run install-service"
}

@Composable
private fun AddComputer(close: () -> Unit) {
    val work = LocalWork.current
    val scope = rememberCoroutineScope()
    val clipboard = LocalClipboardManager.current
    var name by remember { mutableStateOf("") }
    var os by remember { mutableStateOf("linux") }
    var command by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { if (!busy) close() },
        title = { Text(if (command.isEmpty()) "Add a computer" else "Install the scanner") },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (command.isEmpty()) {
                    OutlinedTextField(
                        name,
                        { name = it },
                        singleLine = true,
                        label = { Text("Computer name") },
                    )
                    Row {
                        listOf("linux" to "Linux", "mac" to "macOS").forEach { (id, label) ->
                            FilterChip(os == id, { os = id }, label = { Text(label) })
                        }
                    }
                } else {
                    Text("Copy this one-time command and run it on $name.")
                    Label(command, Ink)
                    OutlinedButton(onClick = { clipboard.setText(AnnotatedString(command)) }) {
                        Text("Copy install command")
                    }
                }
                ActionError(error)
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy && name.isNotBlank(),
                onClick = {
                    if (command.isNotEmpty()) close()
                    else {
                        busy = true
                        scope.launch {
                            try {
                                val response =
                                    work.api.write(
                                        "devices",
                                        json("name" to name.trim(), "os" to os),
                                    )
                                command =
                                    installLine(work.api.base, response.getString("token"), os)
                                work.refresh()
                            } catch (e: Exception) {
                                error = e.localizedMessage.orEmpty()
                            } finally {
                                busy = false
                            }
                        }
                    }
                },
            ) {
                Text(if (command.isEmpty()) "Add computer" else "Done")
            }
        },
        dismissButton = {
            if (command.isEmpty()) TextButton(enabled = !busy, onClick = close) { Text("Cancel") }
        },
    )
}

@Composable
fun Settings() {
    val c = LocalContext.current
    val work = LocalWork.current
    val scope = rememberCoroutineScope()
    val prefs = work.store.prefs
    var scans by remember { mutableStateOf(prefs.getBoolean("scanAlerts", true)) }
    var summary by remember { mutableStateOf(prefs.getBoolean("summaryAlerts", true)) }
    var live by remember { mutableStateOf(prefs.getBoolean("live", false)) }
    var minutes by remember { mutableIntStateOf(prefs.getInt("minutes", 1260)) }
    var leaving by remember { mutableStateOf(false) }
    Page {
        Heading("Settings")
        PanelBox {
            Label("Account")
            Text(work.store.email)
            Fetch("auth/me") { data ->
                val user = data.obj("user")
                Label(
                    listOf(user.str("name"), user.str("role"))
                        .filter(String::isNotBlank)
                        .joinToString(" · ")
                )
            }
            Label("Server")
            Text(work.api.base)
            TextButton(
                enabled = !leaving,
                onClick = {
                    leaving = true
                    scope.launch {
                        try {
                            work.api.write("auth/logout")
                        } catch (_: Exception) {}
                        work.logout()
                    }
                },
            ) {
                Text("Sign out")
            }
        }
        PanelBox {
            Heading("Notifications")
            Toggle("Scan completions", scans) {
                scans = it
                prefs.edit().putBoolean("scanAlerts", it).apply()
            }
            Toggle("Evening summary", summary) {
                summary = it
                prefs.edit().putBoolean("summaryAlerts", it).apply()
                Jobs.evening(c, true)
            }
            TextButton(
                enabled = summary,
                onClick = {
                    TimePickerDialog(
                            c,
                            { _, h, m ->
                                minutes = h * 60 + m
                                prefs.edit().putInt("minutes", minutes).apply()
                                Jobs.evening(c, true)
                            },
                            minutes / 60,
                            minutes % 60,
                            true,
                        )
                        .show()
                },
            ) {
                Text(
                    "Summary time · " +
                        String.format(Locale.ROOT, "%02d:%02d", minutes / 60, minutes % 60)
                )
            }
            Toggle("Live connection", live) {
                live = it
                prefs.edit().putBoolean("live", it).apply()
                val intent = Intent(c, LiveService::class.java)
                if (it) ContextCompat.startForegroundService(c, intent) else c.stopService(intent)
            }
            TextButton(
                onClick = {
                    c.startActivity(
                        Intent(AndroidSettings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(AndroidSettings.EXTRA_APP_PACKAGE, c.packageName)
                    )
                }
            ) {
                Text("System notification settings")
            }
        }
    }
}
