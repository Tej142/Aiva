using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Aiva.Desktop.Services;
using Aiva.Desktop.ViewModels;
using Microsoft.UI;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Graphics;
using WinRT.Interop;

namespace Aiva.Desktop.Views;

public sealed partial class MainWindow : Window
{
    private readonly MainShellViewModel _vm;
    private readonly LoginViewModel _loginVm;
    private readonly AuthSessionService _authSession;
    private readonly IConfigStore _configStore;
    private readonly ISecureTokenStore _tokenStore;
    private readonly PermissionsStore _permissionsStore;
    private readonly NativeTrayService _tray;
    private readonly HudPushClient _hudPush;
    private readonly VoiceAudioService _voiceAudio;
    private readonly WakeWordService _wakeWord;
    private readonly ChatViewModel _chatVm;
    private readonly WindowsLockStateMonitor _lockMonitor;
    private readonly WindowsCommandExecutor _executor;
    private readonly DeviceWebSocketAgent _deviceAgent;
    private readonly IAivaApiClient _apiClient;

    private AppWindow? _appWindow;
    private IntPtr _hwnd;
    private readonly Dictionary<AppSection, Button> _navButtons;
    private readonly List<TextBlock> _navLabels;
    private bool _showingLogin;
    private bool _isExiting;

    public MainWindow(
        MainShellViewModel vm,
        LoginViewModel loginVm,
        AuthSessionService authSession,
        IConfigStore configStore,
        ISecureTokenStore tokenStore,
        PermissionsStore permissionsStore,
        NativeTrayService tray,
        HudPushClient hudPush,
        VoiceAudioService voiceAudio,
        WakeWordService wakeWord,
        IAivaApiClient apiClient,
        UpdateService updater)
    {
        _vm = vm;
        _loginVm = loginVm;
        _authSession = authSession;
        _configStore = configStore;
        _tokenStore = tokenStore;
        _permissionsStore = permissionsStore;
        _tray = tray;
        _hudPush = hudPush;
        _voiceAudio = voiceAudio;
        _wakeWord = wakeWord;
        _chatVm = new ChatViewModel(apiClient, _voiceAudio, act => DispatcherQueue.TryEnqueue(() => act()))
        {
            SpeakReplies = _configStore.Load().VoiceRepliesEnabled
        };

        InitializeComponent();

        _navButtons = new()
        {
            [AppSection.Home] = NavHome,
            [AppSection.Chat] = NavChat,
            [AppSection.Projects] = NavProjects,
            [AppSection.Automation] = NavAutomation,
            [AppSection.Devices] = NavDevices,
            [AppSection.Tools] = NavTools,
            [AppSection.Discovery] = NavDiscovery,
            [AppSection.Settings] = NavSettings,
            [AppSection.Help] = NavHelp,
        };
        _navLabels =
        [
            NavTextHome, NavTextChat, NavTextProjects, NavTextAutomation,
            NavTextDevices, NavTextTools, NavTextDiscovery, NavTextSettings, NavTextHelp
        ];

        _apiClient = apiClient;
        _lockMonitor = new WindowsLockStateMonitor(subscribeSystemEvents: true);
        _executor = new WindowsCommandExecutor(
            _permissionsStore,
            ConfirmActionAsync,
            action => DispatcherQueue.TryEnqueue(() => action()),
            (t, m) => _tray.ShowBalloon(t, m),
            _lockMonitor,
            apiClient);

        _deviceAgent = new DeviceWebSocketAgent(
            _configStore,
            _tokenStore,
            _executor,
            stateProvider: () => _executor.GetHeartbeatState(),
            toolsProvider: WindowsToolCatalog.GetAllTools);

        ConfigureWindowAndTitleBar();
        BrandTitleText.Text = AppVersionInfo.AppDisplayName;
        InitializeTrayAndHotkeys();
        ApplyThemePreference(_vm.ThemePreference);
        WireShellEvents();
        LoginPageView.Bind(_loginVm);
        ChatPageView.Bind(_chatVm);
        ProjectsPageView.Initialize(apiClient);
        AutomationPageView.Initialize(apiClient);
        DevicesPageView.Initialize(apiClient, _configStore, _deviceAgent, ExecuteLocalQuickActionAsync);
        DiscoveryPageView.Initialize(apiClient);
        SettingsPageView.Initialize(apiClient, _authSession, _configStore, _permissionsStore);
        HelpPageView.Initialize(updater);
        HelpPageView.RestartForUpdateRequested += (_, _) => DispatcherQueue.TryEnqueue(ShutdownApplication);
        SyncUserCard();
        SwitchToSection(AppSection.Home);
        _ = InitializeSessionAsync();
        _ = CheckLaunchUpdatesAsync(updater);
    }

    private async Task CheckLaunchUpdatesAsync(UpdateService updater)
    {
        try
        {
            var res = await updater.CheckForUpdateAsync(AppVersionInfo.VersionObject);
            if (res.UpdateAvailable && res.RemoteInfo != null)
            {
                DispatcherQueue.TryEnqueue(() =>
                    _vm.AddNotification("Update Available", $"AIVA v{res.RemoteInfo.Version} is available. Open Help to install."));
            }
        }
        catch
        {
            // Silent when offline on startup
        }
    }

    public void RestoreFromTray()
    {
        if (_appWindow != null)
        {
            _appWindow.Show();
            if (_appWindow.Presenter is OverlappedPresenter p && p.State == OverlappedPresenterState.Minimized)
            {
                p.Restore();
            }
        }
        Activate();
    }

    private void ConfigureWindowAndTitleBar()
    {
        _hwnd = WindowNative.GetWindowHandle(this);
        var windowId = Win32Interop.GetWindowIdFromWindow(_hwnd);
        _appWindow = AppWindow.GetFromWindowId(windowId);

        if (_appWindow != null)
        {
            _appWindow.Title = AppVersionInfo.AppDisplayName;
            _appWindow.Resize(new SizeInt32(1240, 780));
            _appWindow.Closing += AppWindow_Closing;
            try
            {
                _appWindow.SetIcon("Assets\\aiva.ico");
            }
            catch
            {
                // Ignore if running outside packaged assets
            }
        }

        ExtendsContentIntoTitleBar = true;
        SetTitleBar(TitleBarDragRegion);
        TryConfigureMicaBackdrop();
        UpdateTitleBarCaptionColors();
    }

    private void InitializeTrayAndHotkeys()
    {
        var iconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "aiva.ico");
        _tray.Initialize(_hwnd, iconPath);
        _tray.OpenRequested += (_, _) => DispatcherQueue.TryEnqueue(RestoreFromTray);
        _tray.VoicePttRequested += (_, _) => DispatcherQueue.TryEnqueue(async () =>
        {
            RestoreFromTray();
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Chat);
            SwitchToSection(AppSection.Chat);
            await _chatVm.ToggleVoiceListeningAsync();
        });
        _wakeWord.WakeWordDetected += (_, word) => DispatcherQueue.TryEnqueue(async () =>
        {
            if (!_authSession.State.Equals(AuthSessionState.Active)) return;
            RestoreFromTray();
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Chat);
            SwitchToSection(AppSection.Chat);
            await _chatVm.ToggleVoiceListeningAsync();
        });
        _tray.SettingsRequested += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            RestoreFromTray();
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Settings);
            SwitchToSection(AppSection.Settings);
        });
        _tray.PauseToggled += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            _executor.IsPaused = !_executor.IsPaused;
            ControlPausedBanner.Visibility = _executor.IsPaused ? Visibility.Visible : Visibility.Collapsed;
            _tray.UpdateStatus(_vm.DeviceConnectionLabel, _executor.IsPaused);
            _vm.AddNotification("Device Control", _executor.IsPaused ? "Paused remote device control." : "Resumed remote device control.");
        });
        _tray.ReconnectRequested += (_, _) => DispatcherQueue.TryEnqueue(() => _deviceAgent.Start());
        _tray.QuitRequested += (_, _) => DispatcherQueue.TryEnqueue(ShutdownApplication);
    }

    private void AppWindow_Closing(AppWindow sender, AppWindowClosingEventArgs args)
    {
        if (!_isExiting && _configStore.Load().RunInBackground)
        {
            args.Cancel = true;
            sender.Hide();
            _tray.ShowBalloon("AIVA", "AIVA keeps running in your system tray to handle voice and device commands.");
        }
        else
        {
            CleanupBackgroundServices();
        }
    }

    private void ShutdownApplication()
    {
        _isExiting = true;
        CleanupBackgroundServices();
        Close();
        Application.Current.Exit();
    }

    private void CleanupBackgroundServices()
    {
        _wakeWord.Dispose();
        _voiceAudio.Dispose();
        _deviceAgent.Dispose();
        _lockMonitor.Dispose();
        _hudPush.Dispose();
        _tray.Dispose();
    }

    private Task<bool> ConfirmActionAsync(string title, string message)
    {
        var tcs = new TaskCompletionSource<bool>();
        DispatcherQueue.TryEnqueue(async () =>
        {
            try
            {
                RestoreFromTray();
                var dlg = new ContentDialog
                {
                    Title = title,
                    Content = message,
                    PrimaryButtonText = "Allow",
                    CloseButtonText = "Block",
                    DefaultButton = ContentDialogButton.Close,
                    XamlRoot = ShellRoot.XamlRoot
                };
                var res = await dlg.ShowAsync();
                tcs.SetResult(res == ContentDialogResult.Primary);
            }
            catch
            {
                tcs.SetResult(false);
            }
        });
        return tcs.Task;
    }

    private void TryConfigureMicaBackdrop()
    {
        try
        {
            if (Microsoft.UI.Composition.SystemBackdrops.MicaController.IsSupported())
            {
                SystemBackdrop = new MicaBackdrop();
            }
        }
        catch
        {
            // Flat cream/dark theme backdrop stays cleanly active on Windows 10 1809+
        }
    }

    private async Task InitializeSessionAsync()
    {
        var state = await _authSession.RestoreSessionAsync();
        DispatcherQueue.TryEnqueue(() =>
        {
            if (state == AuthSessionState.SignedOut || state == AuthSessionState.VerificationPending)
            {
                _showingLogin = true;
                _loginVm.SyncFromSession();
                SwitchToSection(_vm.CurrentSection);
            }
            else
            {
                _showingLogin = false;
                _vm.ApplyUserIdentity(_authSession.CurrentUser?.Name, _authSession.CurrentUser?.Email);
                SwitchToSection(_vm.CurrentSection);
                _deviceAgent.Start();
                _hudPush.Start();
                if (_configStore.Load().WakeWordEnabled) _wakeWord.Start();
                _ = _chatVm.LoadHistoryAsync();
                _ = ProjectsPageView.RefreshAsync();
                _ = AutomationPageView.RefreshAsync();
                _ = DevicesPageView.RefreshAsync();
                _ = DiscoveryPageView.RefreshAsync();
                _ = SettingsPageView.RefreshCloudAsync();
            }
        });
    }

    private void WireShellEvents()
    {
        _authSession.SessionChanged += (_, args) => DispatcherQueue.TryEnqueue(() =>
        {
            _vm.IsAuthenticated = args.State is AuthSessionState.Active or AuthSessionState.VerificationPending;
            _vm.ApplyUserIdentity(args.User?.Name, args.User?.Email);
            _loginVm.SyncFromSession();

            if (args.State == AuthSessionState.Active)
            {
                _deviceAgent.Start();
                _hudPush.Start();
                if (_configStore.Load().WakeWordEnabled) _wakeWord.Start();
                _ = _chatVm.LoadHistoryAsync();
                _ = ProjectsPageView.RefreshAsync();
                _ = AutomationPageView.RefreshAsync();
                _ = DevicesPageView.RefreshAsync();
                _ = DiscoveryPageView.RefreshAsync();
                _ = SettingsPageView.RefreshCloudAsync();
            }
            else if (args.State is AuthSessionState.SignedOut or AuthSessionState.Revoked)
            {
                _wakeWord.Stop();
                _deviceAgent.Stop();
                _hudPush.Stop();
                _showingLogin = true;
                SwitchToSection(_vm.CurrentSection);
            }
            else if (args.State == AuthSessionState.VerificationPending)
            {
                _hudPush.Start();
            }
        });

        _deviceAgent.StatusChanged += (_, args) => DispatcherQueue.TryEnqueue(() =>
        {
            _vm.UpdateDeviceStatus(args.State);
            _tray.UpdateStatus(_vm.DeviceConnectionLabel, _executor.IsPaused);
            if (args.State == DeviceConnectionState.Revoked)
            {
                _vm.AddNotification("Session Revoked", args.Message);
            }
        });

        _deviceAgent.ControllingStateChanged += (_, activeTool) => DispatcherQueue.TryEnqueue(() =>
        {
            if (string.IsNullOrWhiteSpace(activeTool))
            {
                RemoteControlBanner.Visibility = Visibility.Collapsed;
            }
            else
            {
                RemoteControlBannerText.Text = $"AIVA is controlling this PC — {activeTool}";
                RemoteControlBanner.Visibility = Visibility.Visible;
            }
        });

        _deviceAgent.ActivityRecorded += (_, entry) => DispatcherQueue.TryEnqueue(() =>
        {
            _deviceAgent.RecentActivity.Insert(0, entry);
            while (_deviceAgent.RecentActivity.Count > 100)
            {
                _deviceAgent.RecentActivity.RemoveAt(_deviceAgent.RecentActivity.Count - 1);
            }
        });

        _hudPush.MessageReceived += (_, push) => DispatcherQueue.TryEnqueue(async () =>
        {
            if (push.Type == "verification_unlocked")
            {
                _ = _authSession.RestoreSessionAsync();
                _vm.AddNotification("WhatsApp Verified", "Device control is now unlocked.");
            }
            else if (push.Type == "device_approval_requested")
            {
                if (push.Payload.TryGetProperty("device", out var devEl))
                {
                    var devId = devEl.TryGetProperty("id", out var idP) ? (idP.GetString() ?? "") : "";
                    var devName = devEl.TryGetProperty("name", out var nP) ? (nP.GetString() ?? "New Device") : "New Device";
                    var plat = devEl.TryGetProperty("platform", out var pP) ? (pP.GetString() ?? "") : "";
                    if (!string.IsNullOrEmpty(devId))
                    {
                        bool allow = await ConfirmActionAsync(
                            "Approve New Device",
                            $"'{devName}' ({plat}) wants to connect to your AIVA account. Approve this device?");
                        if (allow)
                        {
                            await _apiClient.ApproveDeviceAsync(devId);
                            _vm.AddNotification("Device Approved", $"Approved '{devName}'.");
                        }
                        else
                        {
                            await _apiClient.DenyDeviceAsync(devId);
                            _vm.AddNotification("Device Denied", $"Denied '{devName}'.");
                        }
                        _ = DevicesPageView.RefreshAsync();
                    }
                }
            }
            else if (push.Type is "reminder" or "workflow_result" or "memory_notification")
            {
                var text = push.Payload.TryGetProperty("text", out var t) ? (t.GetString() ?? push.Type) : push.Type;
                _vm.AddNotification(push.Type == "reminder" ? "Reminder" : "AIVA Notification", text);
                _tray.ShowBalloon("AIVA", text);
            }
        });

        _hudPush.SessionRevoked += (_, _) => DispatcherQueue.TryEnqueue(async () =>
        {
            await _authSession.LogoutAsync();
            _vm.AddNotification("Session Revoked", "Your session was revoked remotely.");
        });

        _loginVm.SignedInSucceeded += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Home);
            SwitchToSection(AppSection.Home);
        });

        _loginVm.OpenWhatsAppSetupRequested += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Settings);
            SwitchToSection(AppSection.Settings);
        });

        _vm.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(MainShellViewModel.CurrentSection))
            {
                _showingLogin = false;
                SwitchToSection(_vm.CurrentSection);
            }
            else if (args.PropertyName is nameof(MainShellViewModel.UserDisplayName) or nameof(MainShellViewModel.UserInitials)
                     or nameof(MainShellViewModel.DeviceConnectionLabel) or nameof(MainShellViewModel.IsDeviceOnline))
            {
                SyncUserCard();
            }
            else if (args.PropertyName == nameof(MainShellViewModel.HasUnreadNotifications))
            {
                UnreadNotificationDot.Visibility = _vm.HasUnreadNotifications ? Visibility.Visible : Visibility.Collapsed;
            }
        };

        HomePageView.CommandSubmitted += (_, prompt) =>
        {
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Chat);
            SwitchToSection(AppSection.Chat);
            _ = _chatVm.SendTextAsync(prompt);
        };
        HomePageView.VoiceRequested += (_, _) =>
        {
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Chat);
            SwitchToSection(AppSection.Chat);
            _ = _chatVm.ToggleVoiceListeningAsync();
        };
        HomePageView.DevicesRequested += (_, _) => _vm.NavigateTo(AppSection.Devices);
        HomePageView.HistoryRequested += (_, _) => _vm.NavigateTo(AppSection.Chat);
        ProjectsPageView.OpenProjectInChatRequested += (_, prompt) => SendPromptInChat(prompt);
        ProjectsPageView.OpenChatRequested += (_, _) =>
        {
            _showingLogin = false;
            _vm.NavigateTo(AppSection.Chat);
            SwitchToSection(AppSection.Chat);
        };
        ToolsPageView.ActionPromptSubmitted += (_, prompt) => SendPromptInChat(prompt);
        DevicesPageView.RemoteActionPromptSubmitted += (_, prompt) => SendPromptInChat(prompt);
        _chatVm.HistorySummaryUpdated += (_, summary) => DispatcherQueue.TryEnqueue(() =>
            HomePageView.SetRecentSessionsSummary(summary));
        DevicesPageView.SummaryUpdated += (_, summary) => DispatcherQueue.TryEnqueue(() =>
            HomePageView.SetDeviceStatus(_vm.IsDeviceOnline, summary));
        SettingsPageView.ThemeChangedRequested += (_, pref) => DispatcherQueue.TryEnqueue(() => ApplyThemePreference(pref));
        SettingsPageView.VoiceRepliesToggled += (_, enabled) => DispatcherQueue.TryEnqueue(() => _chatVm.SpeakReplies = enabled);
        SettingsPageView.WakeWordToggled += (_, enabled) =>
        {
            if (enabled && _authSession.State == AuthSessionState.Active) _wakeWord.Start();
            else _wakeWord.Stop();
        };

        NotificationsList.ItemsSource = _vm.Notifications;
        _vm.Notifications.CollectionChanged += (_, _) =>
        {
            EmptyNotificationsText.Visibility = _vm.Notifications.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        };
    }

    private void SyncUserCard()
    {
        UserInitialsBlock.Text = _vm.UserInitials;
        UserNameBlock.Text = _vm.UserDisplayName;
        SidebarStatusText.Text = _vm.DeviceConnectionLabel;
        var statusBrush = ThemeResourceHelper.GetBrush(ShellRoot, _vm.IsDeviceOnline ? "StatusOnlineBrush" : "StatusOfflineBrush");
        SidebarStatusDot.Fill = statusBrush;
        SettingsPageView.UpdateDeviceStatus(_vm.IsDeviceOnline);
        HomePageView.SetDeviceStatus(_vm.IsDeviceOnline, _vm.IsDeviceOnline ? "This PC is connected to AIVA" : "No active device connection yet");
    }

    private void SendPromptInChat(string prompt)
    {
        _showingLogin = false;
        _vm.NavigateTo(AppSection.Chat);
        SwitchToSection(AppSection.Chat);
        _ = _chatVm.SendTextAsync(prompt);
    }

    private async Task<CommandExecutionResult> ExecuteLocalQuickActionAsync(string action)
    {
        var sw = System.Diagnostics.Stopwatch.StartNew();
        using var doc = System.Text.Json.JsonDocument.Parse("{}");
        var result = await _executor.ExecuteAsync(action, doc.RootElement);
        sw.Stop();
        var msg = result.Output.TryGetValue("message", out var m) && m != null ? (m.ToString() ?? "") : "";
        _deviceAgent.RecentActivity.Insert(0, new LocalActivityEntry
        {
            CommandId = Guid.NewGuid().ToString("N")[..8],
            Action = action,
            ParamsSummary = "{}",
            Status = result.Status,
            Message = msg,
            LatencyMs = sw.ElapsedMilliseconds
        });
        while (_deviceAgent.RecentActivity.Count > 100)
        {
            _deviceAgent.RecentActivity.RemoveAt(_deviceAgent.RecentActivity.Count - 1);
        }
        return result;
    }

    public void ApplyThemePreference(ThemePreference preference)
    {
        var requested = preference switch
        {
            ThemePreference.Light => ElementTheme.Light,
            ThemePreference.Dark => ElementTheme.Dark,
            _ => ElementTheme.Default
        };
        ShellRoot.RequestedTheme = requested;
        bool isDark = ShellRoot.ActualTheme == ElementTheme.Dark;
        if (requested == ElementTheme.Dark) isDark = true;
        else if (requested == ElementTheme.Light) isDark = false;

        _vm.IsDarkTheme = isDark;
        ThemeIcon.Glyph = isDark ? "\uE708" : "\uE706";
        BrandLogoImage.Source = new Microsoft.UI.Xaml.Media.Imaging.SvgImageSource(
            new Uri($"ms-appx:///Assets/Images/aiva-mark{(isDark ? "-dark" : "")}.svg"));
        HomePageView.UpdateArtworkTheme(isDark);
        ChatPageView.UpdateBannerArtwork(isDark);
        UpdateTitleBarCaptionColors();
        HighlightActiveNav(_vm.CurrentSection);
    }

    private void UpdateTitleBarCaptionColors()
    {
        if (_appWindow == null || !AppWindowTitleBar.IsCustomizationSupported()) return;
        var tb = _appWindow.TitleBar;
        tb.ButtonBackgroundColor = Colors.Transparent;
        tb.ButtonInactiveBackgroundColor = Colors.Transparent;

        bool dark = _vm.IsDarkTheme;
        var ink = ThemeResourceHelper.GetColor(ShellRoot, "TextPrimaryBrush");
        var hoverBg = ThemeResourceHelper.GetColor(ShellRoot, "CardHoverBackgroundBrush");
        tb.ButtonForegroundColor = ink;
        tb.ButtonHoverForegroundColor = ink;
        tb.ButtonHoverBackgroundColor = hoverBg;
        tb.ButtonInactiveForegroundColor = ink;
    }

    private void SwitchToSection(AppSection section)
    {
        HomePageView.Visibility = !_showingLogin && section == AppSection.Home ? Visibility.Visible : Visibility.Collapsed;
        ChatPageView.Visibility = !_showingLogin && section == AppSection.Chat ? Visibility.Visible : Visibility.Collapsed;
        ProjectsPageView.Visibility = !_showingLogin && section == AppSection.Projects ? Visibility.Visible : Visibility.Collapsed;
        AutomationPageView.Visibility = !_showingLogin && section == AppSection.Automation ? Visibility.Visible : Visibility.Collapsed;
        DevicesPageView.Visibility = !_showingLogin && section == AppSection.Devices ? Visibility.Visible : Visibility.Collapsed;
        ToolsPageView.Visibility = !_showingLogin && section == AppSection.Tools ? Visibility.Visible : Visibility.Collapsed;
        DiscoveryPageView.Visibility = !_showingLogin && section == AppSection.Discovery ? Visibility.Visible : Visibility.Collapsed;
        SettingsPageView.Visibility = !_showingLogin && section == AppSection.Settings ? Visibility.Visible : Visibility.Collapsed;
        HelpPageView.Visibility = !_showingLogin && section == AppSection.Help ? Visibility.Visible : Visibility.Collapsed;
        LoginPageView.Visibility = _showingLogin ? Visibility.Visible : Visibility.Collapsed;

        if (!_showingLogin && section == AppSection.Projects)
        {
            _ = ProjectsPageView.RefreshAsync();
        }
        else if (!_showingLogin && section == AppSection.Automation)
        {
            _ = AutomationPageView.RefreshAsync();
        }
        else if (!_showingLogin && section == AppSection.Devices)
        {
            _ = DevicesPageView.RefreshAsync();
        }
        else if (!_showingLogin && section == AppSection.Discovery)
        {
            _ = DiscoveryPageView.RefreshAsync();
        }
        else if (!_showingLogin && section == AppSection.Settings)
        {
            _ = SettingsPageView.RefreshCloudAsync();
        }

        HighlightActiveNav(section);
    }

    private void HighlightActiveNav(AppSection active)
    {
        var activeBrush = ThemeResourceHelper.GetBrush(ShellRoot, "NavActiveBgBrush");
        var transparent = new SolidColorBrush(Colors.Transparent);

        foreach (var (sec, btn) in _navButtons)
        {
            btn.Background = (!_showingLogin && sec == active) ? activeBrush : transparent;
        }
    }

    private void ShellRoot_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (_appWindow != null && (e.NewSize.Width < 900 || e.NewSize.Height < 600))
        {
            double scale = ShellRoot.XamlRoot?.RasterizationScale ?? 1.0;
            var clampedW = Math.Max((int)Math.Ceiling(900 * scale), _appWindow.Size.Width);
            var clampedH = Math.Max((int)Math.Ceiling(600 * scale), _appWindow.Size.Height);
            _appWindow.Resize(new SizeInt32(clampedW, clampedH));
        }

        bool compact = e.NewSize.Width < 1040;
        if (_vm.IsSidebarCompact != compact)
        {
            _vm.IsSidebarCompact = compact;
            SidebarColumn.Width = new GridLength(compact ? 68 : 224);
            var textVis = compact ? Visibility.Collapsed : Visibility.Visible;
            BrandTextPanel.Visibility = textVis;
            UserInfoPanel.Visibility = textVis;
            UserChevron.Visibility = textVis;
            UserCardButton.Padding = compact ? new Thickness(0) : new Thickness(8);
            UserCardButton.HorizontalAlignment = compact ? HorizontalAlignment.Center : HorizontalAlignment.Stretch;
            foreach (var btn in _navButtons.Values)
            {
                btn.HorizontalContentAlignment = compact ? HorizontalAlignment.Center : HorizontalAlignment.Left;
                btn.Padding = compact ? new Thickness(0) : new Thickness(12, 0, 12, 0);
            }
            foreach (var lbl in _navLabels)
            {
                lbl.Visibility = textVis;
            }
        }
    }

    private void NavButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn && btn.Tag is string tag && Enum.TryParse<AppSection>(tag, out var section))
        {
            _showingLogin = false;
            _vm.NavigateTo(section);
            SwitchToSection(section);
        }
    }

    private void UserCardButton_Click(object sender, RoutedEventArgs e)
    {
        _showingLogin = !_showingLogin;
        SwitchToSection(_vm.CurrentSection);
    }

    private void ThemeToggleButton_Click(object sender, RoutedEventArgs e)
    {
        var next = _vm.ToggleLightDark(_vm.IsDarkTheme);
        ApplyThemePreference(next);
    }

    private void FullscreenButton_Click(object sender, RoutedEventArgs e)
    {
        if (_appWindow == null) return;
        bool goingFull = _appWindow.Presenter.Kind != AppWindowPresenterKind.FullScreen;
        _appWindow.SetPresenter(goingFull ? AppWindowPresenterKind.FullScreen : AppWindowPresenterKind.Overlapped);
        _vm.IsFullScreen = goingFull;
        FullscreenIcon.Glyph = goingFull ? "\uE73F" : "\uE740";
    }

    private void NotificationsFlyout_Opened(object sender, object e)
    {
        _vm.MarkNotificationsRead();
        EmptyNotificationsText.Visibility = _vm.Notifications.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }
}
