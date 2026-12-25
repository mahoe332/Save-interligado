package pt.savebridge.companion

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.security.MessageDigest

/** Operações dentro de uma pasta autorizada pelo utilizador através do Storage Access Framework. */
class Folder(private val context: Context, tree: Uri) {
    private val root = DocumentFile.fromTreeUri(context, tree)?.takeIf { it.canRead() && it.canWrite() }
        ?: throw IOException("Pasta inacessível. Volte a autorizá-la.")

    private fun parts(path: String): List<String> {
        val parts = path.split("/")
        if (path.contains('\\') || parts.any { it.isEmpty() || it == "." || it == ".." }) {
            throw IOException("caminho inválido")
        }
        return parts
    }

    private fun parent(path: String, create: Boolean): DocumentFile? {
        var folder = root
        for (name in parts(path).dropLast(1)) {
            val next = folder.findFile(name)
            folder = when {
                next != null && next.isDirectory -> next
                next == null && create -> folder.createDirectory(name) ?: throw IOException("não criou a pasta $name")
                next == null -> return null
                else -> throw IOException("$name não é uma pasta")
            }
        }
        return folder
    }

    private fun find(path: String): DocumentFile? =
        parent(path, false)?.findFile(parts(path).last())?.takeIf { it.isFile }

    private fun bytes(file: DocumentFile): ByteArray =
        context.contentResolver.openInputStream(file.uri)?.use { it.readLimited() }
            ?: throw IOException("não foi possível ler ${file.name}")

    /** Hash e tamanho sem carregar o ficheiro inteiro para memória. */
    private fun digest(file: DocumentFile): Pair<String, Int> {
        val hash = MessageDigest.getInstance("SHA-256")
        var size = 0
        context.contentResolver.openInputStream(file.uri)?.use { stream ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val count = stream.read(buffer)
                if (count < 0) break
                size += count
                if (size > MAX_BYTES) throw IOException("ficheiro demasiado grande: ${file.name}")
                hash.update(buffer, 0, count)
            }
        } ?: throw IOException("não foi possível ler ${file.name}")
        return hash.digest().joinToString("") { "%02x".format(it) } to size
    }

    fun list(): JSONArray {
        val result = JSONArray()
        fun walk(folder: DocumentFile, prefix: String, depth: Int) {
            for (item in folder.listFiles()) {
                val name = item.name ?: continue
                if (item.isDirectory) {
                    if (depth >= 15) throw IOException("pastas demasiado profundas: escolha uma subpasta")
                    walk(item, "$prefix$name/", depth + 1)
                } else if (!name.endsWith(".sbtmp") && !name.endsWith(".sbold")) {
                    if (result.length() >= 2000) throw IOException("demasiados ficheiros: escolha uma subpasta")
                    val (hash, size) = digest(item)
                    result.put(
                        JSONObject().put("path", prefix + name).put("size", size)
                            .put("sha256", hash).put("modified", item.lastModified() / 1000.0)
                    )
                }
            }
        }
        walk(root, "", 0)
        return result
    }

    fun read(path: String): ByteArray = bytes(find(path) ?: throw IOException("ficheiro inexistente: $path"))

    fun delete(path: String) {
        val file = find(path) ?: return
        if (!file.delete()) throw IOException("não foi possível apagar $path")
    }

    /**
     * O SAF não garante substituição atómica. Escreve-se e verifica-se um temporário, depois trocam-se os
     * nomes; o original só é apagado no fim.
     */
    fun write(path: String, data: ByteArray) {
        val folder = parent(path, true)!!
        val name = parts(path).last()
        val tempName = "$name.sbtmp"
        val oldName = "$name.sbold"
        folder.findFile(tempName)?.delete()
        val original = folder.findFile(name)
        if (original == null && folder.findFile(oldName) != null) {
            throw IOException("Existe $oldName de uma escrita interrompida. Renomeie-o para $name.")
        }
        folder.findFile(oldName)?.delete()
        val temp = folder.createFile("application/octet-stream", tempName) ?: throw IOException("não criou $tempName")
        try {
            context.contentResolver.openOutputStream(temp.uri, "wt")?.use { it.write(data) }
                ?: throw IOException("não foi possível escrever $path")
            if (digest(temp).first != sha256(data)) throw IOException("verificação falhou: $path")
            if (original != null && !original.renameTo(oldName)) throw IOException("não foi possível preservar $path")
            if (!temp.renameTo(name) || temp.name != name) {
                folder.findFile(oldName)?.renameTo(name)
                throw IOException("não foi possível substituir $path")
            }
            folder.findFile(oldName)?.delete()
        } finally {
            folder.findFile(tempName)?.delete()
        }
    }
}
