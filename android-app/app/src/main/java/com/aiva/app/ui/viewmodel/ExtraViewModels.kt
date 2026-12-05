package com.aiva.app.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiva.app.data.model.DeviceToolCatalogGroupDto
import com.aiva.app.data.model.DeviceToolSchemaDto
import com.aiva.app.data.model.ReminderDto
import com.aiva.app.data.remote.AivaApiService
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import javax.inject.Inject

@HiltViewModel
class AutomationViewModel @Inject constructor(
    private val api: AivaApiService
) : ViewModel() {

    private val _reminders = MutableStateFlow<List<ReminderDto>>(emptyList())
    val reminders: StateFlow<List<ReminderDto>> = _reminders.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            _loading.value = true
            runCatching { api.getReminders() }.getOrNull()?.body()?.let {
                _reminders.value = it.reminders
            }
            _loading.value = false
        }
    }

    fun createReminder(text: String, minutesFromNow: Int) {
        if (text.isBlank()) return
        viewModelScope.launch {
            val dueAt = (System.currentTimeMillis() / 1000.0) + (minutesFromNow.coerceAtLeast(1) * 60.0)
            runCatching {
                api.createReminder(mapOf("text" to text.trim(), "due_at" to dueAt, "channel" to "hud"))
            }
            refresh()
        }
    }

    fun deleteReminder(id: String) {
        viewModelScope.launch {
            runCatching { api.deleteReminder(id) }
            refresh()
        }
    }
}

@HiltViewModel
class ToolsViewModel @Inject constructor(
    private val api: AivaApiService
) : ViewModel() {

    private val _cloudTools = MutableStateFlow<List<DeviceToolSchemaDto>>(emptyList())
    val cloudTools: StateFlow<List<DeviceToolSchemaDto>> = _cloudTools.asStateFlow()

    private val _deviceTools = MutableStateFlow<List<DeviceToolCatalogGroupDto>>(emptyList())
    val deviceTools: StateFlow<List<DeviceToolCatalogGroupDto>> = _deviceTools.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            _loading.value = true
            runCatching { api.getLiveTools() }.getOrNull()?.body()?.let { body ->
                _cloudTools.value = body.cloudTools
                _deviceTools.value = body.deviceTools
            }
            _loading.value = false
        }
    }
}
