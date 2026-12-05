using System.Diagnostics;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace Aiva.Desktop.Views;

public sealed partial class HelpView : UserControl
{
    private UpdateService? _updater;
    private UpdateCheckResult? _lastCheck;
    private readonly Version _installedVersion;

    public event EventHandler? RestartForUpdateRequested;

    public HelpView()
    {
        InitializeComponent();
        _installedVersion = AppVersionInfo.VersionObject;
        HelpAppTitleText.Text = $"{AppVersionInfo.AppDisplayName} for Windows";
        InstalledVersionText.Text = $"Version {AppVersionInfo.ShortVersion}";
    }

    public void Initialize(UpdateService updater)
    {
        _updater = updater;
    }

    public async Task CheckForUpdatesAsync()
    {
        if (_updater == null) return;
        UpdateStatusText.Visibility = Visibility.Visible;
        UpdateStatusText.Text = "Checking latest release manifest...";
        InstallUpdateButton.Visibility = Visibility.Collapsed;

        var res = await _updater.CheckForUpdateAsync(_installedVersion);
        _lastCheck = res;
        if (res.RemoteInfo == null)
        {
            UpdateStatusText.Text = string.IsNullOrWhiteSpace(res.ErrorMessage)
                ? "Could not reach release manifest."
                : $"Could not check updates: {res.ErrorMessage}";
            return;
        }

        if (res.UpdateAvailable)
        {
            UpdateStatusText.Text = $"Update available: v{res.RemoteInfo.Version} ({res.RemoteInfo.SizeHuman}, released {res.RemoteInfo.ReleaseDate})\nSHA-256: {res.RemoteInfo.Sha256}";
            InstallUpdateButton.Visibility = Visibility.Visible;
        }
        else
        {
            UpdateStatusText.Text = $"You are up to date (v{res.RemoteInfo.Version ?? res.InstalledVersion}, released {res.RemoteInfo.ReleaseDate ?? "latest"}).";
        }
    }

    private void HelpSearchBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        var q = (HelpSearchBox.Text ?? "").Trim().ToLowerInvariant();
        if (string.IsNullOrEmpty(q))
        {
            TopicGettingStarted.Opacity = 1;
            TopicVoiceCommands.Opacity = 1;
            TopicConnectPhone.Opacity = 1;
            TopicTroubleshooting.Opacity = 1;
            return;
        }

        TopicGettingStarted.Opacity = "getting started setup install account otp".Contains(q) || q.Contains("start") || q.Contains("setup") ? 1 : 0.45;
        TopicVoiceCommands.Opacity = "voice commands hey aiva ctrl space mic speak".Contains(q) || q.Contains("voice") || q.Contains("command") ? 1 : 0.45;
        TopicConnectPhone.Opacity = "connect phone whatsapp android link number".Contains(q) || q.Contains("phone") || q.Contains("whatsapp") ? 1 : 0.45;
        TopicTroubleshooting.Opacity = "troubleshooting error offline smartscreen sign in reconnect".Contains(q) || q.Contains("fix") || q.Contains("error") ? 1 : 0.45;
    }

    private async void TopicCard_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button btn || btn.Tag is not string tag) return;
        var (title, body) = tag switch
        {
            "started" => (
                "Getting started",
                "1. Sign in with your email and the 6-digit verification code.\n" +
                "2. This Windows PC registers automatically and connects to AIVA cloud.\n" +
                "3. Use the Home command bar or press Ctrl+Space anytime to talk to AIVA."
            ),
            "voice" => (
                "Voice commands",
                "• Say 'Hey AIVA' or press Ctrl+Space from anywhere (even while minimized to the tray).\n" +
                "• Try: 'Lock my laptop', 'Show recent downloads', 'Set volume to 40', 'Take a screenshot', or 'Remind me in 20 minutes'."
            ),
            "phone" => (
                "Connect your phone",
                "• Open Settings → WhatsApp, enter your phone number with country code, and click Save.\n" +
                "• Send the AIVA-XXXXXX verification code on WhatsApp to link your phone.\n" +
                "• Once linked, message AIVA from WhatsApp to control your laptop remotely."
            ),
            _ => (
                "Troubleshooting",
                "• Offline status: Open Devices → Add device → Reconnect This PC.\n" +
                "• Sign-in issues: Check your spam folder for the 6-digit email OTP.\n" +
                "• Windows SmartScreen: For unsigned builds, click More info → Run anyway after verifying SHA-256 on aivaserve.duckdns.org."
            )
        };

        var dlg = new ContentDialog
        {
            Title = title,
            Content = new TextBlock { Text = body, TextWrapping = TextWrapping.Wrap, FontSize = 13.5, LineHeight = 21 },
            CloseButtonText = "Close",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot
        };
        await dlg.ShowAsync();
    }

    private async void Shortcuts_Click(object sender, RoutedEventArgs e)
    {
        var body =
            "• Ctrl+Space: Global Push-to-Talk voice command (works from system tray)\n" +
            "• Wake Phrase: Say 'Hey AIVA' or 'AIVA' when enabled in Settings\n" +
            "• Enter: Send command or chat message\n" +
            "• Devices → Quick Tiles: One-click Lock, Sleep, Screenshot, and Power controls";
        var dlg = new ContentDialog
        {
            Title = "Shortcuts & Quick Reference",
            Content = new TextBlock { Text = body, TextWrapping = TextWrapping.Wrap, FontSize = 13.5, LineHeight = 21 },
            CloseButtonText = "Close",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot
        };
        await dlg.ShowAsync();
    }

    private async void CheckUpdates_Click(object sender, RoutedEventArgs e) => await CheckForUpdatesAsync();

    private async void InstallUpdate_Click(object sender, RoutedEventArgs e)
    {
        if (_updater == null || _lastCheck == null || _lastCheck.RemoteInfo == null) return;

        InstallUpdateButton.IsEnabled = false;
        UpdateStatusText.Text = $"Downloading v{_lastCheck.RemoteInfo.Version} and verifying SHA-256...";
        try
        {
            var (ok, installerPath, err) = await _updater.DownloadAndVerifyInstallerAsync(
                _lastCheck.DownloadUrl,
                _lastCheck.RemoteInfo.Sha256,
                _lastCheck.RemoteInfo.Filename ?? "AIVA-Setup.exe");

            if (!ok)
            {
                UpdateStatusText.Text = $"Update failed: {err}";
                return;
            }

            UpdateStatusText.Text = "Verified! Launching installer...";
            Process.Start(new ProcessStartInfo
            {
                FileName = installerPath,
                Arguments = "/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /NORESTART",
                UseShellExecute = true
            });
            RestartForUpdateRequested?.Invoke(this, EventArgs.Empty);
        }
        finally
        {
            InstallUpdateButton.IsEnabled = true;
        }
    }
}
