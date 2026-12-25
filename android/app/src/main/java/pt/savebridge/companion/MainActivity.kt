package pt.savebridge.companion

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.UUID
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("savebridge", MODE_PRIVATE) }
    private lateinit var status: TextView
    private lateinit var closed: CheckBox
    private lateinit var folderList: LinearLayout
    private lateinit var host: EditText
    private lateinit var port: EditText
    private lateinit var code: EditText
    private lateinit var pin: EditText

    @Volatile private var running = false
    @Volatile private var session = 0
    @Volatile private var gamesClosed = false
    private var pendingPackage = ""
    private var pendingLabel = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 32, 32, 32)
        }
        fun label(text: String) = TextView(this).also { it.text = text; page.addView(it) }
        fun field(hint: String, value: String) = EditText(this).also {
            it.hint = hint; it.setText(value); it.isSingleLine = true; page.addView(it)
        }
        fun button(text: String, action: () -> Unit) = Button(this).also {
            it.text = text; it.setOnClickListener { action() }; page.addView(it)
        }

        status = label("Desligado.")
        label("Emparelhamento (dados mostrados no computador)")
        host = field("Endereço do PC", prefs.getString("host", "")!!)
        port = field("Porta", prefs.getString("port", "47821")!!)
        code = field("Código de 8 dígitos", "")
        pin = field("Impressão digital", prefs.getString("pin", "")!!)
        button("Emparelhar") { pair() }
        closed = CheckBox(this).also {
            it.text = "Confirmo que fechei os jogos neste telemóvel"
            it.setOnCheckedChangeListener { _, checked -> gamesClosed = checked }
            page.addView(it)
        }
        button("Ligar") { connect() }
        button("Desligar") { disconnect("Desligado.") }
        button("Autorizar pasta de saves") { chooseApp() }
        folderList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; page.addView(this) }
        button("Apagar emparelhamento") {
            disconnect("Emparelhamento apagado. Revogue também o dispositivo no computador.")
            prefs.edit().remove("token").remove("pin").apply()
            pin.setText("")
        }
        setContentView(ScrollView(this).apply { addView(page) })
        showFolders()
        handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    private fun handleLink(intent: Intent?) {
        val uri = intent?.data ?: return
        if (uri.scheme != "savebridge") return
        // o link apenas preenche o formulário; o utilizador tem de tocar em Emparelhar
        host.setText(uri.getQueryParameter("h") ?: "")
        port.setText(uri.getQueryParameter("p") ?: "")
        code.setText(uri.getQueryParameter("c") ?: "")
        pin.setText(uri.getQueryParameter("f") ?: "")
        status.text = "Confirme os dados e toque em Emparelhar."
    }

    private fun show(text: String) = runOnUiThread { status.text = text }

    private fun pair() {
        val address = host.text.toString().trim()
        val number = port.text.toString().toIntOrNull()
        val print = pin.text.toString().replace(" ", "").lowercase()
        if (address.isEmpty() || number == null || print.length < 16) {
            return show("Preencha endereço, porta, código e impressão digital (16 caracteres ou mais).")
        }
        AlertDialog.Builder(this)
            .setTitle("Emparelhar com $address?")
            .setMessage("Confirme que o computador mostra a impressão digital ${print.take(16)}")
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Confirmar") { _, _ ->
                val entered = code.text.toString().trim()
                disconnect("A aguardar confirmação no computador…")
                thread {
                    try {
                        val api = Api(address, number, print)
                        val reply = api.post("/v1/pair", JSONObject().put("code", entered).put("name", Build.MODEL))
                        prefs.edit().putString("host", address).putString("port", number.toString())
                            .putString("pin", api.fingerprint).putString("token", reply.getString("token")).apply()
                        show("Emparelhado. Autorize uma pasta e toque em Ligar.")
                    } catch (error: Exception) {
                        show("Emparelhamento falhou: ${error.message}")
                    }
                }
            }.show()
    }

    private fun apps(): List<Triple<String, String, String>> {
        val query = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        return packageManager.queryIntentActivities(query, 0).mapNotNull { info ->
            val name = info.activityInfo.packageName
            if (name == packageName) return@mapNotNull null
            val version = runCatching { packageManager.getPackageInfo(name, 0).versionName }.getOrNull() ?: ""
            Triple(info.loadLabel(packageManager).toString(), name, version)
        }.distinctBy { it.second }.sortedBy { it.first.lowercase() }
    }

    private fun chooseApp() {
        val all = apps()
        AlertDialog.Builder(this)
            .setTitle("De que jogo é a pasta?")
            .setItems(all.map { "${it.first}\n${it.second}" }.toTypedArray()) { _, index ->
                pendingLabel = all[index].first
                pendingPackage = all[index].second
                prefs.edit().putString("pendingLabel", pendingLabel).putString("pendingPackage", pendingPackage).apply()
                startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), 1)
            }.show()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val tree = data?.data ?: return
        if (requestCode != 1 || resultCode != RESULT_OK) return
        contentResolver.takePersistableUriPermission(
            tree, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        )
        val folders = folders()
        folders.put(
            JSONObject().put("id", UUID.randomUUID().toString()).put("uri", tree.toString())
                .put("label", prefs.getString("pendingLabel", ""))
                .put("package", prefs.getString("pendingPackage", ""))
        )
        prefs.edit().putString("folders", folders.toString()).apply()
        showFolders()
    }

    private fun folders() = JSONArray(prefs.getString("folders", "[]"))

    private fun showFolders() {
        folderList.removeAllViews()
        val all = folders()
        for (i in 0 until all.length()) {
            val item = all.getJSONObject(i)
            folderList.addView(Button(this).apply {
                text = "Revogar: ${item.getString("label")} (${Uri.parse(item.getString("uri")).lastPathSegment})"
                setOnClickListener { revokeFolder(item.getString("id")) }
            })
        }
    }

    private fun revokeFolder(id: String) {
        val all = folders()
        val kept = JSONArray()
        for (i in 0 until all.length()) {
            val item = all.getJSONObject(i)
            if (item.getString("id") != id) kept.put(item)
            else runCatching {
                contentResolver.releasePersistableUriPermission(
                    Uri.parse(item.getString("uri")),
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
            }
        }
        prefs.edit().putString("folders", kept.toString()).apply()
        showFolders()
    }

    private fun hello(api: Api) {
        val list = JSONArray()
        val all = folders()
        for (i in 0 until all.length()) {
            val item = all.getJSONObject(i)
            list.put(JSONObject(item.toString()).apply { remove("uri") })
        }
        val installed = JSONArray()
        apps().forEach { installed.put(JSONObject().put("label", it.first).put("package", it.second).put("version", it.third)) }
        api.post("/v1/hello", JSONObject().put("folders", list).put("apps", installed).put("games_closed", gamesClosed))
    }

    private fun connect() {
        val token = prefs.getString("token", "")!!
        if (token.isEmpty()) return show("Emparelhe primeiro.")
        if (running) return
        running = true
        val mine = ++session
        val address = host.text.toString().trim()
        val number = port.text.toString().toIntOrNull() ?: 47821
        prefs.edit().putString("host", address).putString("port", number.toString()).apply()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        show("A ligar…")
        thread {
            val api = Api(address, number, prefs.getString("pin", "")!!, token)
            while (running && mine == session) {
                try {
                    hello(api)
                    show("Ligado. Mantenha esta aplicação aberta.")
                    val job = api.get("/v1/job").optJSONObject("job")
                    if (job != null && running && mine == session) execute(api, job)
                } catch (error: Exception) {
                    if (mine == session) show("Sem ligação: ${error.message}")
                    Thread.sleep(3000)
                }
            }
        }
    }

    private fun folder(id: String): Folder {
        val all = folders()
        for (i in 0 until all.length()) {
            val item = all.getJSONObject(i)
            if (item.getString("id") == id) return Folder(this, Uri.parse(item.getString("uri")))
        }
        throw IOException("pasta não autorizada")
    }

    private fun execute(api: Api, job: JSONObject) {
        val id = job.getString("id")
        val result = JSONObject()
        try {
            val op = job.getString("op")
            if (op == "cancelled") return
            val target = folder(job.getString("folder"))
            val path = job.getString("path")
            if ((op == "write" || op == "delete") && !gamesClosed) {
                throw IOException("confirme no telemóvel que os jogos estão fechados")
            }
            when (op) {
                "list" -> result.put("files", target.list())
                "read" -> api.upload(id, target.read(path))
                "write" -> {
                    val data = api.download(id)
                    if (sha256(data) != job.getString("sha256")) throw IOException("transferência corrompida")
                    // o utilizador pode ter saído para jogar durante a transferência
                    if (!gamesClosed) throw IOException("a confirmação de jogos fechados foi anulada")
                    target.write(path, data)
                }
                "delete" -> target.delete(path)
                else -> throw IOException("operação desconhecida")
            }
            result.put("ok", true)
        } catch (error: Throwable) { // inclui falta de memória em ficheiros grandes
            result.put("ok", false).put("error", error.message ?: error.javaClass.simpleName)
        }
        api.post("/v1/result/$id", result)
    }

    private fun disconnect(message: String) {
        running = false
        session++
        closed.isChecked = false
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        status.text = message
    }

    override fun onStop() {
        super.onStop()
        // sair da aplicação (por exemplo, para jogar) anula a confirmação de jogos fechados
        closed.isChecked = false
    }

    override fun onDestroy() {
        running = false
        super.onDestroy()
    }
}
