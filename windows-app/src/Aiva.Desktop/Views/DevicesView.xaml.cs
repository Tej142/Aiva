using Aiva.Core.Models;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;

namespace Aiva.Desktop.Views;

public sealed partial class DevicesView : UserControl
{
    private IAivaApiClient? _api;
    private IConfigStore? _configStore;
    private DeviceWebSocketAgent? _agent;
    private Func<string, Task<CommandExecutionResult>>? _executeLocalActionAsync;
    private string _currentDeviceId = "";
    private List<DeviceDto> _lastDevices = [];
    private List<AuditLogEntry> _lastCloudLogs = [];

    public event EventHandler<string>? SummaryUpdated;
    public event EventHandler<string>? RemoteActionPromptSubmitted;

    public DevicesView()
    {
        InitializeComponent();
        ActualThemeChanged += (_, _) =>
        {
            RenderDevices(_lastDevices);
            RenderAuditLogs(_lastCloudLogs);
        };
    }

    public void Initialize(
        IAivaApiClient api,
        IConfigStore configStore,
        DeviceWebSocketAgent agent,
        Func<string, Task<CommandExecutionResult>>? executeLocalActionAsync = null)
    {
        _api = api;
        _configStore = configStore;
        _agent = agent;
        _executeLocalActionAsync = executeLocalActionAsync;

        _agent.StatusChanged += (_, _) => DispatcherQueue.TryEnqueue(() => RenderDevices(_lastDevices));
        _agent.ActivityRecorded += (_, _) => DispatcherQueue.TryEnqueue(() => _ = RefreshAsync());
        RenderDevices([]);
    }

    public async Task RefreshAsync()
    {
        if (_api == null || _configStore == null) return;
        _currentDeviceId = _configStore.Load().DeviceId;

        var devRes = await _api.GetDevicesAsync();
        if (devRes.Ok && devRes.Data != null)
        {
            _lastDevices = devRes.Data;
            RenderDevices(devRes.Data);
            int onlineCount = devRes.Data.Count(d =>
            {
                bool isThis = !string.IsNullOrEmpty(_currentDeviceId) && d.Id == _currentDeviceId;
                return (isThis && _agent?.State == DeviceConnectionState.Connected)
                    || d.IsOnline
                    || string.Equals(d.Status, "online", StringComparison.OrdinalIgnoreCase);
            });
            SummaryUpdated?.Invoke(this, $"{devRes.Data.Count} device(s) · {onlineCount} online");
        }

        var auditRes = await _api.GetAuditLogsAsync(30);
        _lastCloudLogs = auditRes.Ok ? auditRes.Data ?? [] : [];
        RenderAuditLogs(_lastCloudLogs);
    }

    private void RenderDevices(List<DeviceDto> devices)
    {
        DevicesGrid.Children.Clear();
        DevicesGrid.ColumnDefinitions.Clear();
        DevicesGrid.RowDefinitions.Clear();

        var list = devices.Count > 0
            ? devices
            : new List<DeviceDto>
            {
                new()
                {
                    Id = _currentDeviceId,
                    Name = Environment.MachineName,
                    Platform = "windows",
                    Status = _agent?.State == DeviceConnectionState.Connected ? "online" : "offline",
                    IsOnline = _agent?.State == DeviceConnectionState.Connected
                }
            };

        DevicesEmptyText.Visibility = devices.Count == 0 && _agent?.State == DeviceConnectionState.Unregistered
            ? Visibility.Visible
            : Visibility.Collapsed;

        for (int c = 0; c < 3; c++)
        {
            DevicesGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        }

        int rows = Math.Max(1, (int)Math.Ceiling(list.Count / 3.0));
        for (int r = 0; r < rows; r++)
        {
            DevicesGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        }

        for (int i = 0; i < list.Count; i++)
        {
            var card = BuildDeviceCard(list[i]);
            Grid.SetRow(card, i / 3);
            Grid.SetColumn(card, i % 3);
            DevicesGrid.Children.Add(card);
        }
    }

    private Border BuildDeviceCard(DeviceDto dev)
    {
        bool isThis = (!string.IsNullOrEmpty(_currentDeviceId) && dev.Id == _currentDeviceId)
            || string.Equals(dev.Name, Environment.MachineName, StringComparison.OrdinalIgnoreCase);
        bool isOnline = (isThis && _agent?.State == DeviceConnectionState.Connected)
            || dev.IsOnline
            || string.Equals(dev.Status, "online", StringComparison.OrdinalIgnoreCase);
        bool isPhone = dev.Platform.Contains("android", StringComparison.OrdinalIgnoreCase)
            || dev.Platform.Contains("phone", StringComparison.OrdinalIgnoreCase);

        var card = new Border
        {
            Background = ThemeResourceHelper.GetBrush(this, "CardBackgroundBrush"),
            BorderBrush = ThemeResourceHelper.GetBrush(this, "BorderSubtleBrush"),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(16),
            Padding = new Thickness(20, 18, 20, 18)
        };

        var root = new StackPanel { Spacing = 14 };

        // Header: Icon Box + Name/Subtitle + Overflow Menu
        var head = new Grid { ColumnSpacing = 12 };
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        var iconBox = new Border
        {
            Width = 38,
            Height = 38,
            CornerRadius = new CornerRadius(10),
            Background = ThemeResourceHelper.GetBrush(this, "CardSubtleBrush"),
            Child = new FontIcon
            {
                Glyph = isPhone ? "\uE8EA" : "\uE7F8",
                FontSize = 16,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            }
        };

        var meta = new StackPanel { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
        meta.Children.Add(new TextBlock
        {
            Text = dev.Name,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            FontSize = 15,
            TextTrimming = TextTrimming.CharacterEllipsis,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
        });

        var subLabel = FormatPlatform(dev.Platform);
        if (isThis) subLabel += " · This device";
        else if (!isOnline && dev.LastSeen > 0) subLabel += $" · Last seen {FormatRelativeTime(dev.LastSeen)}";
        meta.Children.Add(new TextBlock
        {
            Text = subLabel,
            FontSize = 12.5,
            TextTrimming = TextTrimming.CharacterEllipsis,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
        });

        var moreBtn = new Button
        {
            Style = (Style)Application.Current.Resources["GhostPillButtonStyle"],
            Padding = new Thickness(8, 0, 8, 0),
            Visibility = string.IsNullOrWhiteSpace(dev.Id) ? Visibility.Collapsed : Visibility.Visible,
            Content = new FontIcon
            {
                Glyph = "\uE712",
                FontSize = 13,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            }
        };
        var menu = new MenuFlyout();
        var renameItem = new MenuFlyoutItem { Text = "Rename device" };
        renameItem.Click += async (_, _) => await PromptRenameAsync(dev);
        var revokeItem = new MenuFlyoutItem { Text = "Revoke device" };
        revokeItem.Click += async (_, _) => await ConfirmRevokeAsync(dev);
        menu.Items.Add(renameItem);
        menu.Items.Add(revokeItem);
        moreBtn.Flyout = menu;

        Grid.SetColumn(iconBox, 0);
        Grid.SetColumn(meta, 1);
        Grid.SetColumn(moreBtn, 2);
        head.Children.Add(iconBox);
        head.Children.Add(meta);
        head.Children.Add(moreBtn);
        root.Children.Add(head);

        // Status Indicator Row
        var statusRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        statusRow.Children.Add(new Ellipse
        {
            Width = 7,
            Height = 7,
            VerticalAlignment = VerticalAlignment.Center,
            Fill = ThemeResourceHelper.GetBrush(this, !dev.Approved ? "WarningAmberBrush" : (isOnline ? "StatusOnlineBrush" : "StatusOfflineBrush"))
        });
        var statusText = !dev.Approved ? "Pending Approval" : (isOnline ? "Online" : "Offline");
        if (dev.State?.Locked == true) statusText += " · Locked";
        if (dev.State?.Battery != null && dev.State.Battery.TryGetValue("percent", out var pctObj))
        {
            statusText += $" · {pctObj}%";
        }
        statusRow.Children.Add(new TextBlock
        {
            Text = statusText,
            FontSize = 12.5,
            FontWeight = Microsoft.UI.Text.FontWeights.Medium,
            Foreground = ThemeResourceHelper.GetBrush(this, isOnline ? "TextPrimaryBrush" : "TextSecondaryBrush")
        });
        root.Children.Add(statusRow);

        if (!dev.Approved && _api != null)
        {
            var approveBar = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            var appBtn = new Button
            {
                Style = (Style)Application.Current.Resources["PrimaryPillButtonStyle"],
                Content = "Approve Device"
            };
            appBtn.Click += async (_, _) =>
            {
                await _api.ApproveDeviceAsync(dev.Id);
                await RefreshAsync();
            };
            var denyBtn = new Button
            {
                Style = (Style)Application.Current.Resources["GhostPillButtonStyle"],
                Content = "Deny"
            };
            denyBtn.Click += async (_, _) =>
            {
                await _api.DenyDeviceAsync(dev.Id);
                await RefreshAsync();
            };
            approveBar.Children.Add(appBtn);
            approveBar.Children.Add(denyBtn);
            root.Children.Add(approveBar);
        }
        else if (isPhone && dev.Capabilities.Count == 0)
        {
            root.Children.Add(new TextBlock
            {
                Text = "Mobile controller device (no remote control tools advertised yet).",
                FontSize = 12,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });
        }
        else
        {
            // 4 Quick Action Tiles
            var tiles = new Grid { ColumnSpacing = 8 };
            for (int c = 0; c < 4; c++)
            {
                tiles.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            }

            var tile1 = BuildActionTile("\uE72E", "Lock", isOnline, async () => await RunDeviceActionAsync(dev, isThis, "lock_screen", $"Lock {dev.Name}"));
            var tile2 = BuildActionTile("\uE708", "Sleep", isOnline, async () => await RunDeviceActionAsync(dev, isThis, "sleep", $"Put {dev.Name} to sleep"));
            var tile3 = BuildActionTile("\uE722", "Screenshot", isOnline, async () => await RunDeviceActionAsync(dev, isThis, "screenshot", $"Take a screenshot on {dev.Name}"));

            var powerTile = BuildActionTile("\uE7E8", "Power", isOnline, null);
            var powerMenu = new MenuFlyout();
            var sleepOpt = new MenuFlyoutItem { Text = "Sleep" };
            sleepOpt.Click += async (_, _) => await RunDeviceActionAsync(dev, isThis, "sleep", $"Put {dev.Name} to sleep");
            var restartOpt = new MenuFlyoutItem { Text = "Restart" };
            restartOpt.Click += async (_, _) => await RunDeviceActionAsync(dev, isThis, "restart", $"Restart {dev.Name}");
            var shutdownOpt = new MenuFlyoutItem { Text = "Shut down" };
            shutdownOpt.Click += async (_, _) => await RunDeviceActionAsync(dev, isThis, "shutdown", $"Shut down {dev.Name}");
            powerMenu.Items.Add(sleepOpt);
            powerMenu.Items.Add(restartOpt);
            powerMenu.Items.Add(shutdownOpt);
            powerTile.Flyout = powerMenu;

            Grid.SetColumn(tile1, 0);
            Grid.SetColumn(tile2, 1);
            Grid.SetColumn(tile3, 2);
            Grid.SetColumn(powerTile, 3);
            tiles.Children.Add(tile1);
            tiles.Children.Add(tile2);
            tiles.Children.Add(tile3);
            tiles.Children.Add(powerTile);
            root.Children.Add(tiles);
        }

        card.Child = root;
        return card;
    }

    private Button BuildActionTile(string glyph, string label, bool enabled, Func<Task>? onClick)
    {
        var btn = new Button
        {
            Style = (Style)Application.Current.Resources["DeviceTileButtonStyle"],
            IsEnabled = enabled
        };

        var stack = new StackPanel
        {
            Spacing = 6,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center
        };
        stack.Children.Add(new FontIcon
        {
            Glyph = glyph,
            FontSize = 15,
            Foreground = ThemeResourceHelper.GetBrush(this, enabled ? "TextPrimaryBrush" : "TextMutedBrush")
        });
        stack.Children.Add(new TextBlock
        {
            Text = label,
            FontSize = 11.5,
            FontWeight = Microsoft.UI.Text.FontWeights.Medium,
            HorizontalAlignment = HorizontalAlignment.Center,
            Foreground = ThemeResourceHelper.GetBrush(this, enabled ? "TextPrimaryBrush" : "TextMutedBrush")
        });

        btn.Content = stack;
        if (onClick != null)
        {
            btn.Click += async (_, _) => await onClick();
        }
        return btn;
    }

    private async Task RunDeviceActionAsync(DeviceDto dev, bool isThis, string action, string remotePrompt)
    {
        if (isThis && _executeLocalActionAsync != null)
        {
            var result = await _executeLocalActionAsync(action);
            var msg = result.Output.TryGetValue("message", out var m) && m != null
                ? m.ToString() ?? action
                : $"{FormatActionTitle(action)}: {result.Status}";
            ShowFeedback(msg);
            await RefreshAsync();
            return;
        }

        RemoteActionPromptSubmitted?.Invoke(this, remotePrompt);
    }

    private void ShowFeedback(string text)
    {
        ActionFeedbackText.Text = text;
        ActionFeedbackBanner.Visibility = Visibility.Visible;
    }

    private void DismissFeedback_Click(object sender, RoutedEventArgs e)
    {
        ActionFeedbackBanner.Visibility = Visibility.Collapsed;
    }

    private void RenderAuditLogs(List<AuditLogEntry> cloudLogs)
    {
        AuditContainer.Children.Clear();
        var items = new List<(string Action, string Status, string Source, DateTimeOffset Time)>();
        var deviceNameLookup = _lastDevices.ToDictionary(d => d.Id, d => d.Name);

        if (_agent != null)
        {
            foreach (var loc in _agent.RecentActivity.Take(15))
            {
                items.Add((loc.Action, loc.Status, $"This device ({Environment.MachineName})", loc.Timestamp));
            }
        }

        foreach (var cl in cloudLogs.Take(20))
        {
            var dt = DateTimeOffset.FromUnixTimeSeconds((long)cl.CreatedAt).ToLocalTime();
            var devLabel = !string.IsNullOrWhiteSpace(cl.DeviceId) && deviceNameLookup.TryGetValue(cl.DeviceId, out var name)
                ? name
                : "Windows app";
            items.Add((cl.Action, cl.Status, devLabel, dt));
        }

        var shown = items.Take(12).ToList();
        AuditEmptyText.Visibility = shown.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < shown.Count; i++)
        {
            if (i > 0)
            {
                AuditContainer.Children.Add(new Border
                {
                    Height = 1,
                    Margin = new Thickness(22, 0, 22, 0),
                    Background = ThemeResourceHelper.GetBrush(this, "DividerLineBrush")
                });
            }

            var item = shown[i];
            var row = new Grid
            {
                Padding = new Thickness(22, 13, 22, 13),
                ColumnSpacing = 12
            };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var left = new StackPanel { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
            left.Children.Add(new TextBlock
            {
                Text = FormatActionTitle(item.Action),
                FontWeight = Microsoft.UI.Text.FontWeights.Medium,
                FontSize = 14,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });
            left.Children.Add(new TextBlock
            {
                Text = $"From {item.Source} · {item.Time:HH:mm}",
                FontSize = 12.5,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });

            bool ok = string.Equals(item.Status, "success", StringComparison.OrdinalIgnoreCase)
                || string.Equals(item.Status, "done", StringComparison.OrdinalIgnoreCase)
                || string.Equals(item.Status, "completed", StringComparison.OrdinalIgnoreCase);

            var badge = new Border
            {
                CornerRadius = new CornerRadius(12),
                Padding = new Thickness(12, 5, 12, 5),
                VerticalAlignment = VerticalAlignment.Center,
                Background = ThemeResourceHelper.GetBrush(this, ok ? "CardSubtleBrush" : "ErrorSoftSurfaceBrush"),
                Child = new TextBlock
                {
                    Text = ok ? "✓ Done" : item.Status,
                    FontSize = 12,
                    FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                    Foreground = ThemeResourceHelper.GetBrush(this, ok ? "TextPrimaryBrush" : "StatusErrorBrush")
                }
            };

            Grid.SetColumn(left, 0);
            Grid.SetColumn(badge, 1);
            row.Children.Add(left);
            row.Children.Add(badge);
            AuditContainer.Children.Add(row);
        }
    }

    private async void AddDevice_Click(object sender, RoutedEventArgs e)
    {
        var text = new TextBlock
        {
            Text = "To link another PC, install AIVA on that Windows computer and sign in with the same email account. It will appear here automatically.\n\nTo refresh this PC's connection right now, click Reconnect.",
            TextWrapping = TextWrapping.Wrap,
            FontSize = 13.5
        };
        var dlg = new ContentDialog
        {
            Title = "Add or Reconnect Device",
            Content = text,
            PrimaryButtonText = "Reconnect This PC",
            CloseButtonText = "Close",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
        {
            _agent?.Start();
            await RefreshAsync();
        }
    }

    private async Task PromptRenameAsync(DeviceDto dev)
    {
        if (_api == null) return;
        var box = new TextBox
        {
            Text = dev.Name,
            PlaceholderText = "Device name",
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };
        var dlg = new ContentDialog
        {
            Title = "Rename Device",
            Content = box,
            PrimaryButtonText = "Save",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary && !string.IsNullOrWhiteSpace(box.Text))
        {
            await _api.RenameDeviceAsync(dev.Id, box.Text.Trim());
            await RefreshAsync();
        }
    }

    private async Task ConfirmRevokeAsync(DeviceDto dev)
    {
        if (_api == null) return;
        var dlg = new ContentDialog
        {
            Title = "Revoke Device?",
            Content = $"Disconnect and revoke '{dev.Name}'? It will need to sign in again to reconnect.",
            PrimaryButtonText = "Revoke",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary)
        {
            await _api.DeleteDeviceAsync(dev.Id);
            await RefreshAsync();
        }
    }

    private async void Refresh_Click(object sender, RoutedEventArgs e) => await RefreshAsync();

    private static string FormatPlatform(string platform) => (platform ?? "windows").Trim().ToLowerInvariant() switch
    {
        "android" => "Android",
        "windows" => "Windows",
        _ => platform ?? "Device"
    };

    private static string FormatActionTitle(string action) => (action ?? "").Trim().ToLowerInvariant() switch
    {
        "lock_screen" => "Lock",
        "screenshot" => "Screenshot",
        "sleep" => "Sleep",
        "restart" => "Restart",
        "shutdown" => "Shut down",
        "open_app" => "Open App",
        "open_url" => "Open URL",
        "volume_set" => "Set Volume",
        "volume_mute" => "Toggle Mute",
        _ => string.IsNullOrWhiteSpace(action) ? "Command" : action.Replace('_', ' ')
    };

    private static string FormatRelativeTime(double epochSec)
    {
        var dt = DateTimeOffset.FromUnixTimeSeconds((long)epochSec).ToLocalTime();
        var days = (DateTimeOffset.Now.Date - dt.Date).Days;
        return days switch
        {
            0 => "today",
            1 => "yesterday",
            _ => dt.ToString("MMM d")
        };
    }
}
