package com.aiva.app.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiva.app.data.model.DiscoveryItemDto
import com.aiva.app.data.model.DiscoveryStatusDto
import com.aiva.app.data.model.DiscoveryTopicDto
import com.aiva.app.data.remote.AivaApiService
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import javax.inject.Inject

@HiltViewModel
class DiscoveryViewModel @Inject constructor(
    private val api: AivaApiService
) : ViewModel() {

    private val _status = MutableStateFlow(DiscoveryStatusDto())
    val status: StateFlow<DiscoveryStatusDto> = _status.asStateFlow()

    private val _items = MutableStateFlow<List<DiscoveryItemDto>>(emptyList())
    val items: StateFlow<List<DiscoveryItemDto>> = _items.asStateFlow()

    private val _topics = MutableStateFlow<List<DiscoveryTopicDto>>(emptyList())
    val topics: StateFlow<List<DiscoveryTopicDto>> = _topics.asStateFlow()

    private val _selectedTab = MutableStateFlow("pending")
    val selectedTab: StateFlow<String> = _selectedTab.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    private val _banner = MutableStateFlow("")
    val banner: StateFlow<String> = _banner.asStateFlow()

    init {
        refresh()
    }

    fun selectTab(tab: String) {
        _selectedTab.value = tab
        refreshItemsOnly()
    }

    fun refresh() {
        viewModelScope.launch {
            _loading.value = true
            runCatching { api.getDiscoveryStatus() }.getOrNull()?.body()?.let { _status.value = it }
            refreshItemsSync()
            runCatching { api.getDiscoveryTopics() }.getOrNull()?.body()?.let { _topics.value = it.topics }
            _loading.value = false
        }
    }

    private fun refreshItemsOnly() {
        viewModelScope.launch { refreshItemsSync() }
    }

    private suspend fun refreshItemsSync() {
        val tab = _selectedTab.value
        val filter = if (tab == "topics") null else tab
        runCatching { api.getDiscoveryItems(status = filter) }.getOrNull()?.body()?.let {
            _items.value = it.items
        }
    }

    fun toggleEnabled(enabled: Boolean) {
        viewModelScope.launch {
            val resp = runCatching { api.toggleDiscovery(mapOf("enabled" to enabled)) }.getOrNull()
            resp?.body()?.let { _status.value = it }
            _banner.value = if (enabled) "Discovery Mode enabled." else "Discovery Mode paused."
        }
    }

    fun runNow(topic: String? = null) {
        viewModelScope.launch {
            _banner.value = "Running Discovery pass..."
            val resp = runCatching { api.runDiscoveryNow(mapOf("topic" to topic?.ifBlank { null })) }.getOrNull()
            _banner.value = resp?.body()?.message ?: "Discovery run triggered."
            refresh()
        }
    }

    fun itemAction(itemId: String, action: String) {
        viewModelScope.launch {
            runCatching { api.patchDiscoveryItem(itemId, mapOf("action" to action)) }
            refresh()
        }
    }

    fun addTopic(topic: String) {
        val clean = topic.trim()
        if (clean.isBlank()) return
        viewModelScope.launch {
            runCatching { api.addDiscoveryTopic(mapOf("topic" to clean, "priority" to 70)) }
            refresh()
        }
    }

    fun deleteTopic(topicId: String) {
        viewModelScope.launch {
            runCatching { api.deleteDiscoveryTopic(topicId) }
            refresh()
        }
    }
}
