package com.v2ray.ang.shield

import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import androidx.core.content.FileProvider
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.util.AppUpdateInfo
import java.io.File

object ShieldApkDownloader {

    private const val PREFS = "shield_update_download"
    private const val KEY_ID = "download_id"
    private const val KEY_URL = "download_url"
    private const val KEY_CODE = "download_code"

    fun enqueue(context: Context, info: AppUpdateInfo): Long? {
        val appCtx = context.applicationContext
        val oldId = prefs(appCtx).getLong(KEY_ID, -1L)
        if (oldId > 0) runCatching {
            appCtx.getSystemService(DownloadManager::class.java).remove(oldId)
        }

        val fileName = "TaskoVPN_${info.versionCode}.apk"
        val dest = File(appCtx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), fileName)
        if (dest.exists()) runCatching { dest.delete() }

        val req = DownloadManager.Request(Uri.parse(info.apkUrl))
            .setTitle("TASKO VPN ${info.versionName}")
            .setDescription("Загрузка обновления")
            .setMimeType("application/vnd.android.package-archive")
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalFilesDir(appCtx, Environment.DIRECTORY_DOWNLOADS, fileName)
            .setAllowedOverMetered(true)
            .setAllowedOverRoaming(false)

        val dm = appCtx.getSystemService(DownloadManager::class.java) ?: return null
        val id = runCatching { dm.enqueue(req) }.getOrNull() ?: return null
        prefs(appCtx).edit()
            .putLong(KEY_ID, id)
            .putString(KEY_URL, info.apkUrl)
            .putInt(KEY_CODE, info.versionCode)
            .apply()
        return id
    }

    fun getStatus(context: Context): Int {
        val appCtx = context.applicationContext
        val id = prefs(appCtx).getLong(KEY_ID, -1L)
        if (id <= 0) return -1
        val dm = appCtx.getSystemService(DownloadManager::class.java) ?: return -1
        val cursor = runCatching {
            dm.query(DownloadManager.Query().setFilterById(id))
        }.getOrNull() ?: return -1
        cursor.use {
            if (!it.moveToFirst()) return -1
            val idx = it.getColumnIndex(DownloadManager.COLUMN_STATUS)
            return if (idx >= 0) it.getInt(idx) else -1
        }
    }

    fun getLocalUri(context: Context): Uri? {
        val appCtx = context.applicationContext
        val id = prefs(appCtx).getLong(KEY_ID, -1L)
        if (id <= 0) return null
        val dm = appCtx.getSystemService(DownloadManager::class.java) ?: return null
        val cursor = runCatching {
            dm.query(DownloadManager.Query().setFilterById(id))
        }.getOrNull() ?: return null
        cursor.use {
            if (!it.moveToFirst()) return null
            val statusIdx = it.getColumnIndex(DownloadManager.COLUMN_STATUS)
            val status = if (statusIdx >= 0) it.getInt(statusIdx) else -1
            if (status != DownloadManager.STATUS_SUCCESSFUL) return null
            val localIdx = it.getColumnIndex(DownloadManager.COLUMN_LOCAL_URI)
            val local = if (localIdx >= 0) it.getString(localIdx) else null
            return local?.let { Uri.parse(it) }
        }
    }

    fun install(context: Context): Boolean {
        val appCtx = context.applicationContext
        val localUri = getLocalUri(appCtx) ?: return false
        val file = localUri.path?.let { File(it) } ?: return false
        if (!file.exists()) return false

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val canInstall = appCtx.packageManager.canRequestPackageInstalls()
            if (!canInstall) {
                val intent = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply {
                    data = Uri.parse("package:${appCtx.packageName}")
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                runCatching { appCtx.startActivity(intent) }
                return false
            }
        }

        val contentUri = FileProvider.getUriForFile(
            appCtx,
            "${BuildConfig.APPLICATION_ID}.cache",
            file
        )
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(contentUri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return runCatching { appCtx.startActivity(intent); true }.getOrDefault(false)
    }

    fun clear(context: Context) {
        prefs(context.applicationContext).edit().clear().apply()
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
