package com.v2ray.ang.shield

/**
 * Smart RU split tunneling: keep common RU/banking/government apps outside VPN.
 * This reduces false positives and improves access to services that dislike foreign IPs.
 * Only package names are used; no traffic inspection.
 */
object ShieldSmartSplitPolicy {

    /** Packages that should go DIRECT (bypass VPN) when smart split is enabled. */
    val DIRECT_PACKAGES: Set<String> = linkedSetOf(
        // Banks / finance
        "ru.sberbankmobile",
        "com.idamob.tinkoff.android",
        "ru.tinkoff.mb.kids",
        "ru.tinkoff.mvno",
        "ru.tbank.online",
        "ru.vtb24.mobilebanking.android",
        "ru.alfabank.mobile.android",
        "ru.raiffeisennews",
        "ru.mkb.mobile",
        "ru.gazprombank.android.mobilebank.app",
        "com.openbank.mobile",
        "ru.yoomoney.sdk.kassa.payments.example.release",
        "ru.yoo.money",
        "ru.yoomoney.app",
        "com.yandex.bank",
        "ru.sber.spasibo",

        // Government / public services
        "ru.rostel",
        "ru.gosuslugi.auto",
        "ru.gosuslugi.goskey",
        "ru.mos.app",
        "ru.nalog.rmr.client",
        "com.gosuslugi2",
        "ru.gosuslugi.pos",
        "ru.gosuslugi.culture",

        // Major RU platforms
        "com.vkontakte.android",
        "ru.ok.android",
        "ru.mail.mailapp",
        "ru.mail.my",
        "com.yandex.browser",
        "ru.yandex.searchplugin",
        "ru.yandex.yandexmaps",
        "ru.yandex.yandexnavi",
        "ru.yandex.taxi",
        "ru.yandex.music",
        "ru.yandex.market",
        "ru.yandex.disk",
        "ru.yandex.mail",
        "ru.yandex.key",
        "ru.dzen.app",
        "ru.rutube.app",
        "ru.rutube.RutubeKids",
        "ru.more.play",
        "ru.ivi.client",
        "ru.kinopoisk",
        "ru.mts.mymts",
        "ru.megafon.mlk",
        "com.beeline.mobile",
        "ru.tele2.mytele2",
        "ru.oneme.app",

        // Marketplaces / local services often sensitive to geo
        "ru.ozon.app.android",
        "ru.wildberries.wildberries",
        "com.avito.android",
        "ru.auto.ara",
        "ru.drom.client.android",
    )

    fun shouldBypass(packageName: String): Boolean = packageName in DIRECT_PACKAGES
}
