package com.v2ray.ang.util

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class AppUpdateCheckerTest {
    @Test
    fun showsOnlyNewerVersions() {
        assertTrue(AppUpdateChecker.shouldUpdate(2, 3))
        assertFalse(AppUpdateChecker.shouldUpdate(2, 2))
        assertFalse(AppUpdateChecker.shouldUpdate(2, 1))
        assertFalse(AppUpdateChecker.shouldUpdate(2, 0))
        assertFalse(AppUpdateChecker.shouldUpdate(2, -1))
    }

    @Test
    fun parsesWorkerVersionResponse() {
        val info = AppUpdateChecker.parse(
            """{"version_name":"1.2.0","version_code":3,"apk_url":"https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/download/v1.2.0/app.apk","notes":"test"}""",
        )

        assertEquals("1.2.0", info?.versionName)
        assertEquals(3, info?.versionCode)
        assertEquals("test", info?.notes)
        assertNull(AppUpdateChecker.parse("not json"))
        assertNull(AppUpdateChecker.parse("""{"version_code":0,"apk_url":"https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/download/v1/a.apk"}"""))
        assertNull(
            AppUpdateChecker.parse(
                """{"version_code":9,"apk_url":"https://evil.example/a.apk"}""",
            ),
        )
    }

    @Test
    fun acceptsOnlyTrustedHttpsApkLinks() {
        assertTrue(
            AppUpdateChecker.isTrustedApkUrl(
                "https://github.com/murshahsinov-bit/tasko-vpn-releases/" +
                    "releases/download/v1.1.0/TaskoVPN_1.1.0_arm64-v8a.apk",
            ),
        )
        assertTrue(
            AppUpdateChecker.isTrustedApkUrl(
                "https://objects.githubusercontent.com/some/path",
            ).not() || AppUpdateChecker.isTrustedApkUrl("https://murshahsinov-bit.github.io/vpn-constructor/site/TaskoVPN.apk")
        )
        assertTrue(AppUpdateChecker.isTrustedApkUrl("https://taskovpn-edge.tabasaranbusinessman.workers.dev/app.apk"))
        assertFalse(AppUpdateChecker.isTrustedApkUrl("http://github.com/murshahsinov-bit/tasko-vpn-releases/releases/download/v1/a.apk"))
        assertFalse(AppUpdateChecker.isTrustedApkUrl("https://github.com/other/repo/releases/download/v1/a.apk"))
        assertFalse(AppUpdateChecker.isTrustedApkUrl("https://evil.example/a.apk"))
        assertFalse(AppUpdateChecker.isTrustedApkUrl(null))
        assertFalse(AppUpdateChecker.isTrustedApkUrl(""))
    }
}
