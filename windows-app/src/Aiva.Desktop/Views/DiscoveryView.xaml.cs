using Aiva.Core.Models;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.System;

namespace Aiva.Desktop.Views;

public sealed partial class DiscoveryView : UserControl
{
    private IAivaApiClient? _api;
    private DiscoveryStatusDto? _status;
    private List<DiscoveryItemDto> _pendingItems = [];
    private List<DiscoveryItemDto> _approvedItems = [];
    private List<DiscoveryTopicDto> _topics = [];
    private List<DiscoveryRunDto> _runs = [];
    private string _activeTab = "pending";
    private bool _suppressEvents;
    private bool _isLoading;

    public DiscoveryView()
    {
        InitializeComponent();
        ActualThemeChanged += (_, _) => RenderAll();
        UpdateTabVisuals();
    }

    public void Initialize(IAivaApiClient api)
    {
        _api = api;
    }

    public async Task RefreshAsync()
    {
        if (_api == null || _isLoading) return;
        _isLoading = true;
        SetLoading(true, "Syncing Discovery workspace...");
        ClearError();

        try
        {
            var statusTask = _api.GetDiscoveryStatusAsync();
            var pendingTask = _api.GetDiscoveryItemsAsync(status: "pending");
            var approvedTask = _api.GetDiscoveryItemsAsync(status: "approved", query: ApprovedSearchBox.Text);
            var topicsTask = _api.GetDiscoveryTopicsAsync();
            var runsTask = _api.GetDiscoveryRunsAsync(30);

            await Task.WhenAll(statusTask, pendingTask, approvedTask, topicsTask, runsTask);

            if (!statusTask.Result.Ok)
            {
                ShowError(statusTask.Result.ErrorMessage);
                return;
            }

            _status = statusTask.Result.Data;
            if (pendingTask.Result.Ok && pendingTask.Result.Data != null)
                _pendingItems = pendingTask.Result.Data;
            if (approvedTask.Result.Ok && approvedTask.Result.Data != null)
                _approvedItems = approvedTask.Result.Data;
            if (topicsTask.Result.Ok && topicsTask.Result.Data != null)
                _topics = topicsTask.Result.Data;
            if (runsTask.Result.Ok && runsTask.Result.Data != null)
                _runs = runsTask.Result.Data;

            RenderAll();
        }
        catch (Exception ex)
        {
            ShowError($"Failed to load Discovery data: {ex.Message}");
        }
        finally
        {
            _isLoading = false;
            SetLoading(false, "");
        }
    }

    private void SetLoading(bool visible, string message)
    {
        LoadingBanner.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        LoadingRing.IsActive = visible;
        if (!string.IsNullOrWhiteSpace(message)) LoadingText.Text = message;
    }

    private void ShowError(string message)
    {
        ErrorBannerText.Text = string.IsNullOrWhiteSpace(message) ? "Discovery request failed." : message;
        ErrorBanner.Visibility = Visibility.Visible;
    }

    private void ClearError()
    {
        ErrorBanner.Visibility = Visibility.Collapsed;
    }

    private void RenderAll()
    {
        RenderStatusCard();
        UpdateTabVisuals();
        RenderPending();
        RenderApproved();
        RenderTopics();
        RenderRuns();
    }

    private void RenderStatusCard()
    {
        var st = _status;
        if (st == null) return;

        _suppressEvents = true;
        try
        {
            MasterToggleSwitch.IsOn = st.Enabled;
            MasterToggleLabel.Text = st.Enabled ? "Discovery On" : "Discovery Off";
        }
        finally
        {
            _suppressEvents = false;
        }

        StatusBadge.Background = ThemeResourceHelper.GetBrush(this, st.Enabled ? "OnlineSoftSurfaceBrush" : "PlaceholderBgBrush");
        StatusBadgeText.Foreground = ThemeResourceHelper.GetBrush(this, st.Enabled ? "StatusOnlineBrush" : "TextSecondaryBrush");
        StatusBadgeText.Text = st.WorkerRunning ? "Running" : (st.Enabled ? "Active" : "Paused");
        CircuitBadge.Visibility = st.CircuitOpen ? Visibility.Visible : Visibility.Collapsed;

        SavedTodayValueText.Text = st.ItemsSavedToday.ToString();
        PendingSummaryText.Text = st.Counts.Pending.ToString();
        ApprovedSummaryText.Text = st.Counts.Approved.ToString();

        TabPendingBtn.Content = $"Pending ({_pendingItems.Count})";
        TabApprovedBtn.Content = $"Approved ({_approvedItems.Count})";

        if (st.LastRun != null)
        {
            var dt = DateTimeOffset.FromUnixTimeSeconds((long)st.LastRun.StartedAt).ToLocalTime();
            var errSuffix = string.IsNullOrWhiteSpace(st.LastRun.Error) ? "" : $" · {st.LastRun.Error}";
            LastRunSummaryText.Text = $"Last run: {dt:MMM d, HH:mm} ({st.LastRun.Status}, +{st.LastRun.ItemsSaved} saved){errSuffix}";
        }
        else
        {
            LastRunSummaryText.Text = "Last run: Never";
        }

        QuotaSearchesText.Text = $"{st.Quotas.SearchesUsed} / {st.Quotas.SearchesLimit}";
        QuotaPagesText.Text = $"{st.Quotas.PagesUsed} / {st.Quotas.PagesLimit}";
        QuotaLlmText.Text = $"{st.Quotas.LlmCallsUsed} / {st.Quotas.LlmCallsLimit}";
        QuotaStorageText.Text = $"{st.Quotas.StorageMb:0.##} MB / {st.Quotas.StorageLimitMb} MB";

        UpdateMeterWidths();
    }

    private void UpdateMeterWidths()
    {
        if (_status == null) return;
        var q = _status.Quotas;
        ApplyMeter(SearchesTrack, SearchesFill, q.SearchesUsed, q.SearchesLimit);
        ApplyMeter(PagesTrack, PagesFill, q.PagesUsed, q.PagesLimit);
        ApplyMeter(LlmTrack, LlmFill, q.LlmCallsUsed, q.LlmCallsLimit);
        ApplyMeter(StorageTrack, StorageFill, q.StorageMb, q.StorageLimitMb);

        static void ApplyMeter(Border track, Border fill, double used, double limit)
        {
            double w = track.ActualWidth;
            if (w <= 0 || limit <= 0)
            {
                fill.Width = 0;
                return;
            }
            double ratio = Math.Clamp(used / limit, 0.0, 1.0);
            fill.Width = used > 0 ? Math.Max(6.0, w * ratio) : 0.0;
        }
    }

    private void MeterTrack_SizeChanged(object sender, SizeChangedEventArgs e) => UpdateMeterWidths();

    private void UpdateTabVisuals()
    {
        var activeBg = ThemeResourceHelper.GetBrush(this, "AccentBrownBrush");
        var activeFg = ThemeResourceHelper.GetBrush(this, "AccentForegroundBrush");
        var inactiveBg = new SolidColorBrush(Colors.Transparent);
        var inactiveFg = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush");

        StyleTab(TabPendingBtn, _activeTab == "pending");
        StyleTab(TabApprovedBtn, _activeTab == "approved");
        StyleTab(TabTopicsBtn, _activeTab == "topics");
        StyleTab(TabRunsBtn, _activeTab == "runs");

        PendingTabCard.Visibility = _activeTab == "pending" ? Visibility.Visible : Visibility.Collapsed;
        ApprovedTabCard.Visibility = _activeTab == "approved" ? Visibility.Visible : Visibility.Collapsed;
        TopicsTabCard.Visibility = _activeTab == "topics" ? Visibility.Visible : Visibility.Collapsed;
        RunsTabCard.Visibility = _activeTab == "runs" ? Visibility.Visible : Visibility.Collapsed;

        void StyleTab(Button btn, bool active)
        {
            btn.Background = active ? activeBg : inactiveBg;
            btn.Foreground = active ? activeFg : inactiveFg;
        }
    }

    private Border MakeKindBadge(string text, bool highlightRose = false)
    {
        return new Border
        {
            Padding = new Thickness(9, 3, 9, 3),
            CornerRadius = new CornerRadius(10),
            Background = ThemeResourceHelper.GetBrush(this, highlightRose ? "CoralSoftSurfaceBrush" : "CardSubtleBrush"),
            Child = new TextBlock
            {
                Text = text,
                FontSize = 11.5,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                Foreground = ThemeResourceHelper.GetBrush(this, highlightRose ? "CoralSoftForegroundBrush" : "TextSecondaryBrush")
            }
        };
    }

    private Button MakeSourceLinkButton(DiscoveryItemDto item)
    {
        var linkText = string.IsNullOrWhiteSpace(item.SourceDomain) ? item.SourceUrl : item.SourceDomain;
        var btn = new Button
        {
            Style = (Style)Application.Current.Resources["GhostPillButtonStyle"],
            Height = 26,
            Padding = new Thickness(8, 0, 8, 0),
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 5,
                Children =
                {
                    new FontIcon
                    {
                        Glyph = "\uE71B",
                        FontSize = 11,
                        Foreground = ThemeResourceHelper.GetBrush(this, "CoralSoftForegroundBrush")
                    },
                    new TextBlock
                    {
                        Text = linkText,
                        FontSize = 12,
                        Foreground = ThemeResourceHelper.GetBrush(this, "CoralSoftForegroundBrush")
                    }
                }
            }
        };
        ToolTipService.SetToolTip(btn, item.SourceUrl);
        btn.Click += async (_, _) =>
        {
            if (Uri.TryCreate(item.SourceUrl, UriKind.Absolute, out var uri) &&
                (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps))
            {
                await Launcher.LaunchUriAsync(uri);
            }
        };
        return btn;
    }

    private void AddDividerIfNeeded(StackPanel host, int index)
    {
        if (index <= 0) return;
        host.Children.Add(new Border
        {
            Height = 1,
            Margin = new Thickness(22, 0, 22, 0),
            Background = ThemeResourceHelper.GetBrush(this, "DividerLineBrush")
        });
    }

    private void RenderPending()
    {
        PendingListPanel.Children.Clear();
        PendingEmptyText.Visibility = _pendingItems.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < _pendingItems.Count; i++)
        {
            AddDividerIfNeeded(PendingListPanel, i);
            var item = _pendingItems[i];
            var row = new Grid { Padding = new Thickness(22, 16, 22, 16), ColumnSpacing = 14 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var left = new StackPanel { Spacing = 6 };
            var chips = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            chips.Children.Add(MakeKindBadge(item.Kind, highlightRose: item.Kind is "response_guideline" or "interaction_pattern"));
            chips.Children.Add(MakeKindBadge($"Conf: {item.Confidence:0.00}"));
            chips.Children.Add(MakeSourceLinkButton(item));
            left.Children.Add(chips);

            left.Children.Add(new TextBlock
            {
                Text = item.Title,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 14.5,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });
            left.Children.Add(new TextBlock
            {
                Text = item.Summary,
                FontSize = 13,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });
            if (!string.IsNullOrWhiteSpace(item.Rule))
            {
                left.Children.Add(new TextBlock
                {
                    Text = $"Rule: {item.Rule}",
                    FontSize = 12.5,
                    FontWeight = Microsoft.UI.Text.FontWeights.Medium,
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = ThemeResourceHelper.GetBrush(this, "AccentBrownBrush")
                });
            }

            var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, VerticalAlignment = VerticalAlignment.Center };
            var approveBtn = new Button
            {
                Style = (Style)Application.Current.Resources["PrimaryPillButtonStyle"],
                Height = 34,
                Padding = new Thickness(14, 0, 14, 0),
                Content = "Approve"
            };
            approveBtn.Click += async (_, _) => await PatchAndRefreshAsync(item.Id, action: "approve");

            var rejectBtn = new Button
            {
                Style = (Style)Application.Current.Resources["CompactPillButtonStyle"],
                Content = "Reject"
            };
            rejectBtn.Click += async (_, _) => await PatchAndRefreshAsync(item.Id, action: "reject");

            actions.Children.Add(approveBtn);
            actions.Children.Add(rejectBtn);

            Grid.SetColumn(left, 0);
            Grid.SetColumn(actions, 1);
            row.Children.Add(left);
            row.Children.Add(actions);
            PendingListPanel.Children.Add(row);
        }
    }

    private void RenderApproved()
    {
        ApprovedListPanel.Children.Clear();
        ApprovedEmptyText.Visibility = _approvedItems.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < _approvedItems.Count; i++)
        {
            AddDividerIfNeeded(ApprovedListPanel, i);
            var item = _approvedItems[i];
            var row = new Grid { Padding = new Thickness(22, 16, 22, 16), ColumnSpacing = 14 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var left = new StackPanel { Spacing = 6 };
            var chips = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            if (item.Pinned) chips.Children.Add(MakeKindBadge("Pinned", highlightRose: true));
            chips.Children.Add(MakeKindBadge(item.Kind));
            chips.Children.Add(MakeKindBadge($"Used {item.UseCount}x"));
            chips.Children.Add(MakeSourceLinkButton(item));
            left.Children.Add(chips);

            left.Children.Add(new TextBlock
            {
                Text = item.Title,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 14.5,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });
            left.Children.Add(new TextBlock
            {
                Text = item.Summary,
                FontSize = 13,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });
            if (!string.IsNullOrWhiteSpace(item.Rule))
            {
                left.Children.Add(new TextBlock
                {
                    Text = $"Rule: {item.Rule}",
                    FontSize = 12.5,
                    FontWeight = Microsoft.UI.Text.FontWeights.Medium,
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = ThemeResourceHelper.GetBrush(this, "AccentBrownBrush")
                });
            }

            var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, VerticalAlignment = VerticalAlignment.Center };
            var pinBtn = new Button
            {
                Style = (Style)Application.Current.Resources["CompactPillButtonStyle"],
                Content = item.Pinned ? "Unpin" : "Pin"
            };
            pinBtn.Click += async (_, _) => await PatchAndRefreshAsync(item.Id, action: item.Pinned ? "unpin" : "pin");

            var delBtn = new Button
            {
                Style = (Style)Application.Current.Resources["GhostPillButtonStyle"],
                Padding = new Thickness(8, 0, 8, 0),
                Content = new FontIcon
                {
                    Glyph = "\uE74D",
                    FontSize = 13,
                    Foreground = ThemeResourceHelper.GetBrush(this, "TextMutedBrush")
                }
            };
            ToolTipService.SetToolTip(delBtn, "Delete note");
            delBtn.Click += async (_, _) =>
            {
                if (_api == null) return;
                var res = await _api.DeleteDiscoveryItemAsync(item.Id);
                if (!res.Ok) ShowError(res.ErrorMessage);
                await RefreshAsync();
            };

            actions.Children.Add(pinBtn);
            actions.Children.Add(delBtn);

            Grid.SetColumn(left, 0);
            Grid.SetColumn(actions, 1);
            row.Children.Add(left);
            row.Children.Add(actions);
            ApprovedListPanel.Children.Add(row);
        }
    }

    private void RenderTopics()
    {
        TopicsListPanel.Children.Clear();
        TopicsEmptyText.Visibility = _topics.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < _topics.Count; i++)
        {
            AddDividerIfNeeded(TopicsListPanel, i);
            var topic = _topics[i];
            var row = new Grid { Padding = new Thickness(22, 13, 22, 13), ColumnSpacing = 12 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var left = new StackPanel { Spacing = 4 };
            left.Children.Add(new TextBlock
            {
                Text = topic.Topic,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 14,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });
            var lastRun = topic.LastRunAt.HasValue && topic.LastRunAt.Value > 0
                ? DateTimeOffset.FromUnixTimeSeconds((long)topic.LastRunAt.Value).ToLocalTime().ToString("MMM d, HH:mm")
                : "Not run yet";
            var meta = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            meta.Children.Add(MakeKindBadge(topic.Origin, highlightRose: topic.Origin == "usage_gap"));
            meta.Children.Add(new TextBlock
            {
                Text = $"Priority {topic.Priority} · {lastRun}",
                FontSize = 12,
                VerticalAlignment = VerticalAlignment.Center,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });
            left.Children.Add(meta);

            var delBtn = new Button
            {
                Style = (Style)Application.Current.Resources["GhostPillButtonStyle"],
                Padding = new Thickness(8, 0, 8, 0),
                Content = new FontIcon
                {
                    Glyph = "\uE74D",
                    FontSize = 13,
                    Foreground = ThemeResourceHelper.GetBrush(this, "TextMutedBrush")
                }
            };
            ToolTipService.SetToolTip(delBtn, "Remove topic");
            delBtn.Click += async (_, _) =>
            {
                if (_api == null) return;
                var res = await _api.DeleteDiscoveryTopicAsync(topic.Id);
                if (!res.Ok) ShowError(res.ErrorMessage);
                await RefreshAsync();
            };

            Grid.SetColumn(left, 0);
            Grid.SetColumn(delBtn, 1);
            row.Children.Add(left);
            row.Children.Add(delBtn);
            TopicsListPanel.Children.Add(row);
        }
    }

    private void RenderRuns()
    {
        RunsListPanel.Children.Clear();
        RunsEmptyText.Visibility = _runs.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < _runs.Count; i++)
        {
            AddDividerIfNeeded(RunsListPanel, i);
            var run = _runs[i];
            var row = new Grid { Padding = new Thickness(22, 13, 22, 13), ColumnSpacing = 12 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var dt = run.StartedAt > 0
                ? DateTimeOffset.FromUnixTimeSeconds((long)run.StartedAt).ToLocalTime().ToString("MMM d, HH:mm:ss")
                : "";
            var left = new StackPanel { Spacing = 3 };
            left.Children.Add(new TextBlock
            {
                Text = $"{dt} · Searches {run.Searches} · Pages {run.Pages} · LLM {run.LlmCalls} · Saved +{run.ItemsSaved}",
                FontSize = 13.5,
                FontWeight = Microsoft.UI.Text.FontWeights.Medium,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });
            if (!string.IsNullOrWhiteSpace(run.Error))
            {
                left.Children.Add(new TextBlock
                {
                    Text = run.Error,
                    FontSize = 12,
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = ThemeResourceHelper.GetBrush(this, "StatusErrorBrush")
                });
            }

            var badge = MakeKindBadge(run.Status, highlightRose: run.Status is "failed" or "stopped");
            Grid.SetColumn(left, 0);
            Grid.SetColumn(badge, 1);
            row.Children.Add(left);
            row.Children.Add(badge);
            RunsListPanel.Children.Add(row);
        }
    }

    private async Task PatchAndRefreshAsync(string itemId, string action)
    {
        if (_api == null) return;
        ClearError();
        var res = await _api.PatchDiscoveryItemAsync(itemId, action: action);
        if (!res.Ok)
        {
            ShowError(res.ErrorMessage);
            return;
        }
        await RefreshAsync();
    }

    private async void MasterToggleSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        if (_suppressEvents || _api == null) return;
        bool target = MasterToggleSwitch.IsOn;
        MasterToggleLabel.Text = target ? "Discovery On" : "Discovery Off";
        ClearError();
        var res = await _api.ToggleDiscoveryAsync(target);
        if (!res.Ok)
        {
            ShowError(res.ErrorMessage);
        }
        await RefreshAsync();
    }

    private async void RefreshBtn_Click(object sender, RoutedEventArgs e) => await RefreshAsync();

    private async void RunNowBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;
        ClearError();
        RunNowBtn.IsEnabled = false;
        RunNowBtnText.Text = "Running...";
        SetLoading(true, "Running Discovery pass...");
        try
        {
            var res = await _api.RunDiscoveryNowAsync();
            if (!res.Ok)
            {
                ShowError(res.ErrorMessage);
            }
        }
        finally
        {
            RunNowBtn.IsEnabled = true;
            RunNowBtnText.Text = "Run now";
            SetLoading(false, "");
        }
        await RefreshAsync();
    }

    private void TabButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn && btn.Tag is string tab)
        {
            _activeTab = tab;
            UpdateTabVisuals();
        }
    }

    private async void ApprovedSearchBtn_Click(object sender, RoutedEventArgs e) => await RefreshApprovedOnlyAsync();

    private async void ApprovedSearchBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) await RefreshApprovedOnlyAsync();
    }

    private async Task RefreshApprovedOnlyAsync()
    {
        if (_api == null) return;
        SetLoading(true, "Searching approved notes...");
        try
        {
            var res = await _api.GetDiscoveryItemsAsync(status: "approved", query: ApprovedSearchBox.Text);
            if (!res.Ok)
            {
                ShowError(res.ErrorMessage);
                return;
            }
            _approvedItems = res.Data ?? [];
            RenderApproved();
            TabApprovedBtn.Content = $"Approved ({_approvedItems.Count})";
        }
        finally
        {
            SetLoading(false, "");
        }
    }

    private async void AddTopicBtn_Click(object sender, RoutedEventArgs e) => await AddTopicAsync();

    private async void AddTopicBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) await AddTopicAsync();
    }

    private async Task AddTopicAsync()
    {
        if (_api == null) return;
        var text = (AddTopicBox.Text ?? "").Trim();
        if (string.IsNullOrWhiteSpace(text)) return;
        ClearError();
        var res = await _api.AddDiscoveryTopicAsync(text);
        if (!res.Ok)
        {
            ShowError(res.ErrorMessage);
            return;
        }
        AddTopicBox.Text = "";
        await RefreshAsync();
    }
}
