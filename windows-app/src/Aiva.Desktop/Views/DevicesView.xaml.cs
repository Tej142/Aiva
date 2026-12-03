using Aiva.Core.Models;
using Aiva.Core.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace Aiva.Desktop.Views;

public sealed partial class DevicesView : UserControl
{
    private IAivaApiClient? _api;
    private IConfigStore? _configStore;
    private DeviceWebSocketAgent? _agent;
    private string _currentDeviceId = "";

    public event EventHandler<string>? SummaryUpdated;

    public DevicesView()
    {
        InitializeComponent();
    }

    public void Initialize(IAivaApiClient api, IConfigStore configStore, DeviceWebSocketAgent agent)
    {
        _api = api;
        _configStore = configStore;
        _agent = agent;

        LivePcNameText.Text = Environment.MachineName;
        _agent.StatusChanged += (_, args) => DispatcherQueue.TryEnqueue(() => UpdateLiveBanner(args.State, args.Message));
        _agent.ActivityRecorded += (_, _) => DispatcherQueue.TryEnqueue(() => _ = RefreshAsync());
        UpdateLiveBanner(_agent.State, "Ready");
    }

    public void UpdateLiveBanner(DeviceConnectionState state, string detail)
    {
        bool online = state == DeviceConnectionState.Connected;
        LiveWordText.Text = state switch
        {
            DeviceConnectionState.Connected => "Online",
            DeviceConnectionState.Connecting => "Connecting",
            DeviceConnectionState.Reconnecting => "Reconnecting",
            DeviceConnectionState.VerificationRequired => "Verify Phone",
            _ => "Offline"
        };
        LiveDot.Fill = (Brush)Application.Current.Resources[online ? "StatusOnlineBrush" : "StatusOfflineBrush"];
        LiveStatusDetailText.Text = detail;
    }

    public async Task RefreshAsync()
    {
        if (_api == null || _configStore == null) return;
        _currentDeviceId = _configStore.Load().DeviceId;

        var devRes = await _api.GetDevicesAsync();
        if (devRes.Ok && devRes.Data != null)
        {
            RenderDevices(devRes.Data);
            int onlineCount = devRes.Data.Count(d => d.IsOnline || d.Status == "online");
            SummaryUpdated?.Invoke(this, $"{devRes.Data.Count} device(s) · {onlineCount} online");
        }

        var auditRes = await _api.GetAuditLogsAsync(30);
        RenderAuditLogs(auditRes.Ok ? auditRes.Data ?? [] : []);
    }

    private void RenderDevices(List<DeviceDto> devices)
    {
        DevicesContainer.Children.Clear();
        DevicesEmptyText.Visibility = devices.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        foreach (var dev in devices)
        {
            bool isThis = !string.IsNullOrEmpty(_currentDeviceId) && dev.Id == _currentDeviceId;
            bool isOnline = dev.IsOnline || string.Equals(dev.Status, "online", StringComparison.OrdinalIgnoreCase);

            var card = new Border
            {
                Background = (Brush)Application.Current.Resources["CardBackgroundBrush"],
                BorderBrush = (Brush)Application.Current.Resources["BorderSubtleBrush"],
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(14),
                Padding = new Thickness(16, 12, 16, 12)
            };

            var grid = new Grid { ColumnSpacing = 12 };
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var info = new StackPanel { Spacing = 2 };
            var title = dev.Name + (isThis ? " (This Device)" : "");
            info.Children.Add(new TextBlock
            {
                Text = title,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 14,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"]
            });
            info.Children.Add(new TextBlock
            {
                Text = $"{dev.Platform} · v{dev.AppVersion}",
                FontSize = 12,
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"]
            });
            Grid.SetColumn(info, 0);
            grid.Children.Add(info);

            var statusPill = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6, VerticalAlignment = VerticalAlignment.Center };
            statusPill.Children.Add(new Microsoft.UI.Xaml.Shapes.Ellipse
            {
                Width = 8,
                Height = 8,
                Fill = (Brush)Application.Current.Resources[isOnline ? "StatusOnlineBrush" : "StatusOfflineBrush"]
            });
            statusPill.Children.Add(new TextBlock
            {
                Text = isOnline ? "Online" : "Offline",
                FontSize = 12.5,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"]
            });
            Grid.SetColumn(statusPill, 1);
            grid.Children.Add(statusPill);

            var renameBtn = new Button
            {
                Content = "Rename",
                Style = (Style)Application.Current.Resources["SubtlePillButtonStyle"],
                MinHeight = 34,
                Padding = new Thickness(12, 4, 12, 4)
            };
            renameBtn.Click += async (_, _) => await PromptRenameAsync(dev);
            Grid.SetColumn(renameBtn, 2);
            grid.Children.Add(renameBtn);

            var revokeBtn = new Button
            {
                Content = "Revoke",
                Style = (Style)Application.Current.Resources["SubtlePillButtonStyle"],
                MinHeight = 34,
                Padding = new Thickness(12, 4, 12, 4)
            };
            revokeBtn.Click += async (_, _) => await ConfirmRevokeAsync(dev);
            Grid.SetColumn(revokeBtn, 3);
            grid.Children.Add(revokeBtn);

            card.Child = grid;
            DevicesContainer.Children.Add(card);
        }
    }

    private void RenderAuditLogs(List<AuditLogEntry> cloudLogs)
    {
        AuditContainer.Children.Clear();
        var items = new List<(string Action, string Status, string Detail, DateTimeOffset Time)>();

        if (_agent != null)
        {
            foreach (var loc in _agent.RecentActivity.Take(20))
            {
                items.Add((loc.Action, loc.Status, $"{loc.Message} ({loc.LatencyMs}ms)", loc.Timestamp));
            }
        }

        foreach (var cl in cloudLogs.Take(25))
        {
            var dt = DateTimeOffset.FromUnixTimeSeconds((long)cl.CreatedAt).ToLocalTime();
            items.Add((cl.Action, cl.Status, cl.ParamsJson, dt));
        }

        AuditEmptyText.Visibility = items.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        foreach (var item in items.Take(30))
        {
            var row = new Border
            {
                Background = (Brush)Application.Current.Resources["CardBackgroundBrush"],
                BorderBrush = (Brush)Application.Current.Resources["BorderSubtleBrush"],
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(12),
                Padding = new Thickness(14, 10, 14, 10)
            };
            var g = new Grid { ColumnSpacing = 12 };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(150) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var actBlock = new TextBlock
            {
                Text = item.Action,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 13,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"]
            };
            var detailBlock = new TextBlock
            {
                Text = item.Detail,
                FontSize = 12,
                TextTrimming = TextTrimming.CharacterEllipsis,
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"]
            };
            var metaBlock = new TextBlock
            {
                Text = $"{item.Status} · {item.Time:t}",
                FontSize = 12,
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"]
            };

            Grid.SetColumn(actBlock, 0);
            Grid.SetColumn(detailBlock, 1);
            Grid.SetColumn(metaBlock, 2);
            g.Children.Add(actBlock);
            g.Children.Add(detailBlock);
            g.Children.Add(metaBlock);
            row.Child = g;
            AuditContainer.Children.Add(row);
        }
    }

    private async Task PromptRenameAsync(DeviceDto dev)
    {
        if (_api == null) return;
        var box = new TextBox { Text = dev.Name, PlaceholderText = "Device name" };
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

    private void Reconnect_Click(object sender, RoutedEventArgs e) => _agent?.Start();
    private async void Refresh_Click(object sender, RoutedEventArgs e) => await RefreshAsync();
}
