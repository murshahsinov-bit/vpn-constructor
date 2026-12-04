package com.v2ray.ang.core

import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.EConfigType
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ShieldWarpObfuscationTest {

    @Test
    fun buildsFreedomNoiseOutboundForWarpProfile() {
        val profile = warpProfile()

        val noiseOut = CoreOutboundBuilder.buildWarpNoiseOutbound(profile)

        assertNotNull(noiseOut)
        noiseOut!!
        assertEquals("warp-noise-out", noiseOut.tag)
        assertEquals("freedom", noiseOut.protocol)
        assertEquals("AsIs", noiseOut.settings?.domainStrategy)

        val noises = noiseOut.settings?.noises
        assertNotNull(noises)
        assertEquals(9, noises!!.size)
        assertEquals("hex", noises[0].type)
        assertEquals("1-2", noises[0].delay)
        assertTrue(noises[0].packet!!.startsWith("c300000001"))
        assertTrue(noises[0].packet!!.length > 1000)

        for (i in 1 until noises.size) {
            assertEquals("rand", noises[i].type)
            assertEquals("23-911", noises[i].packet)
            assertEquals("1-3", noises[i].delay)
        }
    }

    @Test
    fun doesNotBuildNoiseOutboundForRegularWireguard() {
        val profile = ProfileItem(
            configType = EConfigType.WIREGUARD,
            server = "vpn.example.com",
            serverPort = "51820",
            publicKey = "regular-public-key",
            secretKey = "regular-secret-key",
            localAddress = "10.0.0.2/32",
            mtu = 1420,
        )

        assertNull(CoreOutboundBuilder.buildWarpNoiseOutbound(profile))
    }

    @Test
    fun appliesDialerProxyForWarpProfile() {
        val profile = warpProfile()
        val outbound = com.v2ray.ang.dto.V2rayConfig.OutboundBean(
            protocol = "wireguard",
            settings = com.v2ray.ang.dto.V2rayConfig.OutboundBean.OutSettingsBean(
                secretKey = profile.secretKey,
                address = listOf("172.16.0.2/32"),
                peers = listOf(com.v2ray.ang.dto.V2rayConfig.OutboundBean.OutSettingsBean.WireGuardBean(
                    publicKey = profile.publicKey.orEmpty(),
                    endpoint = "${profile.server}:${profile.serverPort}"
                )),
                reserved = listOf(1, 2, 3),
                mtu = profile.mtu
            )
        )

        CoreOutboundBuilder.applyWarpObfuscation(profile, outbound)

        assertEquals("wireguard", outbound.protocol)
        assertEquals("warp-noise-out", outbound.streamSettings?.sockopt?.dialerProxy)
        assertEquals(listOf(1, 2, 3), outbound.settings?.reserved)
    }

    @Test
    fun detectsWarpByCloudflareEndpoint() {
        val profile = warpProfile().copy(publicKey = "other-key")
        assertTrue(CoreOutboundBuilder.isWarpProfile(profile))
        assertNotNull(CoreOutboundBuilder.buildWarpNoiseOutbound(profile))
    }

    private fun warpProfile(): ProfileItem {
        return ProfileItem(
            configType = EConfigType.WIREGUARD,
            server = "162.159.192.1",
            serverPort = "2408",
            publicKey = "bmXOC+F1FxEMF9dyiK2H5/1SUtzH0JuVo51h2wPfgyo=",
            secretKey = "test-secret-key",
            localAddress = "172.16.0.2/32,2606:4700:110:8a36:df92:102a:9602:fa18/128",
            mtu = 1280,
            reserved = "1,2,3",
        )
    }
}
