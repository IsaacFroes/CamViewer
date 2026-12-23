package io.github.isaacfroes.camviewer

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private var multicastLock: WifiManager.MulticastLock? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "camviewer/net").setMethodCallHandler { call, result ->
            when (call.method) {
                // Android drops multicast/broadcast replies (camera discovery) without this lock.
                "acquireMulticast" -> {
                    val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
                    if (multicastLock == null) {
                        multicastLock = wifi.createMulticastLock("camviewer-discovery").apply { setReferenceCounted(false) }
                    }
                    multicastLock?.acquire()
                    result.success(null)
                }
                "releaseMulticast" -> {
                    multicastLock?.let { if (it.isHeld) it.release() }
                    result.success(null)
                }
                // a camera recording into an .mp4 (Mp4Writer), off the main thread
                "toMp4" -> {
                    val src = call.argument<String>("src")!!
                    val dst = call.argument<String>("dst")!!
                    Thread {
                        try {
                            Mp4Writer.write(File(src), File(dst))
                            runOnUiThread { result.success(null) }
                        } catch (e: Throwable) {
                            runOnUiThread { result.error("mp4", e.message ?: e.toString(), null) }
                        }
                    }.start()
                }
                "saveVideo" -> {
                    val path = call.argument<String>("path")!!
                    val name = call.argument<String>("name")!!
                    Thread {
                        try {
                            saveVideo(File(path), name)
                            runOnUiThread { result.success(null) }
                        } catch (e: Throwable) {
                            runOnUiThread { result.error("save", e.message ?: e.toString(), null) }
                        }
                    }.start()
                }
                "saveImage" -> {
                    try {
                        val bytes = call.argument<ByteArray>("bytes")!!
                        val name = call.argument<String>("name")!!
                        saveImage(bytes, name)
                        result.success(null)
                    } catch (e: Exception) {
                        result.error("save", e.message, null)
                    }
                }
                else -> result.notImplemented()
            }
        }
    }

    /** Puts a snapshot in the gallery, under Pictures/CamViewer. */
    private fun saveImage(bytes: ByteArray, name: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, name)
                put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
                put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/CamViewer")
                put(MediaStore.Images.Media.IS_PENDING, 1)
            }
            val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("MediaStore insert failed")
            contentResolver.openOutputStream(uri)!!.use { it.write(bytes) }
            values.clear()
            values.put(MediaStore.Images.Media.IS_PENDING, 0)
            contentResolver.update(uri, values, null, null)
        } else {
            @Suppress("DEPRECATION")
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), "CamViewer")
            dir.mkdirs()
            val file = File(dir, name)
            file.writeBytes(bytes)
            MediaScannerConnection.scanFile(this, arrayOf(file.path), arrayOf("image/jpeg"), null)
        }
    }

    /** Puts a copy of a video in the gallery, under Movies/CamViewer. */
    private fun saveVideo(src: File, name: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Video.Media.DISPLAY_NAME, name)
                put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
                put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/CamViewer")
                put(MediaStore.Video.Media.IS_PENDING, 1)
            }
            val uri = contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("MediaStore insert failed")
            try {
                contentResolver.openOutputStream(uri)!!.use { out -> src.inputStream().use { it.copyTo(out) } }
            } catch (e: Exception) {
                contentResolver.delete(uri, null, null)
                throw e
            }
            values.clear()
            values.put(MediaStore.Video.Media.IS_PENDING, 0)
            contentResolver.update(uri, values, null, null)
        } else {
            @Suppress("DEPRECATION")
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MOVIES), "CamViewer")
            dir.mkdirs()
            val file = File(dir, name)
            src.copyTo(file, overwrite = true)
            MediaScannerConnection.scanFile(this, arrayOf(file.path), arrayOf("video/mp4"), null)
        }
    }

    override fun onDestroy() {
        multicastLock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }
}
