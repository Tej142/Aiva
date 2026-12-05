package com.aiva.app.core.tools

import com.aiva.app.data.model.ArtifactDto
import com.aiva.app.data.model.DeviceToolSchemaDto
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap
import javax.inject.Inject
import javax.inject.Singleton

data class ToolExecutionResult(
    val status: String, // "ok" | "error" | "denied"
    val result: Map<String, Any?> = emptyMap(),
    val errorCode: String? = null,
    val artifacts: List<ArtifactDto> = emptyList()
)

/**
 * Future-proofing contract so Android can later become a control target.
 * In v1, no phone-control tools are registered; registeredTools() returns emptyList()
 * and execute() returns TOOL_NOT_AVAILABLE cleanly.
 */
interface ToolExecutor {
    fun register(schema: DeviceToolSchemaDto, handler: suspend (JSONObject) -> ToolExecutionResult)
    fun registeredTools(): List<DeviceToolSchemaDto>
    suspend fun execute(toolName: String, params: JSONObject): ToolExecutionResult
}

@Singleton
class DefaultToolExecutor @Inject constructor() : ToolExecutor {
    private val tools = ConcurrentHashMap<String, Pair<DeviceToolSchemaDto, suspend (JSONObject) -> ToolExecutionResult>>()

    override fun register(
        schema: DeviceToolSchemaDto,
        handler: suspend (JSONObject) -> ToolExecutionResult
    ) {
        tools[schema.name.trim().lowercase()] = schema to handler
    }

    override fun registeredTools(): List<DeviceToolSchemaDto> =
        tools.values.map { it.first }

    override suspend fun execute(toolName: String, params: JSONObject): ToolExecutionResult {
        val key = toolName.trim().lowercase()
        val entry = tools[key]
            ?: return ToolExecutionResult(
                status = "error",
                result = mapOf("message" to "Tool '$toolName' is not available on this device."),
                errorCode = "TOOL_NOT_AVAILABLE"
            )
        return try {
            entry.second.invoke(params)
        } catch (ex: Exception) {
            ToolExecutionResult(
                status = "error",
                result = mapOf("message" to (ex.message ?: "Tool execution failed.")),
                errorCode = "EXECUTION_ERROR"
            )
        }
    }
}
