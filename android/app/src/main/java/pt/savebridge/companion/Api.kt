package pt.savebridge.companion

import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** Impressão digital SHA-256, em hexadecimal. */
fun sha256(bytes: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

const val MAX_BYTES = 256 * 1024 * 1024

fun InputStream.readLimited(limit: Int = MAX_BYTES): ByteArray {
    val out = java.io.ByteArrayOutputStream()
    val buffer = ByteArray(64 * 1024)
    while (true) {
        val count = read(buffer)
        if (count < 0) break
        if (out.size() + count > limit) throw IOException("ficheiro demasiado grande")
        out.write(buffer, 0, count)
    }
    return out.toByteArray()
}

/**
 * Cliente HTTPS que só aceita o certificado cuja impressão digital começa por [pin].
 * A verificação do nome do servidor é substituída por esta fixação do certificado.
 */
class Api(private val host: String, private val port: Int, private val pin: String, var token: String = "") {
    var fingerprint = ""
        private set

    private val context: SSLContext = SSLContext.getInstance("TLS").apply {
        init(null, arrayOf(object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
                throw CertificateException("não suportado")

            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                val found = sha256(chain[0].encoded)
                if (pin.length < 16 || !found.startsWith(pin.lowercase())) {
                    throw CertificateException("Certificado diferente do emparelhado.")
                }
                fingerprint = found
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }), null)
    }

    private fun request(method: String, path: String, body: ByteArray?, type: String): ByteArray {
        val connection = URL("https", host, port, path).openConnection() as HttpsURLConnection
        connection.sslSocketFactory = context.socketFactory
        connection.setHostnameVerifier { _, _ -> true }
        connection.requestMethod = method
        connection.connectTimeout = 10_000
        connection.readTimeout = 90_000
        if (token.isNotEmpty()) connection.setRequestProperty("Authorization", "Bearer $token")
        try {
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", type)
                connection.setFixedLengthStreamingMode(body.size)
                connection.outputStream.use { it.write(body) }
            }
            val status = connection.responseCode
            if (status != 200) {
                val text = connection.errorStream?.use { String(it.readLimited(65536)) } ?: ""
                val message = runCatching { JSONObject(text).getString("error") }.getOrDefault("erro $status")
                throw IOException(message)
            }
            return connection.inputStream.use { it.readLimited() }
        } finally {
            connection.disconnect()
        }
    }

    fun get(path: String) = JSONObject(String(request("GET", path, null, "")))
    fun post(path: String, json: JSONObject) =
        JSONObject(String(request("POST", path, json.toString().toByteArray(), "application/json")))

    fun download(job: String) = request("GET", "/v1/blob/$job", null, "")
    fun upload(job: String, data: ByteArray) {
        request("POST", "/v1/blob/$job", data, "application/octet-stream")
    }
}
