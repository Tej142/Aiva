package com.aiva.app

import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.core.tools.DefaultToolExecutor
import com.aiva.app.core.tools.ToolExecutionResult
import com.aiva.app.data.model.DeviceToolSchemaDto
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ToolExecutorAndSecurityTest {

    @Test
    fun defaultToolExecutor_advertisesEmptyInV1_andReturnsToolNotAvailable() = runTest {
        val executor = DefaultToolExecutor()
        assertTrue(executor.registeredTools().isEmpty())

        val res = executor.execute("lock_screen", JSONObject())
        assertEquals("error", res.status)
        assertEquals("TOOL_NOT_AVAILABLE", res.errorCode)
    }

    @Test
    fun defaultToolExecutor_supportsFutureToolRegistration() = runTest {
        val executor = DefaultToolExecutor()
        executor.register(
            DeviceToolSchemaDto(
                name = "ping_phone",
                description = "Test future phone tool",
                dangerLevel = "read"
            )
        ) { _ ->
            ToolExecutionResult(status = "ok", result = mapOf("pong" to true))
        }

        assertEquals(1, executor.registeredTools().size)
        val res = executor.execute("ping_phone", JSONObject())
        assertEquals("ok", res.status)
        assertEquals(true, res.result["pong"])
    }

    @Test
    fun webSocketUrlConversion_enforcesWssForHttps() {
        val wss = SecureTokenStore.toWebSocketUrl("https://aivaserve.duckdns.org/", "/ws/device?token=abc")
        assertEquals("wss://aivaserve.duckdns.org/ws/device?token=abc", wss)
    }
}
