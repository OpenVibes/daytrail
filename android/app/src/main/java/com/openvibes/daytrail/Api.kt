package com.openvibes.daytrail

import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withContext
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

class ApiError(val code: Int, message: String) : IOException(message)

class Api(val base: String, private val token: String? = null) {
    private val origin = base.toHttpUrl()
    val mediaClient =
        client
            .newBuilder()
            .addInterceptor { chain ->
                val request = chain.request()
                val url = request.url
                val local =
                    url.scheme == origin.scheme &&
                        url.host == origin.host &&
                        url.port == origin.port
                chain.proceed(
                    if (local && token != null && url.queryParameter("sig") == null)
                        request.newBuilder().header("Authorization", "Bearer $token").build()
                    else request
                )
            }
            .build()

    fun imageUrl(path: String) = origin.resolve(path)?.toString()

    private fun request(path: String, params: Map<String, String>): Request.Builder {
        val url = "$base/api/v1/$path".toHttpUrl().newBuilder()
        params.filterValues { it.isNotBlank() }.forEach { (k, v) -> url.addQueryParameter(k, v) }
        return Request.Builder().url(url.build()).apply {
            token?.let { header("Authorization", "Bearer $it") }
        }
    }

    suspend fun get(path: String, params: Map<String, String> = emptyMap()) =
        call(request(path, params).build())

    suspend fun write(path: String, body: JSONObject = JSONObject(), method: String = "POST") =
        call(
            request(path, emptyMap())
                .method(method, body.toString().toRequestBody("application/json".toMediaType()))
                .build()
        )

    private suspend fun call(request: Request): JSONObject =
        withContext(Dispatchers.IO) {
            client.newCall(request).execute().use { r ->
                val raw = r.body?.string().orEmpty()
                if (!r.isSuccessful)
                    throw ApiError(
                        r.code,
                        runCatching { JSONObject(raw).getString("detail") }
                            .getOrDefault("Server returned HTTP ${r.code}"),
                    )
                try {
                    JSONObject(raw)
                } catch (e: org.json.JSONException) {
                    throw IOException("The server returned an unreadable Daytrail response.", e)
                }
            }
        }

    fun stream() =
        callbackFlow<JSONObject> {
            val call =
                streams.newCall(
                    request("stream", emptyMap()).header("Accept", "text/event-stream").build()
                )
            call.enqueue(
                object : Callback {
                    override fun onFailure(call: Call, e: IOException) {
                        close(e)
                    }

                    override fun onResponse(call: Call, response: Response) {
                        try {
                            response.use {
                                if (!it.isSuccessful)
                                    throw ApiError(it.code, "Live connection failed")
                                val source = it.body!!.source()
                                while (!call.isCanceled()) {
                                    val line = source.readUtf8Line() ?: break
                                    if (line.startsWith("data:"))
                                        trySend(JSONObject(line.substringAfter(':').trim()))
                                }
                            }
                            close(IOException("Stream ended"))
                        } catch (e: Exception) {
                            close(e)
                        }
                    }
                }
            )
            awaitClose { call.cancel() }
        }

    companion object {
        private val client = OkHttpClient.Builder().callTimeout(25, TimeUnit.SECONDS).build()
        private val streams =
            client
                .newBuilder()
                .callTimeout(0, TimeUnit.SECONDS)
                .readTimeout(55, TimeUnit.SECONDS)
                .build()

        fun normalize(raw: String): String {
            val url = raw.trim().trimEnd('/').toHttpUrl()
            require(
                url.username.isEmpty() &&
                    url.password.isEmpty() &&
                    url.query == null &&
                    url.fragment == null
            ) {
                "Enter the server address without credentials, query, or fragment."
            }
            return url.toString().trimEnd('/')
        }
    }
}
