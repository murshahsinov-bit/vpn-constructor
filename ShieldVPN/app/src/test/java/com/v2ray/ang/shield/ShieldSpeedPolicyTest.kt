package com.v2ray.ang.shield

import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.EConfigType
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldSpeedPolicyTest {

    @Test
    fun appliesMeasuredAverageToEveryProfile() {
        val item = ProfileItem(
            configType = EConfigType.VLESS,
            bandwidthDown = "100Mbps",
            bandwidthUp = null,
        )

        assertTrue(ShieldSpeedPolicy.apply(item))
        assertEquals(ShieldSpeedPolicy.DOWNLOAD_BANDWIDTH, item.bandwidthDown)
        assertEquals(ShieldSpeedPolicy.UPLOAD_BANDWIDTH, item.bandwidthUp)

        assertFalse(ShieldSpeedPolicy.apply(item))
    }

    @Test
    fun constantsMatchWorkerPolicy() {
        assertEquals(52, ShieldSpeedPolicy.MEASURED_SERVERS)
        assertEquals("20.397227Mbps", ShieldSpeedPolicy.DOWNLOAD_BANDWIDTH)
        assertEquals("20.674745Mbps", ShieldSpeedPolicy.UPLOAD_BANDWIDTH)
        assertTrue(ShieldSpeedPolicy.DOWNLOAD_MBPS > 0.5)
        assertTrue(ShieldSpeedPolicy.UPLOAD_MBPS > 0.5)
    }
}
