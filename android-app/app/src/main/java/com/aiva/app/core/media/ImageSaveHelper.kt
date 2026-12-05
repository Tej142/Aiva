package com.aiva.app.core.media

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File

object ImageSaveHelper {
    suspend fun saveToGallery(
        context: Context,
        okHttpClient: OkHttpClient,
        imageUrl: String?,
        base64Data: String?,
        filename: String = "AIVA_${System.currentTimeMillis()}.jpg"
    ): Result<String> = withContext(Dispatchers.IO) {
        try {
            val bytes: ByteArray = when {
                !base64Data.isNullOrBlank() -> Base64.decode(base64Data, Base64.DEFAULT)
                !imageUrl.isNullOrBlank() -> {
                    val req = Request.Builder().url(imageUrl).build()
                    okHttpClient.newCall(req).execute().use { resp ->
                        if (!resp.isSuccessful) error("Download failed (HTTP ${resp.code})")
                        resp.body?.bytes() ?: error("Empty image body")
                    }
                }
                else -> error("No image source available")
            }

            val resolver = context.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, filename)
                put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_PICTURES}/AIVA")
                    put(MediaStore.Images.Media.IS_PENDING, 1)
                } else {
                    val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), "AIVA")
                    dir.mkdirs()
                    put(MediaStore.Images.Media.DATA, File(dir, filename).absolutePath)
                }
            }
            val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                ?: error("Failed creating MediaStore entry")

            resolver.openOutputStream(uri)?.use { out ->
                out.write(bytes)
            } ?: error("Failed opening image output stream")

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                values.clear()
                values.put(MediaStore.Images.Media.IS_PENDING, 0)
                resolver.update(uri, values, null, null)
            }
            Result.success("Saved to Pictures/AIVA/$filename")
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }
}
