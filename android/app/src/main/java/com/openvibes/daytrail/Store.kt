package com.openvibes.daytrail

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class Store(context: Context) {
    val prefs = context.getSharedPreferences("daytrail", Context.MODE_PRIVATE)
    val server
        get() = prefs.getString("server", "").orEmpty()

    val email
        get() = prefs.getString("email", "").orEmpty()

    val sessionIdentity
        get() = prefs.getString("token", null)

    val token
        get() = prefs.getString("token", null)?.let(::decrypt)

    fun api() = token?.let { Api(server, it) }

    fun save(base: String, result: org.json.JSONObject) {
        prefs
            .edit()
            .putString("server", base)
            .putString("token", encrypt(result.getString("token")))
            .putString("email", result.getJSONObject("user").getString("email"))
            .commit()
    }

    fun clear() {
        prefs.edit().clear().putString("server", server).commit()
    }

    private fun secretKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let {
            return it
        }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(
                    ALIAS,
                    KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
                )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, secretKey())
        return Base64.encodeToString(c.iv + c.doFinal(plain.toByteArray()), Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? =
        try {
            val raw = Base64.decode(stored, Base64.NO_WRAP)
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw, 0, 12))
            String(c.doFinal(raw, 12, raw.size - 12))
        } catch (_: Exception) {
            null
        }

    companion object {
        private const val ALIAS = "daytrail-token"
    }
}
