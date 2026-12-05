using System.Collections.ObjectModel;
using Aiva.Core.Models;
using Aiva.Core.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace Aiva.Desktop.ViewModels;

public sealed partial class MainShellViewModel : ObservableObject
{
    private readonly IConfigStore _configStore;

    [ObservableProperty]
    private AppSection _currentSection = AppSection.Home;

    [ObservableProperty]
    private bool _isAuthenticated;

    [ObservableProperty]
    private bool _isSidebarCompact;

    [ObservableProperty]
    private bool _isFullScreen;

    [ObservableProperty]
    private bool _isDarkTheme;

    [ObservableProperty]
    private string _userDisplayName = "Workspace";

    [ObservableProperty]
    private string _userEmail = "";

    [ObservableProperty]
    private string _userInitials = "A";

    [ObservableProperty]
    private string _deviceConnectionLabel = "Offline";

    [ObservableProperty]
    private bool _isDeviceOnline;

    [ObservableProperty]
    private bool _hasUnreadNotifications;

    [ObservableProperty]
    private string _comingSoonTitle = "";

    [ObservableProperty]
    private string _comingSoonSubtitle = "";

    public ObservableCollection<NotificationBannerItem> Notifications { get; } = [];

    public MainShellViewModel(IConfigStore configStore)
    {
        _configStore = configStore;
        var cfg = _configStore.Load();
        if (!string.IsNullOrWhiteSpace(cfg.UserName))
        {
            ApplyUserIdentity(cfg.UserName, cfg.UserEmail);
        }
        ThemePreference = cfg.ThemePreference;
    }

    public ThemePreference ThemePreference { get; private set; }

    public void ApplyUserIdentity(string? name, string? email)
    {
        var cleanName = string.IsNullOrWhiteSpace(name)
            ? (string.IsNullOrWhiteSpace(email) ? "Workspace" : email.Split('@')[0])
            : name.Trim();
        UserDisplayName = cleanName;
        UserEmail = (email ?? "").Trim();
        UserInitials = cleanName.Length > 0 ? char.ToUpperInvariant(cleanName[0]).ToString() : "A";
    }

    public void UpdateDeviceStatus(DeviceConnectionState state)
    {
        IsDeviceOnline = state == DeviceConnectionState.Connected;
        DeviceConnectionLabel = state switch
        {
            DeviceConnectionState.Connected => "Online",
            DeviceConnectionState.Connecting => "Connecting",
            DeviceConnectionState.Reconnecting => "Reconnecting",
            DeviceConnectionState.VerificationRequired => "Verify Phone",
            DeviceConnectionState.Revoked => "Revoked",
            _ => "Offline"
        };
    }

    public void AddNotification(string title, string body)
    {
        Notifications.Insert(0, new NotificationBannerItem
        {
            Title = title,
            Body = body,
            IsUnread = true
        });
        while (Notifications.Count > 25)
        {
            Notifications.RemoveAt(Notifications.Count - 1);
        }
        HasUnreadNotifications = true;
    }

    [RelayCommand]
    public void MarkNotificationsRead()
    {
        foreach (var item in Notifications)
        {
            item.IsUnread = false;
        }
        HasUnreadNotifications = false;
    }

    [RelayCommand]
    public void NavigateTo(AppSection section)
    {
        switch (section)
        {
            case AppSection.Projects:
                ComingSoonTitle = "Projects";
                ComingSoonSubtitle = "Project workspaces do not have a backend endpoint yet. They will appear here once the server Projects API ships.";
                break;
            case AppSection.Automation:
                ComingSoonTitle = "Automation";
                ComingSoonSubtitle = "Workflow DAG automation endpoints are not exposed yet on the cloud API. You can still schedule time-based reminders via Chat.";
                break;
            case AppSection.Tools:
                ComingSoonTitle = "Tools";
                ComingSoonSubtitle = "The live tools registry endpoint is not exposed separately yet. Device capabilities are configurable under Settings.";
                break;
        }
        CurrentSection = section;
    }

    public ThemePreference ToggleLightDark(bool currentlyDark)
    {
        var next = currentlyDark ? ThemePreference.Light : ThemePreference.Dark;
        ThemePreference = next;
        IsDarkTheme = next == ThemePreference.Dark;
        var cfg = _configStore.Load();
        cfg.ThemePreference = next;
        _configStore.Save(cfg);
        return next;
    }
}
