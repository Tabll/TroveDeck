package cn.tabll.knowledgecenter.core

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * App-private, excluded from backup. Each filename is a digest, never a username or document title.
 */
class PrivateStore(context: Context) {
    private val directory = File(context.noBackupFilesDir, "private").apply { mkdirs() }
    private val alias = "knowledgecenter.local.v1"

    @Synchronized
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let {
            return it
        }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(
                        alias,
                        KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
                    )
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .build()
            )
            generateKey()
        }
    }

    @Synchronized
    fun write(name: String, bytes: ByteArray) {
        val cipher =
            Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(Cipher.ENCRYPT_MODE, key())
                updateAAD(name.toByteArray())
            }
        val out = File(directory, digest(name))
        val temp = File(directory, out.name + ".tmp")
        temp.outputStream().use {
            it.write(cipher.iv)
            it.write(cipher.doFinal(bytes))
            it.flush()
        }
        check(temp.renameTo(out)) { tr("本机加密保存失败") }
    }

    @Synchronized
    fun read(name: String): ByteArray? {
        val file = File(directory, digest(name))
        if (!file.exists()) return null
        val data = file.readBytes()
        require(data.size >= 28) { tr("本机加密记录无效") }
        return Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, data.copyOfRange(0, 12)))
            updateAAD(name.toByteArray())
            doFinal(data.copyOfRange(12, data.size))
        }
    }

    @Synchronized
    fun remove(name: String) {
        File(directory, digest(name)).delete()
    }

    @Synchronized
    fun clear() {
        directory.listFiles()?.forEach { it.delete() }
    }
}

fun digest(value: String): String = digest(value.toByteArray())

fun digest(value: ByteArray): String =
    java.security.MessageDigest.getInstance("SHA-256").digest(value).joinToString("") {
        "%02x".format(it)
    }
