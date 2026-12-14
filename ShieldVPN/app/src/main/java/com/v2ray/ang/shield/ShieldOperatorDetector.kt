package com.v2ray.ang.shield

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SubscriptionManager
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Определяет оператора SIM-карты по PLMN (MCC+MNC) для авто-режима.
 *
 * Важно: PLMN говорит только «какой оператор», но не подтверждает, что
 * zero-rating включён. Списки доменов — best-effort подсказка с бэкенда;
 * если оператор блокирует по IP/ASN, одну только смену SNI обход не спасает.
 */
object ShieldOperatorDetector {

    private val OPERATOR_NAMES = linkedMapOf(
        "250-01" to "МТС",
        "250-02" to "МегаФон",
        "250-99" to "Билайн",
        "250-20" to "t2 / Tele2",
        "250-19" to "Альфа-Связь",
        "250-50" to "SberMobile",
        "250-45" to "Газпромбанк Мобайл",
        "250-35" to "МОТИВ",
    )

    private val OPERATOR_SNI = mapOf(
        "250-01" to listOf("yandex.ru", "gosuslugi.ru", "ozon.ru", "mail.ru", "vk.com"),
        "250-02" to listOf("vk.com", "mail.ru", "ok.ru", "wildberries.ru"),
        "250-99" to listOf("yandex.ru", "avito.ru", "mail.ru", "gosuslugi.ru"),
        "250-20" to listOf("ok.ru", "wildberries.ru", "vk.com", "sber.ru"),
        "250-19" to listOf("alfa-bank.ru", "yandex.ru", "vk.com"),
        "250-50" to listOf("sber.ru", "gosuslugi.ru", "yandex.ru"),
        "250-45" to listOf("gazprombank.ru", "gosuslugi.ru", "mail.ru"),
        "250-35" to listOf("vk.com", "ok.ru", "yandex.ru"),
    )

    private val SHARED_DOMAINS = listOf(
        "yandex.ru", "ya.ru", "vk.com", "mail.ru", "ok.ru",
        "gosuslugi.ru", "nalog.gov.ru", "mos.ru", "spb.ru", "mvd.ru",
        "sber.ru", "tinkoff.ru", "vtb.ru", "alfa-bank.ru", "gazprombank.ru",
        "ozon.ru", "wildberries.ru", "avito.ru", "drom.ru", "cian.ru",
        "russianpost.ru", "pochta.ru", "yandex.net", "vkuserlive.com",
    )

    /** Приводит PLMN из TelephonyManager к каноническому виду `250-01`. */
    fun normalizePlmn(raw: String?): String {
        val digits = raw.orEmpty().filter { it.isDigit() }
        return when {
            digits.length == 5 -> "${digits.substring(0, 3)}-${digits.substring(3)}"
            digits.length == 6 && digits.startsWith("250") ->
                "${digits.substring(0, 3)}-${digits.substring(3, 5)}"
            else -> ""
        }
    }

    fun operatorName(plmn: String?): String {
        val code = normalizePlmn(plmn)
        return OPERATOR_NAMES[code] ?: "Другой оператор"
    }

    /** Домены для zerorating-правил: SNI оператора + общий белый список. */
    fun operatorDomains(plmn: String?): List<String> {
        val code = normalizePlmn(plmn)
        return (OPERATOR_SNI[code].orEmpty() + SHARED_DOMAINS).distinct()
    }

    /**
     * Operator hint from the worker by the client's public IP/ASN. No phone
     * permission is needed: the panel already sees this IP when serving a
     * subscription. Returns "" on any network error so callers can fall back.
     */
    fun detectByNetwork(context: Context): String = runCatching {
        val bases = ShieldConfig.PANEL_API_BASE_URLS.ifEmpty { listOf(ShieldConfig.PANEL_API_BASE_URL) }
        for (rawBase in bases) {
            val base = rawBase.trimEnd('/')
            if (base.isBlank()) continue
            val code = runCatching {
                val connection = (URL("$base/api/operator").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 1_500
                    readTimeout = 1_500
                    requestMethod = "GET"
                }
                try {
                    if (connection.responseCode !in 200..299) return@runCatching ""
                    val body = connection.inputStream.bufferedReader().use { it.readText() }
                    normalizePlmn(JSONObject(body).optString("plmn"))
                } finally {
                    connection.disconnect()
                }
            }.getOrDefault("")
            if (code.isNotBlank()) return@runCatching code
        }
        ""
    }.getOrDefault("")

    /** PLMN активной SIM. Возвращает "" если разрешения нет или телефона нет. */
    fun detect(context: Context): String = runCatching {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) !=
            PackageManager.PERMISSION_GRANTED
        ) return ""

        val manager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            val subId = SubscriptionManager.getDefaultDataSubscriptionId()
            if (subId != SubscriptionManager.INVALID_SUBSCRIPTION_ID) {
                context.getSystemService(TelephonyManager::class.java)
                    ?.createForSubscriptionId(subId)
            } else null
        } else null

        val telephony = manager ?: context.getSystemService(Context.TELEPHONY_SERVICE) as? TelephonyManager
        val raw = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            telephony?.simOperator
        } else null
        normalizePlmn(raw?.takeIf { it.isNotBlank() } ?: telephony?.networkOperator)
    }.getOrDefault("")
}
