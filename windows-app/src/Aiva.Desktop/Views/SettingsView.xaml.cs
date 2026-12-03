using System.Diagnostics;
using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace Aiva.Desktop.Views;

public sealed partial class SettingsView : UserControl
{
    private IAivaApiClient? _api;
    private AuthSessionService? _session;
    private IConfigStore? _config;
    private PermissionsStore? _perms;
    private MemorySettingsDto _memSettings = new();
    private string _waMeUrl = "";
    private bool _suppressEvents;

    public event EventHandler<ThemePreference>? ThemeChangedRequested;
    public event EventHandler<bool>? WakeWordToggled;

    public SettingsView()
    {
        InitializeComponent();
    }

    public void Initialize(IAivaApiClient api, AuthSessionService session, IConfigStore config, PermissionsStore perms)
    {
        _api = api;
        _session = session;
        _config = config;
        _perms = perms;
        LoadLocalSettings();
    }

    public void LoadLocalSettings()
    {
        if (_config == null || _perms == null) return;
        _suppressEvents = true;
        try
        {
            var cfg = _config.Load();
            StartupSwitch.IsOn = cfg.StartWithWindows;
            BackgroundSwitch.IsOn = cfg.RunInBackground;
            WakeWordSwitch.IsOn = cfg.WakeWordEnabled;
            ThemeCombo.SelectedIndex = cfg.ThemePreference switch
            {
                ThemePreference.Light => 1,
                ThemePreference.Dark => 2,
                _ => 0
            };

            var p = _perms.GetSnapshot();
            PermOpenApps.IsOn = p.OpenApps;
            PermMedia.IsOn = p.MediaVolume;
            PermKeyboard.IsOn = p.KeyboardInput;
            PermFiles.IsOn = p.Files;
            PermScreenshot.IsOn = p.Screenshot;
            PermLock.IsOn = p.LockScreen;
            PermInfo.IsOn = p.SystemInfo;
            PermPower.IsOn = p.SystemPower;

            AccountSummaryText.Text = string.IsNullOrWhiteSpace(cfg.UserEmail)
                ? $"Not signed in · Server: {cfg.ServerUrl}"
                : $"{cfg.UserName} ({cfg.UserEmail}) · Server: {cfg.ServerUrl}";
        }
        finally
        {
            _suppressEvents = false;
        }
    }

    public async Task RefreshCloudAsync()
    {
        LoadLocalSettings();
        if (_api == null || _session?.State == AuthSessionState.SignedOut) return;

        var wa = await _api.GetWhatsAppStatusAsync();
        if (wa.Ok && wa.Data != null)
        {
            WaStatusText.Text = string.IsNullOrWhiteSpace(wa.Data.LinkedPhoneMasked)
                ? $"Not linked · Gate: {wa.Data.GateState}"
                : $"Linked to {wa.Data.LinkedPhoneMasked} · Session: {wa.Data.SessionState}";
            WaUnlinkButton.Visibility = string.IsNullOrWhiteSpace(wa.Data.LinkedPhoneMasked) ? Visibility.Collapsed : Visibility.Visible;
        }

        var contacts = await _api.GetWhatsAppContactsAsync();
        if (contacts.Ok && contacts.Data != null)
        {
            RenderContacts(contacts.Data);
        }

        var mem = await _api.GetMemoryOverviewAsync();
        if (mem.Ok && mem.Data != null)
        {
            _memSettings = mem.Data.Settings ?? new MemorySettingsDto();
            _suppressEvents = true;
            MemEnabledSwitch.IsOn = _memSettings.MemoryEnabled;
            MemPausedSwitch.IsOn = _memSettings.LearningPaused;
            MemProactiveSwitch.IsOn = _memSettings.ProactiveSuggestionsEnabled;
            _suppressEvents = false;

            MemoryCountText.Text = $"{mem.Data.Memories.Count} stored memories · {mem.Data.Reminders.Count} reminders";
            RenderMemories(mem.Data.Memories);
        }
    }

    private void RenderContacts(List<WhatsAppContactDto> contacts)
    {
        WaContactsList.Children.Clear();
        foreach (var c in contacts)
        {
            var border = new Border
            {
                Background = (Brush)Application.Current.Resources["CardSubtleBrush"],
                CornerRadius = new CornerRadius(10),
                Padding = new Thickness(12, 8, 12, 8)
            };
            var g = new Grid();
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var aliases = c.Aliases.Count > 0 ? $" ({string.Join(", ", c.Aliases)})" : "";
            var txt = new TextBlock
            {
                Text = $"{c.DisplayName}{aliases} — {c.PhoneE164}",
                FontSize = 13,
                VerticalAlignment = VerticalAlignment.Center,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"]
            };
            var del = new Button { Content = "Remove", Padding = new Thickness(10, 4, 10, 4) };
            del.Click += async (_, _) =>
            {
                if (_api != null)
                {
                    await _api.DeleteWhatsAppContactAsync(c.Id);
                    await RefreshCloudAsync();
                }
            };
            Grid.SetColumn(del, 1);
            g.Children.Add(txt);
            g.Children.Add(del);
            border.Child = g;
            WaContactsList.Children.Add(border);
        }
    }

    private void RenderMemories(List<MemoryItemDto> memories)
    {
        RecentMemoriesPanel.Children.Clear();
        foreach (var m in memories.Take(8))
        {
            var border = new Border
            {
                Background = (Brush)Application.Current.Resources["CardSubtleBrush"],
                CornerRadius = new CornerRadius(10),
                Padding = new Thickness(12, 8, 12, 8)
            };
            var g = new Grid { ColumnSpacing = 10 };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var text = string.IsNullOrWhiteSpace(m.Summary) ? m.Content : m.Summary;
            var lbl = new TextBlock
            {
                Text = $"[{m.Type}] {text}",
                FontSize = 12.5,
                TextWrapping = TextWrapping.Wrap,
                VerticalAlignment = VerticalAlignment.Center,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"]
            };
            var del = new Button { Content = "Forget", Padding = new Thickness(10, 4, 10, 4) };
            del.Click += async (_, _) =>
            {
                if (_api != null)
                {
                    await _api.DeleteMemoryAsync(m.Id);
                    await RefreshCloudAsync();
                }
            };
            Grid.SetColumn(del, 1);
            g.Children.Add(lbl);
            g.Children.Add(del);
            border.Child = g;
            RecentMemoriesPanel.Children.Add(border);
        }
    }

    private async void WaStartLink_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null || string.IsNullOrWhiteSpace(WaPhoneBox.Text)) return;
        var res = await _api.StartWhatsAppLinkAsync(WaPhoneBox.Text);
        if (!res.Ok || res.Data == null)
        {
            WaStatusText.Text = res.ErrorMessage;
            return;
        }
        WaCodeBox.Visibility = Visibility.Visible;
        WaLinkCodeText.Text = res.Data.LinkCode;
        WaInstructionsText.Text = string.IsNullOrWhiteSpace(res.Data.Instructions)
            ? "Send this code from your WhatsApp number to AIVA to link your account."
            : res.Data.Instructions;
        _waMeUrl = res.Data.WaMeUrl;
        WaOpenChatButton.Visibility = CommandValidator.TryValidateHttpUrl(_waMeUrl, out _) ? Visibility.Visible : Visibility.Collapsed;
        WaOutboundVerifyRow.Visibility = res.Data.VerifyMode == "outbound" ? Visibility.Visible : Visibility.Collapsed;
    }

    private void WaOpenLink_Click(object sender, RoutedEventArgs e)
    {
        if (CommandValidator.TryValidateHttpUrl(_waMeUrl, out var uri) && uri != null)
        {
            Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
        }
    }

    private async void WaVerifyOutbound_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null || string.IsNullOrWhiteSpace(WaVerifyCodeInput.Text)) return;
        var res = await _api.VerifyOutboundWhatsAppAsync(WaVerifyCodeInput.Text);
        WaStatusText.Text = res.Ok ? "WhatsApp verified!" : res.ErrorMessage;
        if (res.Ok)
        {
            WaCodeBox.Visibility = Visibility.Collapsed;
            if (_session != null) await _session.RestoreSessionAsync();
            await RefreshCloudAsync();
        }
    }

    private async void WaUnlink_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;
        await _api.UnlinkWhatsAppAsync();
        WaCodeBox.Visibility = Visibility.Collapsed;
        await RefreshCloudAsync();
    }

    private async void WaTest_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;
        var res = await _api.SendWhatsAppTestAsync();
        WaStatusText.Text = res.Ok ? "Test message sent to your linked WhatsApp." : res.ErrorMessage;
    }

    private async void AddContact_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null || string.IsNullOrWhiteSpace(ContactNameBox.Text) || string.IsNullOrWhiteSpace(ContactPhoneBox.Text)) return;
        var res = await _api.AddWhatsAppContactAsync(ContactNameBox.Text, ContactPhoneBox.Text, ContactAliasesBox.Text);
        if (res.Ok)
        {
            ContactNameBox.Text = "";
            ContactPhoneBox.Text = "";
            ContactAliasesBox.Text = "";
            await RefreshCloudAsync();
        }
    }

    private async void MemorySetting_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _api == null) return;
        _memSettings.MemoryEnabled = MemEnabledSwitch.IsOn;
        _memSettings.LearningPaused = MemPausedSwitch.IsOn;
        _memSettings.ProactiveSuggestionsEnabled = MemProactiveSwitch.IsOn;
        await _api.UpdateMemorySettingsAsync(_memSettings);
    }

    private async void ExportMemory_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;
        var res = await _api.ExportMemoriesRawJsonAsync();
        if (!res.Ok || string.IsNullOrEmpty(res.Data)) return;

        var downloads = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads");
        Directory.CreateDirectory(downloads);
        var path = Path.Combine(downloads, $"aiva-memory-export-{DateTime.Now:yyyyMMdd-HHmm}.json");
        await File.WriteAllTextAsync(path, res.Data);
        MemoryActionFeedback.Text = $"Exported memories to {path}";
        MemoryActionFeedback.Visibility = Visibility.Visible;
    }

    private async void ForgetAllMemory_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;
        var dlg = new ContentDialog
        {
            Title = "Forget All Memories?",
            Content = "This permanently deletes your stored AIVA memories on the server.",
            PrimaryButtonText = "Delete All",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
        {
            await _api.ForgetAllMemoriesAsync();
            await RefreshCloudAsync();
        }
    }

    private void ThemeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressEvents || _config == null) return;
        var pref = ThemeCombo.SelectedIndex switch
        {
            1 => ThemePreference.Light,
            2 => ThemePreference.Dark,
            _ => ThemePreference.System
        };
        var cfg = _config.Load();
        cfg.ThemePreference = pref;
        _config.Save(cfg);
        ThemeChangedRequested?.Invoke(this, pref);
    }

    private void StartupSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _config == null) return;
        var cfg = _config.Load();
        cfg.StartWithWindows = StartupSwitch.IsOn;
        _config.Save(cfg);
        StartupRegistrationService.SetEnabled(StartupSwitch.IsOn);
    }

    private void BackgroundSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _config == null) return;
        var cfg = _config.Load();
        cfg.RunInBackground = BackgroundSwitch.IsOn;
        _config.Save(cfg);
    }

    private void WakeWordSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _config == null) return;
        var cfg = _config.Load();
        cfg.WakeWordEnabled = WakeWordSwitch.IsOn;
        _config.Save(cfg);
        WakeWordToggled?.Invoke(this, WakeWordSwitch.IsOn);
    }

    private void Permission_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _perms == null) return;
        _perms.Update(p =>
        {
            p.OpenApps = PermOpenApps.IsOn;
            p.MediaVolume = PermMedia.IsOn;
            p.KeyboardInput = PermKeyboard.IsOn;
            p.Files = PermFiles.IsOn;
            p.Screenshot = PermScreenshot.IsOn;
            p.LockScreen = PermLock.IsOn;
            p.SystemInfo = PermInfo.IsOn;
            p.SystemPower = PermPower.IsOn;
        });
    }

    private async void SignOut_Click(object sender, RoutedEventArgs e)
    {
        if (_session != null) await _session.LogoutAsync();
    }
}
