using System.Diagnostics;
using System.Reflection;
using Aiva.Core.Services;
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
        var v = Assembly.GetExecutingAssembly().GetName().Version ?? new Version(1, 0, 0);
        _installedVersion = new Version(v.Major, v.Minor, Math.Max(0, v.Build));
        InstalledVersionText.Text = $"Installed version: {_installedVersion.Major}.{_installedVersion.Minor}.{_installedVersion.Build}";
    }

    public void Initialize(UpdateService updater)
    {
        _updater = updater;
    }

    public async Task CheckForUpdatesAsync()
    {
        if (_updater == null) return;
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
