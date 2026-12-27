package app.link.mobile

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit
import okhttp3.OkHttpClient
import okhttp3.Request

/** Shared OkHttp 5 client with strict non-redirect security defaults and bounded reads. */
internal object LumaHttp {
    val client: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(true)
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
    }

    data class ResponseData(
        val code: Int,
        val body: ByteArray,
        val headers: Map<String, List<String>>,
    )

    @Throws(IOException::class)
    fun get(
        url: String,
        headers: Map<String, String>,
        maxBytes: Int = 131_072,
    ): ResponseData {
        val builder = Request.Builder().url(url).get()
        for ((k, v) in headers) {
            builder.header(k, v)
        }
        client.newCall(builder.build()).execute().use { resp ->
            val code = resp.code
            val headerMap = resp.headers.toMultimap()
            val bodyBytes = resp.body.byteStream().use { input ->
                val out = ByteArrayOutputStream()
                val buf = ByteArray(4096)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    if (out.size() + n > maxBytes) {
                        throw IOException("Response body exceeds limit ($maxBytes bytes)")
                    }
                    out.write(buf, 0, n)
                }
                out.toByteArray()
            }
            return ResponseData(code = code, body = bodyBytes, headers = headerMap)
        }
    }
}
