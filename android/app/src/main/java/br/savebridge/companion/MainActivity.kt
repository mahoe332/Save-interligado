package br.savebridge.companion

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.Settings
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import kotlin.concurrent.thread

/**
 * Companion Android do SaveBridge — automático.
 *
 * Ao abrir: acha o PC sozinho na rede Wi-Fi (broadcast UDP), pareia com
 * confirmação no PC (sem digitar código, só na primeira vez), escaneia os
 * jogos instalados e as pastas de save acessíveis, reporta ao PC e fica
 * aguardando o comando de sincronizar. O usuário só aperta SINCRONIZAR
 * (no PC ou aqui).
 *
 * Acesso às pastas: com a permissão "acesso a todos os arquivos" dá para
 * ler Android/data/<pacote>/files dos jogos. Sem ela, o Android bloqueia
 * e o relatório avisa. Pasta privada (/data/data) continua inacessível
 * sem root — não prometemos o que o sistema não permite.
 */
class MainActivity : Activity() {

    private val prefs by lazy { getSharedPreferences("savebridge", Context.MODE_PRIVATE) }
    private lateinit var logView: TextView
    private lateinit var statusView: TextView
    private lateinit var permissionButton: Button
    @Volatile private var pcAddress: String? = null
    @Volatile private var pcFingerprint: String? = null
    @Volatile private var running = true
    @Volatile private var connecting = false
    private val phoneLog = mutableListOf<String>()
    private val scanErrors = mutableListOf<String>()

    private val deviceId: String
        get() = Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID)
            ?: "android-desconhecido"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(56, 56, 56, 56)
            setBackgroundColor(0xFF0F172A.toInt())
        }
        window.statusBarColor = 0xFF0F172A.toInt()
        fun spaced(view: android.view.View, top: Int = 28): android.view.View {
            view.layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = top
            }
            return view
        }
        layout.addView(TextView(this).apply {
            text = "🎮 SaveBridge"
            textSize = 34f
            setTextColor(0xFFFFFFFF.toInt())
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        })
        layout.addView(spaced(TextView(this).apply {
            text = "Continue seu jogo no PC ou aqui no celular.\n\n" +
                "1) Deixe este app aberto, na mesma rede Wi-Fi do PC.\n" +
                "2) Espere aparecer “Ligado ao PC” aqui embaixo.\n" +
                "3) Aperte o botão verde."
            textSize = 17f
            setTextColor(0xFFAEBBD6.toInt())
            setLineSpacing(0f, 1.25f)
        }))
        statusView = TextView(this).apply {
            text = "⏳ Procurando o PC na rede Wi-Fi…"
            textSize = 19f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(36, 32, 36, 32)
            setTextColor(0xFFE8EEFC.toInt())
            background = android.graphics.drawable.GradientDrawable(
                android.graphics.drawable.GradientDrawable.Orientation.TL_BR,
                intArrayOf(0xFF1B2A4A.toInt(), 0xFF16213C.toInt())).apply {
                cornerRadius = 44f
                setStroke(2, 0xFF2C4170.toInt())
            }
        }
        layout.addView(spaced(statusView, 40))
        layout.addView(spaced(Button(this).apply {
            text = "SINCRONIZAR AGORA"
            textSize = 21f
            minHeight = 190
            setTextColor(0xFFFFFFFF.toInt())
            background = android.graphics.drawable.GradientDrawable(
                android.graphics.drawable.GradientDrawable.Orientation.LEFT_RIGHT,
                intArrayOf(0xFF16A34A.toInt(), 0xFF22C55E.toInt())).apply {
                cornerRadius = 48f
            }
            setOnClickListener {
                // Feedback tátil: vibra ao apertar, para saber que
                // o toque registrou mesmo sem olhar a tela.
                vibrate(200)
                requestSync()
            }
        }, 40))
        permissionButton = Button(this).apply {
            text = "Permitir acesso aos arquivos (só uma vez)"
            textSize = 16f
            minHeight = 150
            setTextColor(0xFFE8EEFC.toInt())
            background = secondaryButtonBackground()
            setOnClickListener { requestAllFilesAccess() }
        }
        layout.addView(spaced(permissionButton))
        layout.addView(spaced(TextView(this).apply {
            text = "Se um jogo aparecer no PC como “pasta bloqueada”, " +
                "não é aqui que resolve: o Android não deixa autorizar " +
                "essa pasta. No PC, aperte “Ligar celular (QR uma vez " +
                "ou cabo)” e siga os passos de lá. Depois ele reconecta " +
                "sozinho."
            textSize = 15f
            setTextColor(0xFFAEBBD6.toInt())
        }))
        layout.addView(spaced(Button(this).apply {
            text = "Varrer jogos e saves neste aparelho"
            setTextColor(0xFFE8EEFC.toInt())
            background = secondaryButtonBackground()
            setOnClickListener { showGamesOnDevice() }
        }))
        layout.addView(spaced(Button(this).apply {
            text = "Procurar o PC de novo"
            setTextColor(0xFFE8EEFC.toInt())
            background = secondaryButtonBackground()
            setOnClickListener { thread { connectAndReport() } }
        }))
        layout.addView(spaced(Button(this).apply {
            text = "Esquecer este PC"
            setTextColor(0xFFE8EEFC.toInt())
            background = secondaryButtonBackground()
            setOnClickListener {
                pcAddress = null
                prefs.edit().remove("token").remove("fingerprint")
                    .remove("address").apply()
                log("PC esquecido. Vou procurar e parear de novo.")
                thread { connectAndReport() }
            }
        }))
        layout.addView(spaced(Button(this).apply {
            text = "Copiar informações para enviar"
            setTextColor(0xFFE8EEFC.toInt())
            background = secondaryButtonBackground()
            setOnClickListener {
                val clipboard = getSystemService(Context.CLIPBOARD_SERVICE)
                    as android.content.ClipboardManager
                val text = synchronized(phoneLog) { phoneLog.joinToString("\n") }
                clipboard.setPrimaryClip(
                    android.content.ClipData.newPlainText("SaveBridge log", text))
                log("Informações copiadas. É só colar na conversa.")
            }
        }))
        layout.addView(spaced(TextView(this).apply {
            text = "Detalhes (só se algo não funcionar)"
            textSize = 14f
            setTextColor(0xFF8FB3FF.toInt())
        }, 44))
        logView = TextView(this).apply { textSize = 13f; setTextColor(0xFF71809F.toInt()) }
        layout.addView(ScrollView(this).apply { addView(logView) })
        // Tela inteira rolável: no Odin Portal 2 (paisagem, altura curta)
        // os botões de baixo não podem ficar cortados fora da tela.
        setContentView(ScrollView(this).apply {
            setBackgroundColor(0xFF0F172A.toInt())
            addView(layout)
        })
        updatePermissionButton()

        if (!hasAllFilesAccess()) {
            setStatus("⚠ Falta uma permissão: toque em “Permitir acesso " +
                "aos arquivos” aqui embaixo (só uma vez).")
            log("Falta a permissão de acesso aos arquivos para achar as " +
                "pastas de save. Toque no botão de permissão uma vez.")
        }
        thread { connectAndReport() }
        thread { jobLoop() }
    }

    private fun secondaryButtonBackground() =
        android.graphics.drawable.GradientDrawable().apply {
            setColor(0xFF1B2A4A.toInt())
            cornerRadius = 36f
            setStroke(2, 0xFF33497A.toInt())
        }

    private fun setStatus(text: String) {
        if (::statusView.isInitialized) {
            runOnUiThread { statusView.text = text }
        }
    }

    private fun updatePermissionButton() {
        if (::permissionButton.isInitialized) {
            permissionButton.visibility =
                if (hasAllFilesAccess()) android.view.View.GONE
                else android.view.View.VISIBLE
        }
    }

    override fun onResume() {
        super.onResume()
        updatePermissionButton()
        // Voltou da tela de permissão: reescaneia e reporta sozinho.
        if (::logView.isInitialized && hasAllFilesAccess() && !connecting) {
            thread { connectAndReport() }
        }
    }

    override fun onDestroy() {
        running = false
        super.onDestroy()
    }

    private fun log(message: String) {
        synchronized(phoneLog) {
            phoneLog.add(message)
            while (phoneLog.size > 200) phoneLog.removeAt(0)
        }
        runOnUiThread { logView.append("\n$message") }
    }

    // -- permissão de arquivos ----------------------------------------------
    private fun hasAllFilesAccess(): Boolean =
        Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager()

    private fun requestAllFilesAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                startActivity(Intent(
                    Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                    Uri.parse("package:$packageName")))
            } catch (e: Exception) {
                startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
            }
        }
    }

    // -- achar o PC sozinho ---------------------------------------------------
    private class Found(val address: String, val fingerprint: String?)

    private fun discoverPc(): Found? {
        return try {
            DatagramSocket().use { socket ->
                socket.broadcast = true
                socket.soTimeout = 3000
                val payload = "SAVEBRIDGE_DISCOVER".toByteArray()
                socket.send(DatagramPacket(
                    payload, payload.size,
                    InetAddress.getByName("255.255.255.255"), DISCOVERY_PORT))
                val buffer = ByteArray(1024)
                val reply = DatagramPacket(buffer, buffer.size)
                socket.receive(reply)
                val json = JSONObject(String(reply.data, 0, reply.length))
                val fingerprint = if (json.optBoolean("tls"))
                    json.optString("fingerprint").ifEmpty { null } else null
                Found("${reply.address.hostAddress}:${json.getInt("port")}",
                    fingerprint)
            }
        } catch (e: Exception) {
            null
        }
    }

    private fun connectAndReport() {
        if (connecting) return
        connecting = true
        try {
            connectAndReportInner()
        } finally {
            connecting = false
        }
    }

    private fun connectAndReportInner() {
        val discovered = discoverPc()
        val paired = prefs.getString("token", null) != null
        val pinned = prefs.getString("fingerprint", null)
        // Depois de pareado, a impressão digital não muda sozinha: outro
        // aparelho na rede poderia responder no lugar do PC.
        if (discovered != null && paired &&
            !discovered.fingerprint.equals(pinned, ignoreCase = true)) {
            pcAddress = null
            setStatus("⚠ O PC que respondeu não é o pareado. Se você " +
                "reinstalou o SaveBridge no PC, toque em “Esquecer este PC”.")
            log("Recusei a conexão: a identificação do PC mudou.")
            return
        }
        val found = discovered?.address ?: prefs.getString("address", null)
        if (found == null) {
            setStatus("⚠ Não achei o PC. Abra o SaveBridge no PC, na " +
                "mesma rede Wi-Fi, e toque em “Procurar o PC de novo”.")
            log("Não achei o PC na rede. Abra o SaveBridge no PC, na mesma " +
                "rede Wi-Fi, e toque em “Procurar o PC de novo”.")
            return
        }
        pcFingerprint = if (paired) pinned
            else if (discovered != null) discovered.fingerprint else pinned
        pcAddress = found
        prefs.edit().putString("address", found).apply()
        log("PC encontrado: $found" +
            (pcFingerprint?.let {
                " (conversa criptografada, impressão " +
                    it.take(16).uppercase().chunked(4)
                        .joinToString(" ") + "…)"
            } ?: ""))
        setStatus("⏳ PC encontrado. Ligando…")
        try {
            if (prefs.getString("token", null) == null) {
                if (!pairWithPcConfirmation()) return
            }
            reportToPc()
        } catch (e: Exception) {
            log("Erro ao falar com o PC: ${e.message}")
        }
    }

    private fun pairWithPcConfirmation(): Boolean {
        val payload = JSONObject()
            .put("device_id", deviceId)
            .put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}")
        val (code, data) = request("POST", "/pair-request",
            payload.toString().toByteArray(), authenticated = false)
        if (code != 200) {
            log("O PC recusou o pedido de pareamento ($code).")
            return false
        }
        val requestId = JSONObject(String(data)).getString("request_id")
        val shortCode = pcFingerprint?.take(16)?.uppercase()?.chunked(4)
            ?.joinToString(" ")
        setStatus("👉 Confirme no PC: aperte “Sim” na janela que " +
            "apareceu lá. Só é pedido uma vez." +
            (shortCode?.let { "\nCódigo: $it" } ?: ""))
        log("Confirme o pareamento na janela do SaveBridge no PC…")
        repeat(60) {
            Thread.sleep(2000)
            val (resultCode, resultData) = request(
                "GET", "/pair-result?request_id=" +
                    URLEncoder.encode(requestId, "UTF-8"),
                authenticated = false)
            if (resultCode == 200) {
                val token = JSONObject(String(resultData)).getString("token")
                prefs.edit().putString("token", token)
                    .putString("fingerprint", pcFingerprint).apply()
                log("Pareado com o PC. Isso só é pedido uma vez.")
                return true
            }
            if (resultCode == 403) {
                log("Pareamento recusado no PC.")
                return false
            }
        }
        log("Tempo esgotado aguardando a confirmação no PC.")
        return false
    }

    // -- escanear jogos e saves sozinho ---------------------------------------
    private fun showGamesOnDevice() {
        setStatus("⏳ Escaneando os jogos deste aparelho…")
        thread {
            val apps = scanApps()
            // Reconhecer pelo nome: o PC manda os títulos da Steam e
            // quem bate pelo nome entra como jogo, mesmo que o
            // Android não marque o app como jogo (ports não marcam).
            val steamTitles = try {
                val (code, data) = request("GET", "/steam-games")
                if (code == 200) {
                    val arr = JSONObject(String(data))
                        .optJSONArray("games")
                    (0 until (arr?.length() ?: 0)).map {
                        arr!!.optString(it)
                    }
                } else emptyList()
            } catch (e: Exception) { emptyList() }
            fun normalize(text: String): String =
                java.text.Normalizer.normalize(
                    text.lowercase(), java.text.Normalizer.Form.NFD)
                    .replace(Regex("[^a-z0-9]"), "")
            val steamByName = steamTitles.associateBy { normalize(it) }
            fun steamMatch(app: JSONObject): String? {
                val name = normalize(app.optString("name"))
                if (name.length < 3) return null
                steamByName[name]?.let { return it }
                return steamTitles.firstOrNull { title ->
                    val t = normalize(title)
                    t.length >= 4 && (t.startsWith(name) ||
                        name.startsWith(t))
                }
            }
            val games = mutableListOf<JSONObject>()
            val othersWithSave = mutableListOf<JSONObject>()
            for (i in 0 until apps.length()) {
                val app = apps.getJSONObject(i)
                val hasSave = app.optJSONArray("save_candidates")
                    ?.length()?.let { it > 0 } == true
                val steam = steamMatch(app)
                if (steam != null) app.put("steam_title", steam)
                when {
                    app.optBoolean("is_game") || steam != null ->
                        games.add(app)
                    hasSave -> othersWithSave.add(app)
                }
            }
            fun describe(app: JSONObject): String {
                val candidates = app.optJSONArray("save_candidates")
                val files = if (candidates != null &&
                    candidates.length() > 0) {
                    (0 until candidates.length()).maxOf {
                        candidates.getJSONObject(it)
                            .optJSONArray("files")?.length() ?: 0
                    }
                } else 0
                val state = when {
                    files > 0 -> "✓ save acessível ($files arquivo(s))"
                    app.optString("data_dir_state") == "vazio" ->
                        "pasta do jogo vazia por enquanto"
                    else -> "🔒 pasta não visível daqui — o PC alcança " +
                        "pelo QR/cabo (uma vez) e sincroniza"
                }
                val steam = app.optString("steam_title")
                val mark = if (steam.isNotEmpty())
                    "  ·  na sua Steam ✓" else ""
                return "🎮 ${app.optString("name")}$mark\n    $state"
            }
            val text = buildString {
                append("${games.size} jogo(s) neste aparelho:\n\n")
                if (games.isEmpty()) {
                    append("Nenhum app marcado como jogo pelo Android.\n")
                }
                games.sortedBy { it.optString("name").lowercase() }
                    .forEach { append(describe(it)).append("\n\n") }
                if (othersWithSave.isNotEmpty()) {
                    append("Outros apps com pasta de save:\n\n")
                    othersWithSave
                        .sortedBy { it.optString("name").lowercase() }
                        .forEach { append(describe(it)).append("\n\n") }
                }
                append("Quem decide o que sincroniza é o PC: ele cruza " +
                    "esta lista com a sua Steam.")
            }
            log("Jogos neste aparelho: ${games.size} " +
                "(+${othersWithSave.size} outros com save).")
            // Reflete no PC: manda a varredura para ele mostrar a
            // mesma lista com o estado de cada jogo.
            try {
                connectAndReport()
            } catch (e: Exception) {
                log("Não consegui mandar a varredura ao PC: " +
                    e.message)
            }
            runOnUiThread {
                setStatus("🎮 ${games.size} jogo(s) neste aparelho. " +
                    "A lista completa abriu na tela.")
                val view = TextView(this).apply {
                    this.text = text
                    textSize = 16f
                    setPadding(48, 32, 48, 32)
                }
                android.app.AlertDialog.Builder(this)
                    .setTitle("Jogos neste aparelho")
                    .setView(ScrollView(this).apply { addView(view) })
                    .setPositiveButton("Fechar", null)
                    .show()
            }
        }
    }

    private fun scanApps(): JSONArray {
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = JSONArray()
        scanErrors.clear()
        val externalRoot = Environment.getExternalStorageDirectory()
        log("Escaneando apps… permissão de arquivos: " +
            if (hasAllFilesAccess()) "SIM" else "NÃO (pastas de save " +
            "provavelmente bloqueadas pelo Android)")
        for (info in packageManager.queryIntentActivities(intent, 0)) {
            val pkg = info.activityInfo.packageName
            if (pkg == packageName) continue
            val version = try {
                packageManager.getPackageInfo(pkg, 0).versionName ?: ""
            } catch (e: Exception) { "" }
            val candidates = JSONArray()
            val bases = listOf(
                File(externalRoot, "Android/data/$pkg/files"),
                File(externalRoot, "Android/data/$pkg/files/SaveGames"),
                File(externalRoot, "Android/data/$pkg/files/Saved"),
                File(externalRoot, "Android/data/$pkg/files/SaveData"),
                File(externalRoot, "Android/data/$pkg"),
                File(externalRoot, pkg),
            )
            val dataDir = File(externalRoot, "Android/data/$pkg")
            val dataDirState = when {
                !dataDir.exists() -> "nao_existe"
                dataDir.listFiles() == null -> "bloqueado"
                dataDir.listFiles()?.isEmpty() == true -> "vazio"
                else -> "com_arquivos"
            }
            if (dataDirState == "bloqueado") {
                scanErrors.add("$pkg: Android/data existe mas o Android " +
                    "bloqueou a leitura")
            }
            for ((index, base) in bases.withIndex()) {
                if (!base.isDirectory) continue
                val files = collectSaveFiles(base)
                if (files.length() == 0) continue
                candidates.put(JSONObject()
                    .put("path", base.absolutePath)
                    .put("confidence", when (index) {
                        0 -> 0.85
                        4 -> 0.7
                        5 -> 0.6
                        else -> 0.95
                    })
                    .put("files", files))
            }
            val isGame = try {
                val appInfo = packageManager.getApplicationInfo(pkg, 0)
                appInfo.category ==
                    android.content.pm.ApplicationInfo.CATEGORY_GAME
            } catch (e: Exception) { false }
            apps.put(JSONObject()
                .put("is_game", isGame)
                .put("package", pkg)
                .put("name", info.loadLabel(packageManager).toString())
                .put("version", version)
                .put("data_dir_state", dataDirState)
                .put("save_candidates", candidates))
        }
        attachSafCandidates(apps)
        rememberSaveFolders(apps)
        return apps
    }

    private fun allowedFolders(): Set<String> =
        prefs.getStringSet("allowed_paths", emptySet()) ?: emptySet()

    private fun rememberSaveFolders(apps: JSONArray) {
        val paths = allowedFolders().toMutableSet()
        for (i in 0 until apps.length()) {
            val list = apps.getJSONObject(i).getJSONArray("save_candidates")
            for (j in 0 until list.length()) {
                paths.add(list.getJSONObject(j).getString("path"))
            }
        }
        prefs.edit().putStringSet("allowed_paths", paths).apply()
    }

    private fun isNonSaveFile(name: String): Boolean {
        val lower = name.lowercase()
        if (lower == ".nomedia" || lower.endsWith(".ulog") ||
            lower.endsWith(".log")) return true
        val media = listOf(".jpg", ".jpeg", ".png", ".gif", ".webp",
            ".mp4", ".mkv", ".opus", ".mp3", ".ogg", ".wav", ".heic")
        return media.any { lower.endsWith(it) }
    }

    private fun collectSaveFiles(root: File): JSONArray {
        val out = JSONArray()
        var totalBytes = 0L
        fun walk(dir: File, prefix: String, depth: Int) {
            if (depth > 6 || out.length() >= 500) return
            val children = try { dir.listFiles() } catch (e: Exception) { null }
            if (children == null) {
                if (depth == 0) scanErrors.add(
                    "${root.absolutePath}: pasta existe mas não consegui ler")
                return
            }
            for (child in children) {
                val lower = child.name.lowercase()
                if (lower == "cache" || lower == "code_cache" ||
                    lower == "no_backup" || lower == ".savebridge-lixeira" ||
                    lower.contains(".savebridge-backup-") ||
                    lower.endsWith(".savebridge-tmp")) continue
                val rel = if (prefix.isEmpty()) child.name else "$prefix/${child.name}"
                if (child.isDirectory) {
                    walk(child, rel, depth + 1)
                } else if (child.isFile && child.length() in 1..MAX_FILE_SIZE &&
                    !isNonSaveFile(child.name)) {
                    totalBytes += child.length()
                    if (totalBytes > MAX_TOTAL_SIZE) return
                    out.put(JSONObject()
                        .put("rel", rel)
                        .put("size", child.length())
                        .put("sha256", sha256File(child)))
                }
            }
        }
        walk(root, "", 0)
        return out
    }

    private fun reportToPc() {
        val apps = scanApps()
        val withSaves = (0 until apps.length()).count {
            apps.getJSONObject(it).getJSONArray("save_candidates").length() > 0
        }
        log("Escaneei ${apps.length()} apps; $withSaves com pasta de " +
            "save acessível; ${scanErrors.size} erro(s) de leitura.")
        val report = JSONObject()
            .put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}")
            .put("android_version", Build.VERSION.RELEASE ?: "?")
            .put("sdk", Build.VERSION.SDK_INT)
            .put("app_version", "1.10.7")
            .put("external_root",
                Environment.getExternalStorageDirectory().absolutePath)
            .put("all_files_access", hasAllFilesAccess())
            .put("scan_errors", JSONArray(scanErrors.toList()))
            .put("saf_folders", JSONArray(safUris().map { safDisplayPath(it) }))
            .put("phone_log",
                JSONArray(synchronized(phoneLog) { phoneLog.toList() }))
            .put("apps", apps)
        val (code, _) = request("POST", "/report", report.toString().toByteArray())
        if (code == 200) {
            setStatus("✓ Ligado ao PC. Pode apertar SINCRONIZAR AGORA " +
                "aqui ou no PC.")
            log("Relatório enviado ao PC. Pronto: aperte SINCRONIZAR.")
        } else if (code == 401) {
            prefs.edit().remove("token").apply()
            log("O PC não reconhece mais este aparelho. Vou parear de novo…")
            if (pairWithPcConfirmation()) reportToPc()
        } else {
            log("O PC recusou o relatório ($code).")
        }
    }

    private fun vibrate(ms: Long) {
        try {
            val v = if (android.os.Build.VERSION.SDK_INT >= 31) {
                (getSystemService(
                    android.content.Context.VIBRATOR_MANAGER_SERVICE)
                    as android.os.VibratorManager).defaultVibrator
            } else {
                getSystemService(
                    android.content.Context.VIBRATOR_SERVICE)
                    as android.os.Vibrator
            }
            // Padrão repetido: alguns aparelhos ignoram pulso único
            // curto de app sem foco de áudio.
            v.vibrate(android.os.VibrationEffect.createWaveform(
                longArrayOf(0, ms, 80, ms), intArrayOf(0, 255, 0, 255),
                -1))
            log("Vibração pedida (${ms}ms, tem vibrador: " +
                "${v.hasVibrator()}).")
        } catch (e: Exception) {
            log("Vibração falhou: ${e.message}")
        }
    }

    private fun requestSync() = thread {
        try {
            if (pcAddress == null) connectAndReport()
            reportToPc()
            val (code, _) = request("POST", "/sync-request", ByteArray(0))
            if (code != 200) {
                setStatus("✗ Não consegui pedir a sincronização ($code).")
                return@thread
            }
            setStatus("Sincronizando… aguardando o resultado do PC.")
            val askedAt = System.currentTimeMillis() / 1000
            var shown = false
            for (i in 0 until 90) {
                Thread.sleep(2000)
                try {
                    val (c2, body) = request("GET", "/sync-summary", null)
                    if (c2 != 200) continue
                    val json = org.json.JSONObject(String(body))
                    val at = json.optLong("at", 0)
                    if (json.optString("status", "") == "rodando") {
                        setStatus("⏳ " + json.optString("summary",
                            "Sincronizando…") +
                            "\nO PC confirmou e está trabalhando.")
                        continue
                    }
                    if (at < askedAt - 5) continue
                    val ok = json.optBoolean("ok", false)
                    val summary = json.optString("summary", "")
                    val head = if (ok) "✓ Sincronização deu certo!\n"
                               else "✗ A sincronização não deu certo.\n"
                    val msg = head + summary
                    setStatus(msg)
                    runOnUiThread {
                        android.app.AlertDialog.Builder(this)
                            .setTitle(if (ok) "✓ Deu certo"
                                      else "✗ Não deu certo")
                            .setMessage(summary)
                            .setPositiveButton("OK", null)
                            .show()
                    }
                    vibrate(if (ok) 250 else 500)
                    shown = true
                    break
                } catch (e: Exception) { /* tenta de novo */ }
            }
            if (!shown) setStatus(
                "Pedi a sincronização, mas o PC não respondeu o " +
                "resultado. Confira a tela do PC.")
        } catch (e: Exception) {
            log("Erro: ${e.message}")
        }
    }


    // -- pasta autorizada pelo usuário (SAF) ----------------------------------
    // O Android bloqueia a leitura direta de Android/data/<jogo> mesmo com
    // "acesso a todos os arquivos". A saída sem root é o usuário autorizar
    // a pasta daquele jogo uma vez pelo seletor do sistema; a permissão
    // fica guardada e o programa lê/escreve só ali.
    private fun safUris(): List<Uri> =
        (prefs.getStringSet("saf_uris", emptySet()) ?: emptySet())
            .map { Uri.parse(it) }

    private fun safDisplayPath(uri: Uri): String = try {
        DocumentsContract.getTreeDocumentId(uri)
    } catch (e: Exception) { uri.toString() }

    private fun pickGameFolder() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or
                Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
            try {
                putExtra(DocumentsContract.EXTRA_INITIAL_URI,
                    DocumentsContract.buildDocumentUri(
                        "com.android.externalstorage.documents",
                        "primary:Android/data"))
            } catch (e: Exception) { /* abre onde o sistema quiser */ }
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_FOLDER)
    }

    @Deprecated("simples, sem Activity Result API")
    override fun onActivityResult(requestCode: Int, resultCode: Int,
                                  data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_FOLDER || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        try {
            contentResolver.takePersistableUriPermission(uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (e: Exception) {
            log("Não consegui guardar a permissão da pasta: ${e.message}")
            return
        }
        val uris = (prefs.getStringSet("saf_uris", emptySet()) ?: emptySet())
            .toMutableSet()
        uris.add(uri.toString())
        prefs.edit().putStringSet("saf_uris", uris).apply()
        log("Pasta autorizada: ${safDisplayPath(uri)}. Vou procurar o save " +
            "nela e avisar o PC.")
        setStatus("✓ Pasta autorizada. Procurando o save nela…")
        thread { connectAndReport() }
    }

    private data class SafEntry(val docId: String, val name: String,
                                val isDir: Boolean, val size: Long)

    private fun safChildren(tree: Uri, parentDocId: String): List<SafEntry> {
        val childrenUri = DocumentsContract
            .buildChildDocumentsUriUsingTree(tree, parentDocId)
        val out = mutableListOf<SafEntry>()
        contentResolver.query(childrenUri, arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE,
            DocumentsContract.Document.COLUMN_SIZE), null, null, null)
            ?.use { cursor ->
                while (cursor.moveToNext()) {
                    out.add(SafEntry(
                        cursor.getString(0) ?: continue,
                        cursor.getString(1) ?: continue,
                        cursor.getString(2) ==
                            DocumentsContract.Document.MIME_TYPE_DIR,
                        if (cursor.isNull(3)) 0 else cursor.getLong(3)))
                }
            }
        return out
    }

    private fun safWalk(tree: Uri): List<Pair<String, SafEntry>> {
        val out = mutableListOf<Pair<String, SafEntry>>()
        fun walk(docId: String, prefix: String, depth: Int) {
            if (depth > 6 || out.size >= 500) return
            for (entry in safChildren(tree, docId)) {
                val lower = entry.name.lowercase()
                if (lower in setOf("cache", "code_cache", "no_backup",
                        ".savebridge-lixeira") ||
                    lower.contains(".savebridge-backup-") ||
                    lower.endsWith(".savebridge-tmp")) continue
                val rel = if (prefix.isEmpty()) entry.name
                          else "$prefix/${entry.name}"
                if (entry.isDir) walk(entry.docId, rel, depth + 1)
                else if (entry.size in 1..MAX_FILE_SIZE &&
                    !isNonSaveFile(entry.name)) out.add(rel to entry)
            }
        }
        walk(DocumentsContract.getTreeDocumentId(tree), "", 0)
        return out
    }

    private fun safRead(tree: Uri, entry: SafEntry): ByteArray {
        val uri = DocumentsContract.buildDocumentUriUsingTree(tree, entry.docId)
        return contentResolver.openInputStream(uri)?.use { it.readBytes() }
            ?: throw IllegalStateException("não consegui ler ${entry.name}")
    }

    private fun attachSafCandidates(apps: JSONArray) {
        for (tree in safUris()) {
            try {
                val display = safDisplayPath(tree)
                val files = safWalk(tree)
                if (files.isEmpty()) {
                    log("Pasta autorizada sem arquivos de save: $display")
                    continue
                }
                val fileArray = JSONArray()
                for ((rel, entry) in files) {
                    fileArray.put(JSONObject()
                        .put("rel", rel)
                        .put("size", entry.size)
                        .put("sha256", sha256(safRead(tree, entry))))
                }
                var attached = false
                for (i in 0 until apps.length()) {
                    val app = apps.getJSONObject(i)
                    if (display.contains(app.getString("package"))) {
                        app.getJSONArray("save_candidates").put(JSONObject()
                            .put("path", tree.toString())
                            .put("confidence", 0.98)
                            .put("files", fileArray))
                        attached = true
                        log("Save achado na pasta autorizada de " +
                            "${app.getString("name")}: ${files.size} arquivo(s).")
                    }
                }
                if (!attached) {
                    log("Pasta autorizada não combina com nenhum app " +
                        "conhecido: $display")
                }
            } catch (e: Exception) {
                log("Erro ao ler pasta autorizada: ${e.message}")
                scanErrors.add("pasta autorizada: ${e.message}")
            }
        }
    }

    private fun safFindOrCreateDir(tree: Uri, parentDocId: String,
                                   name: String): String {
        for (entry in safChildren(tree, parentDocId)) {
            if (entry.isDir && entry.name == name) return entry.docId
        }
        val parentUri = DocumentsContract
            .buildDocumentUriUsingTree(tree, parentDocId)
        val created = DocumentsContract.createDocument(contentResolver,
            parentUri, DocumentsContract.Document.MIME_TYPE_DIR, name)
            ?: throw IllegalStateException("não consegui criar a pasta $name")
        return DocumentsContract.getDocumentId(created)
    }

    private fun safWriteFile(tree: Uri, rel: String, data: ByteArray) {
        val parts = rel.split("/").filter { it.isNotEmpty() && it != "." }
        var parentDocId = DocumentsContract.getTreeDocumentId(tree)
        for (part in parts.dropLast(1)) {
            parentDocId = safFindOrCreateDir(tree, parentDocId, part)
        }
        val name = parts.last()
        val existing = safChildren(tree, parentDocId)
            .firstOrNull { !it.isDir && it.name == name }
        if (existing != null) {
            // Cópia de segurança antes de trocar, igual ao caminho normal.
            val old = safRead(tree, existing)
            val backupName = name + ".savebridge-backup-" +
                System.currentTimeMillis()
            val parentUri = DocumentsContract
                .buildDocumentUriUsingTree(tree, parentDocId)
            val backupUri = DocumentsContract.createDocument(
                contentResolver, parentUri, "application/octet-stream",
                backupName)
            if (backupUri != null) {
                contentResolver.openOutputStream(backupUri, "wt")
                    ?.use { it.write(old) }
            }
            val uri = DocumentsContract
                .buildDocumentUriUsingTree(tree, existing.docId)
            contentResolver.openOutputStream(uri, "wt")
                ?.use { it.write(data) }
                ?: throw IllegalStateException("não consegui gravar $rel")
        } else {
            val parentUri = DocumentsContract
                .buildDocumentUriUsingTree(tree, parentDocId)
            val uri = DocumentsContract.createDocument(contentResolver,
                parentUri, "application/octet-stream", name)
                ?: throw IllegalStateException("não consegui criar $rel")
            contentResolver.openOutputStream(uri, "wt")
                ?.use { it.write(data) }
                ?: throw IllegalStateException("não consegui gravar $rel")
        }
    }

    // -- executar os trabalhos que o PC mandar --------------------------------
    private fun jobLoop() {
        while (running) {
            try {
                if (pcAddress != null && prefs.getString("token", null) != null) {
                    val (code, data) = request("GET", "/jobs")
                    if (code == 200) {
                        val jobs = JSONObject(String(data)).getJSONArray("jobs")
                        for (i in 0 until jobs.length()) {
                            executeJob(jobs.getJSONObject(i))
                        }
                    }
                }
            } catch (e: Exception) {
                // PC fechado ou rede caiu: tenta de novo no próximo ciclo.
            }
            Thread.sleep(3000)
        }
    }

    private fun executeJob(job: JSONObject) {
        val jobId = job.getString("job_id")
        val title = job.optString("title", "jogo")
        try {
            // O PC só escolhe entre pastas que este app achou sozinho.
            if (job.getString("android_path") !in allowedFolders()) {
                throw SecurityException("pasta não reconhecida pelo app")
            }
            when (job.getString("type")) {
                "upload" -> {
                    val androidPath = job.getString("android_path")
                    if (androidPath.startsWith("content://")) {
                        val tree = Uri.parse(androidPath)
                        val mirror = job.getString("mirror")
                        var sent = 0
                        var failed = 0
                        for ((rel, entry) in safWalk(tree)) {
                            val data = safRead(tree, entry)
                            val (code, _) = request(
                                "POST", "/upload?path=" + URLEncoder.encode(
                                    "$mirror/$rel", "UTF-8"),
                                data, "application/octet-stream",
                                mapOf("X-Sha256" to sha256(data)))
                            if (code == 200) sent++ else failed++
                        }
                        log("$title: $sent arquivo(s) enviados ao PC " +
                            "(pasta autorizada), $failed falha(s).")
                        jobResult(jobId, failed == 0,
                            "$sent arquivos enviados, $failed falhas")
                        return
                    }
                    val folder = File(androidPath)
                    val mirror = job.getString("mirror")
                    var sent = 0
                    var failed = 0
                    folder.walkTopDown()
                        .onEnter { dir ->
                            dir.name.lowercase() !in setOf(
                                "cache", "code_cache", "no_backup",
                                ".savebridge-lixeira")
                        }
                        .filter { it.isFile && it.length() in 1..MAX_FILE_SIZE &&
                            !it.name.contains(".savebridge-backup-") &&
                            !it.name.endsWith(".savebridge-tmp") }
                        .forEach { file ->
                            val rel = file.relativeTo(folder).path
                                .replace(File.separatorChar, '/')
                            val data = file.readBytes()
                            val (code, _) = request(
                                "POST", "/upload?path=" + URLEncoder.encode(
                                    "$mirror/$rel", "UTF-8"),
                                data, "application/octet-stream",
                                mapOf("X-Sha256" to sha256(data)))
                            if (code == 200) sent++ else failed++
                        }
                    log("$title: $sent arquivo(s) enviados ao PC, " +
                        "$failed falha(s).")
                    jobResult(jobId, failed == 0,
                        "$sent arquivos enviados, $failed falhas")
                }
                "download" -> {
                    val androidPath = job.getString("android_path")
                    if (androidPath.startsWith("content://")) {
                        val tree = Uri.parse(androidPath)
                        val mirror = job.getString("mirror")
                        val (code, data) = request(
                            "GET", "/files?path=" +
                                URLEncoder.encode(mirror, "UTF-8"))
                        if (code != 200) {
                            throw IllegalStateException("PC recusou ($code)")
                        }
                        val files = JSONObject(String(data))
                            .getJSONArray("files")
                        var received = 0
                        var failed = 0
                        for (i in 0 until files.length()) {
                            val entry = files.getJSONObject(i)
                            val rel = entry.getString("rel")
                            if (rel.contains("..")) continue
                            val existing = safWalk(tree)
                                .firstOrNull { it.first == rel }
                            if (existing != null &&
                                sha256(safRead(tree, existing.second)) ==
                                    entry.getString("sha256")) continue
                            val (dlCode, bytes) = request(
                                "GET", "/download?path=" +
                                    URLEncoder.encode("$mirror/$rel", "UTF-8"))
                            if (dlCode != 200 ||
                                sha256(bytes) != entry.getString("sha256")) {
                                failed++
                                continue
                            }
                            safWriteFile(tree, rel, bytes)
                            received++
                        }
                        log("$title: $received arquivo(s) recebidos do PC " +
                            "(pasta autorizada), $failed falha(s).")
                        jobResult(jobId, failed == 0,
                            "$received arquivos recebidos, $failed falhas")
                        return
                    }
                    val folder = File(androidPath)
                    val mirror = job.getString("mirror")
                    val (code, data) = request(
                        "GET", "/files?path=" + URLEncoder.encode(mirror, "UTF-8"))
                    if (code != 200) throw IllegalStateException("PC recusou ($code)")
                    val files = JSONObject(String(data)).getJSONArray("files")
                    if (files.length() == 0) {
                        throw IllegalStateException("o PC mandou lista vazia")
                    }
                    var received = 0
                    var failed = 0
                    for (i in 0 until files.length()) {
                        val entry = files.getJSONObject(i)
                        val rel = entry.getString("rel")
                        if (rel.contains("..")) continue
                        val target = File(folder, rel)
                        if (target.isFile &&
                            sha256File(target) == entry.getString("sha256")) {
                            continue  // já está igual
                        }
                        val (dlCode, bytes) = request(
                            "GET", "/download?path=" + URLEncoder.encode(
                                "$mirror/$rel", "UTF-8"))
                        if (dlCode != 200 ||
                            sha256(bytes) != entry.getString("sha256")) {
                            failed++
                            continue
                        }
                        if (target.isFile) {  // backup antes de sobrescrever
                            val backup = File(target.parentFile,
                                target.name + ".savebridge-backup-" +
                                    System.currentTimeMillis())
                            target.copyTo(backup, overwrite = false)
                        }
                        target.parentFile?.mkdirs()
                        val tmp = File(target.parentFile,
                            target.name + ".savebridge-tmp")
                        tmp.writeBytes(bytes)
                        if (!tmp.renameTo(target)) {
                            // Alguns sistemas de arquivo recusam renomear
                            // por cima; o backup já foi feito acima.
                            tmp.copyTo(target, overwrite = true)
                            tmp.delete()
                        }
                        if (sha256File(target) != entry.getString("sha256")) {
                            throw IllegalStateException(
                                "hash não confere depois de gravar $rel")
                        }
                        received++
                    }
                    // Arquivo que saiu do PC sai daqui também, mas vai
                    // para a lixeira do SaveBridge, nunca é apagado.
                    val wanted = (0 until files.length())
                        .map { files.getJSONObject(it).getString("rel") }
                        .toSet()
                    var moved = 0
                    if (failed == 0 && folder.isDirectory) {
                        folder.walkTopDown()
                            .onEnter { dir ->
                                dir.name.lowercase() !in setOf(
                                    "cache", "code_cache", "no_backup",
                                    ".savebridge-lixeira")
                            }
                            .filter { it.isFile &&
                                !it.name.contains(".savebridge-backup-") &&
                                !it.name.endsWith(".savebridge-tmp") }
                            .forEach { file ->
                                val rel = file.relativeTo(folder).path
                                    .replace(File.separatorChar, '/')
                                if (rel !in wanted) {
                                    val trash = File(folder.parentFile,
                                        ".savebridge-lixeira/" +
                                            System.currentTimeMillis() +
                                            "/" + rel)
                                    trash.parentFile?.mkdirs()
                                    if (file.renameTo(trash) ||
                                        runCatching {
                                            file.copyTo(trash, overwrite = false)
                                            file.delete()
                                        }.isSuccess) moved++
                                }
                            }
                    }
                    log("$title: $received arquivo(s) recebidos do PC" +
                        if (moved > 0) ", $moved movido(s) para a lixeira " +
                            "do SaveBridge." else ".")
                    jobResult(jobId, failed == 0,
                        "$received arquivos recebidos, $failed falhas")
                }
            }
        } catch (e: Exception) {
            log("$title: erro — ${e.message}")
            jobResult(jobId, false, e.message ?: "erro")
        }
    }

    private fun jobResult(jobId: String, ok: Boolean, detail: String) {
        try {
            request("POST", "/job-result", JSONObject()
                .put("job_id", jobId).put("ok", ok).put("detail", detail)
                .toString().toByteArray())
        } catch (e: Exception) { /* o PC percebe pelo tempo limite */ }
    }

    // -- rede -------------------------------------------------------------------
    private fun request(method: String, path: String, body: ByteArray? = null,
                        contentType: String = "application/json",
                        extraHeaders: Map<String, String> = emptyMap(),
                        authenticated: Boolean = true): Pair<Int, ByteArray> {
        val address = pcAddress ?: throw IllegalStateException("PC não encontrado")
        val fingerprint = pcFingerprint
        val conn: HttpURLConnection = if (fingerprint != null) {
            // HTTPS fixando a impressão digital do certificado do PC:
            // só aceita falar com o PC pareado (ideia do 0.9.0).
            val trustManager = object : X509TrustManager {
                override fun checkClientTrusted(
                    chain: Array<X509Certificate>, authType: String) {}
                override fun checkServerTrusted(
                    chain: Array<X509Certificate>, authType: String) {
                    val actual = sha256(chain[0].encoded)
                    if (!actual.equals(fingerprint, ignoreCase = true)) {
                        throw java.security.cert.CertificateException(
                            "impressão digital do PC não confere")
                    }
                }
                override fun getAcceptedIssuers(): Array<X509Certificate> =
                    emptyArray()
            }
            val context = SSLContext.getInstance("TLS")
            context.init(null, arrayOf(trustManager), null)
            (URL("https://$address$path").openConnection()
                as HttpsURLConnection).apply {
                sslSocketFactory = context.socketFactory
                hostnameVerifier =
                    javax.net.ssl.HostnameVerifier { _, _ -> true }
            }
        } else {
            URL("http://$address$path").openConnection()
                as HttpURLConnection
        }
        conn.requestMethod = method
        conn.connectTimeout = 10_000
        conn.readTimeout = 120_000
        conn.setRequestProperty("X-Device-Id", deviceId)
        if (authenticated) {
            prefs.getString("token", null)?.let {
                conn.setRequestProperty("X-Token", it)
            }
        }
        extraHeaders.forEach { (k, v) -> conn.setRequestProperty(k, v) }
        if (body != null) {
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", contentType)
            if (body.isNotEmpty()) conn.outputStream.use { it.write(body) }
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        return code to (stream?.readBytes() ?: ByteArray(0))
    }

    private fun sha256File(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun sha256(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data)
            .joinToString("") { "%02x".format(it) }

    companion object {
        private const val REQUEST_FOLDER = 42
        private const val DISCOVERY_PORT = 8766
        private const val MAX_FILE_SIZE = 512L * 1024 * 1024
        private const val MAX_TOTAL_SIZE = 200L * 1024 * 1024
    }
}
