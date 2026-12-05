package com.aiva.app.ui.navigation

import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.ChatBubble
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Explore
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aiva.app.data.repository.AppAuthState
import com.aiva.app.ui.screens.AuthScreen
import com.aiva.app.ui.screens.AutomationScreen
import com.aiva.app.ui.screens.ChatScreen
import com.aiva.app.ui.screens.DevicesScreen
import com.aiva.app.ui.screens.DiscoveryScreen
import com.aiva.app.ui.screens.HomeScreen
import com.aiva.app.ui.screens.ProjectsScreen
import com.aiva.app.ui.screens.SettingsScreen
import com.aiva.app.ui.screens.SplashScreen
import com.aiva.app.ui.screens.ToolsScreen
import com.aiva.app.ui.theme.LocalAivaColors
import com.aiva.app.ui.viewmodel.AutomationViewModel
import com.aiva.app.ui.viewmodel.ChatViewModel
import com.aiva.app.ui.viewmodel.DevicesViewModel
import com.aiva.app.ui.viewmodel.DiscoveryViewModel
import com.aiva.app.ui.viewmodel.MainViewModel
import com.aiva.app.ui.viewmodel.ToolsViewModel

enum class AivaTab(val label: String, val icon: ImageVector) {
    HOME("Home", Icons.Default.Home),
    CHAT("Chat", Icons.Default.ChatBubble),
    DEVICES("Devices", Icons.Default.Computer),
    DISCOVERY("Discovery", Icons.Default.Explore),
    AUTOMATION("Automation", Icons.Default.Schedule),
    TOOLS("Tools", Icons.Default.Build),
    PROJECTS("Projects", Icons.Default.FolderOpen),
    SETTINGS("Settings", Icons.Default.Settings)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AivaAppRoot(
    mainVm: MainViewModel,
    onRequestPermissions: () -> Unit
) {
    val authUi by mainVm.authState.collectAsStateWithLifecycle()
    val wsState by mainVm.wsState.collectAsStateWithLifecycle()
    val otpSent by mainVm.otpSent.collectAsStateWithLifecycle()
    val otpBusy by mainVm.otpBusy.collectAsStateWithLifecycle()
    val authBanner by mainVm.authBanner.collectAsStateWithLifecycle()
    val isDark by mainVm.isDarkTheme.collectAsStateWithLifecycle()
    val colors = LocalAivaColors.current

    when (authUi.authState) {
        AppAuthState.LOADING -> SplashScreen()
        AppAuthState.SIGNED_OUT,
        AppAuthState.VERIFICATION_PENDING,
        AppAuthState.DEVICE_APPROVAL_PENDING -> {
            AuthScreen(
                authState = authUi.authState,
                gateState = authUi.gateState,
                pendingDeviceId = authUi.pendingDeviceId,
                otpSent = otpSent,
                otpBusy = otpBusy,
                banner = authBanner,
                initialServerUrl = mainVm.getServerUrl(),
                onServerUrlSave = mainVm::updateServerUrl,
                onRequestOtp = mainVm::requestOtp,
                onVerifyOtp = mainVm::verifyOtp,
                onResetOtp = mainVm::resetOtpStep,
                onRefreshStatus = mainVm::refreshSessionStatus,
                onRequestDeviceApprovalOtp = mainVm::requestDeviceApprovalOtp,
                onApproveDeviceOtp = mainVm::approvePendingDeviceWithOtp,
                onLogout = mainVm::logout
            )
        }
        AppAuthState.ACTIVE -> {
            val chatVm: ChatViewModel = hiltViewModel()
            val devicesVm: DevicesViewModel = hiltViewModel()
            val discoveryVm: DiscoveryViewModel = hiltViewModel()
            val automationVm: AutomationViewModel = hiltViewModel()
            val toolsVm: ToolsViewModel = hiltViewModel()

            var activeTab by remember { mutableStateOf(AivaTab.HOME) }
            var overflowExpanded by remember { mutableStateOf(false) }

            val primaryTabs = listOf(AivaTab.HOME, AivaTab.CHAT, AivaTab.DEVICES, AivaTab.DISCOVERY)
            val secondaryTabs = listOf(AivaTab.AUTOMATION, AivaTab.TOOLS, AivaTab.PROJECTS, AivaTab.SETTINGS)

            BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
                val useRail = maxWidth >= 600.dp

                Scaffold(
                    containerColor = colors.bgPage,
                    topBar = {
                        if (!useRail) {
                            TopAppBar(
                                title = { Text("AIVA") },
                                colors = TopAppBarDefaults.topAppBarColors(
                                    containerColor = colors.bgPage,
                                    titleContentColor = colors.textPrimary
                                ),
                                actions = {
                                    secondaryTabs.forEach { tab ->
                                        if (tab == AivaTab.SETTINGS) {
                                            IconButton(onClick = { activeTab = tab }) {
                                                Icon(tab.icon, contentDescription = tab.label, tint = colors.textPrimary)
                                            }
                                        }
                                    }
                                    IconButton(onClick = { overflowExpanded = true }) {
                                        Icon(Icons.Default.Build, contentDescription = "More sections", tint = colors.textPrimary)
                                    }
                                    DropdownMenu(expanded = overflowExpanded, onDismissRequest = { overflowExpanded = false }) {
                                        secondaryTabs.forEach { tab ->
                                            DropdownMenuItem(
                                                text = { Text(tab.label) },
                                                leadingIcon = { Icon(tab.icon, null) },
                                                onClick = {
                                                    activeTab = tab
                                                    overflowExpanded = false
                                                }
                                            )
                                        }
                                    }
                                }
                            )
                        }
                    },
                    bottomBar = {
                        if (!useRail) {
                            NavigationBar(containerColor = colors.bgCard) {
                                primaryTabs.forEach { tab ->
                                    NavigationBarItem(
                                        selected = activeTab == tab,
                                        onClick = { activeTab = tab },
                                        icon = { Icon(tab.icon, contentDescription = tab.label) },
                                        label = { Text(tab.label) }
                                    )
                                }
                            }
                        }
                    }
                ) { innerPadding ->
                    Row(modifier = Modifier.fillMaxSize().padding(innerPadding)) {
                        if (useRail) {
                            NavigationRail(containerColor = colors.bgCard) {
                                AivaTab.entries.forEach { tab ->
                                    NavigationRailItem(
                                        selected = activeTab == tab,
                                        onClick = { activeTab = tab },
                                        icon = { Icon(tab.icon, contentDescription = tab.label) },
                                        label = { Text(tab.label) }
                                    )
                                }
                            }
                        }

                        val devices by devicesVm.devices.collectAsStateWithLifecycle()
                        val approvals by devicesVm.approvals.collectAsStateWithLifecycle()
                        val auditLogs by devicesVm.auditLogs.collectAsStateWithLifecycle()
                        val devLoading by devicesVm.isLoading.collectAsStateWithLifecycle()
                        val devBanner by devicesVm.statusBanner.collectAsStateWithLifecycle()
                        val confirmDlg by devicesVm.confirmDialog.collectAsStateWithLifecycle()
                        val previewUrl by devicesVm.previewArtifactUrl.collectAsStateWithLifecycle()

                        val messages by chatVm.messages.collectAsStateWithLifecycle()
                        val streaming by chatVm.streamingContent.collectAsStateWithLifecycle()
                        val toolChip by chatVm.activeToolChip.collectAsStateWithLifecycle()
                        val sending by chatVm.isSending.collectAsStateWithLifecycle()
                        val voiceState by chatVm.voiceState.collectAsStateWithLifecycle()
                        val liveTranscript by chatVm.liveTranscript.collectAsStateWithLifecycle()
                        val handsFree by chatVm.handsFreeEnabled.collectAsStateWithLifecycle()
                        val speakReplies by chatVm.speakReplies.collectAsStateWithLifecycle()
                        val saveFeedback by chatVm.saveFeedback.collectAsStateWithLifecycle()

                        when (activeTab) {
                            AivaTab.HOME -> HomeScreen(
                                userName = authUi.user?.name.orEmpty(),
                                wsState = wsState,
                                voiceState = voiceState,
                                devices = devices,
                                quickBanner = devBanner,
                                onQuickAction = { d, t -> devicesVm.runQuickAction(d, t) },
                                onOpenChatWithPrompt = { prompt ->
                                    activeTab = AivaTab.CHAT
                                    chatVm.sendMessage(prompt)
                                },
                                onMicClick = {
                                    onRequestPermissions()
                                    activeTab = AivaTab.CHAT
                                    chatVm.onMicTapped()
                                },
                                onGoDevices = { activeTab = AivaTab.DEVICES }
                            )
                            AivaTab.CHAT -> ChatScreen(
                                messages = messages,
                                streamingContent = streaming,
                                activeToolChip = toolChip,
                                isSending = sending,
                                voiceState = voiceState,
                                liveTranscript = liveTranscript,
                                handsFree = handsFree,
                                speakReplies = speakReplies,
                                saveFeedback = saveFeedback,
                                resolveUrl = chatVm::resolveArtifactFullUrl,
                                onSendText = chatVm::sendMessage,
                                onMicClick = {
                                    onRequestPermissions()
                                    chatVm.onMicTapped()
                                },
                                onToggleHandsFree = {
                                    onRequestPermissions()
                                    chatVm.toggleHandsFree()
                                },
                                onToggleSpeakReplies = chatVm::toggleSpeakReplies,
                                onBargeInStop = chatVm::bargeIn,
                                onClearHistory = chatVm::clearHistory,
                                onSaveImage = chatVm::saveImage,
                                onDismissFeedback = chatVm::clearSaveFeedback
                            )
                            AivaTab.DEVICES -> DevicesScreen(
                                devices = devices,
                                approvals = approvals,
                                auditLogs = auditLogs,
                                currentDeviceId = devicesVm.currentDeviceId(),
                                isLoading = devLoading,
                                statusBanner = devBanner,
                                confirmDialog = confirmDlg,
                                previewUrl = previewUrl,
                                onRefresh = devicesVm::refresh,
                                onQuickAction = { d, t, p -> devicesVm.runQuickAction(d, t, p) },
                                onConfirmDangerous = devicesVm::confirmPendingDangerousAction,
                                onDismissConfirm = devicesVm::dismissConfirmDialog,
                                onRename = devicesVm::renameDevice,
                                onRevoke = devicesVm::revokeDevice,
                                onApproveNew = devicesVm::approveNewDevice,
                                onDenyNew = devicesVm::denyNewDevice,
                                onDismissPreview = devicesVm::dismissPreview,
                                onSavePreview = devicesVm::savePreviewImage,
                                onClearBanner = devicesVm::clearBanner
                            )
                            AivaTab.DISCOVERY -> {
                                val discStatus by discoveryVm.status.collectAsStateWithLifecycle()
                                val discItems by discoveryVm.items.collectAsStateWithLifecycle()
                                val discTopics by discoveryVm.topics.collectAsStateWithLifecycle()
                                val discTab by discoveryVm.selectedTab.collectAsStateWithLifecycle()
                                val discBanner by discoveryVm.banner.collectAsStateWithLifecycle()
                                DiscoveryScreen(
                                    status = discStatus,
                                    items = discItems,
                                    topics = discTopics,
                                    selectedTab = discTab,
                                    banner = discBanner,
                                    onToggle = discoveryVm::toggleEnabled,
                                    onRunNow = { discoveryVm.runNow() },
                                    onSelectTab = discoveryVm::selectTab,
                                    onItemAction = discoveryVm::itemAction,
                                    onAddTopic = discoveryVm::addTopic,
                                    onDeleteTopic = discoveryVm::deleteTopic
                                )
                            }
                            AivaTab.AUTOMATION -> {
                                val reminders by automationVm.reminders.collectAsStateWithLifecycle()
                                AutomationScreen(
                                    reminders = reminders,
                                    onCreateReminder = automationVm::createReminder,
                                    onDeleteReminder = automationVm::deleteReminder,
                                    onRefresh = automationVm::refresh
                                )
                            }
                            AivaTab.TOOLS -> {
                                val cloudTools by toolsVm.cloudTools.collectAsStateWithLifecycle()
                                val deviceTools by toolsVm.deviceTools.collectAsStateWithLifecycle()
                                ToolsScreen(
                                    cloudTools = cloudTools,
                                    deviceTools = deviceTools,
                                    onRefresh = toolsVm::refresh,
                                    onTryInChat = { prompt ->
                                        activeTab = AivaTab.CHAT
                                        chatVm.sendMessage(prompt)
                                    }
                                )
                            }
                            AivaTab.PROJECTS -> ProjectsScreen(
                                onOpenChat = { activeTab = AivaTab.CHAT },
                                onOpenDiscovery = { activeTab = AivaTab.DISCOVERY }
                            )
                            AivaTab.SETTINGS -> SettingsScreen(
                                user = authUi.user,
                                isDarkTheme = isDark,
                                speakReplies = speakReplies,
                                serverUrl = mainVm.getServerUrl(),
                                onToggleTheme = mainVm::toggleTheme,
                                onToggleSpeakReplies = chatVm::toggleSpeakReplies,
                                onSaveServerUrl = mainVm::updateServerUrl,
                                onRequestMicAndNotifications = onRequestPermissions,
                                onLogout = mainVm::logout
                            )
                        }
                    }
                }
            }
        }
    }
}
