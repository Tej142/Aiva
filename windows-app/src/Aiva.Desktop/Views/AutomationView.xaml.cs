using Aiva.Core.Models;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace Aiva.Desktop.Views;

public sealed partial class AutomationView : UserControl
{
    private IAivaApiClient? _api;
    private List<ReminderDto> _reminders = [];

    public AutomationView()
    {
        InitializeComponent();
        ActualThemeChanged += (_, _) => RenderAutomations();
    }

    public void Initialize(IAivaApiClient api)
    {
        _api = api;
    }

    public async Task RefreshAsync()
    {
        if (_api == null) return;
        var res = await _api.GetRemindersAsync();
        if (res.Ok && res.Data != null)
        {
            _reminders = res.Data
                .Where(r => !string.Equals(r.Status, "cancelled", StringComparison.OrdinalIgnoreCase))
                .OrderBy(r => r.DueAt)
                .ToList();
        }
        RenderAutomations();
    }

    private void RenderAutomations()
    {
        AutomationsListPanel.Children.Clear();
        AutomationsEmptyText.Visibility = _reminders.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < _reminders.Count; i++)
        {
            if (i > 0)
            {
                AutomationsListPanel.Children.Add(new Border
                {
                    Height = 1,
                    Margin = new Thickness(22, 0, 22, 0),
                    Background = ThemeResourceHelper.GetBrush(this, "DividerLineBrush")
                });
            }

            var rem = _reminders[i];
            var row = new Grid
            {
                Padding = new Thickness(22, 14, 22, 14),
                ColumnSpacing = 12
            };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var textStack = new StackPanel { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
            textStack.Children.Add(new TextBlock
            {
                Text = rem.Text,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                FontSize = 14.5,
                TextWrapping = TextWrapping.Wrap,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });

            var due = rem.DueAt > 0
                ? DateTimeOffset.FromUnixTimeSeconds((long)rem.DueAt).ToLocalTime()
                : DateTimeOffset.Now;
            var recLabel = string.IsNullOrWhiteSpace(rem.Recurrence) ? "Once" : FormatRecurrence(rem.Recurrence);
            textStack.Children.Add(new TextBlock
            {
                Text = $"{recLabel} · {due:MMM d, HH:mm} · {rem.Status}",
                FontSize = 12.5,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });

            var toggle = new ToggleSwitch
            {
                Style = (Style)Application.Current.Resources["AivaPillToggleSwitchStyle"],
                IsOn = string.Equals(rem.Status, "pending", StringComparison.OrdinalIgnoreCase)
            };
            toggle.Toggled += async (_, _) =>
            {
                if (_api == null) return;
                var nextStatus = toggle.IsOn ? "pending" : "paused";
                await _api.UpdateReminderAsync(rem.Id, status: nextStatus);
                rem.Status = nextStatus;
            };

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
            ToolTipService.SetToolTip(delBtn, "Remove automation");
            delBtn.Click += async (_, _) =>
            {
                if (_api == null) return;
                await _api.DeleteReminderAsync(rem.Id);
                await RefreshAsync();
            };

            Grid.SetColumn(textStack, 0);
            Grid.SetColumn(delBtn, 1);
            Grid.SetColumn(toggle, 2);
            row.Children.Add(textStack);
            row.Children.Add(delBtn);
            row.Children.Add(toggle);
            AutomationsListPanel.Children.Add(row);
        }
    }

    private async void NewAutomation_Click(object sender, RoutedEventArgs e)
    {
        if (_api == null) return;

        var titleBox = new TextBox
        {
            PlaceholderText = "What should AIVA do or remind? (e.g. Open my project plan)",
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };

        var scheduleCombo = new ComboBox
        {
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Height = 40,
            CornerRadius = new CornerRadius(12),
            SelectedIndex = 0
        };
        scheduleCombo.Items.Add(new ComboBoxItem { Content = "In 15 minutes (Once)", Tag = "15m" });
        scheduleCombo.Items.Add(new ComboBoxItem { Content = "In 1 hour (Once)", Tag = "1h" });
        scheduleCombo.Items.Add(new ComboBoxItem { Content = "Daily at 08:00", Tag = "daily_0800" });
        scheduleCombo.Items.Add(new ComboBoxItem { Content = "Weekdays at 08:00", Tag = "weekdays_0800" });
        scheduleCombo.Items.Add(new ComboBoxItem { Content = "Every night at 23:00", Tag = "daily_2300" });

        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(titleBox);
        panel.Children.Add(scheduleCombo);

        var dlg = new ContentDialog
        {
            Title = "New Automation",
            Content = panel,
            PrimaryButtonText = "Create",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        if (await dlg.ShowAsync() == ContentDialogResult.Primary && !string.IsNullOrWhiteSpace(titleBox.Text))
        {
            var tag = (scheduleCombo.SelectedItem as ComboBoxItem)?.Tag as string ?? "15m";
            var (dueAt, recurrence) = ComputeDueAndRecurrence(tag);
            await _api.CreateReminderAsync(titleBox.Text.Trim(), dueAt, recurrence);
            await RefreshAsync();
        }
    }

    private static (double DueAtEpoch, string? Recurrence) ComputeDueAndRecurrence(string tag)
    {
        var now = DateTimeOffset.Now;
        return tag switch
        {
            "1h" => (now.AddHours(1).ToUnixTimeSeconds(), null),
            "daily_0800" => (NextTimeOfDay(now, 8, 0).ToUnixTimeSeconds(), "daily"),
            "weekdays_0800" => (NextWeekdayTime(now, 8, 0).ToUnixTimeSeconds(), "weekdays"),
            "daily_2300" => (NextTimeOfDay(now, 23, 0).ToUnixTimeSeconds(), "daily"),
            _ => (now.AddMinutes(15).ToUnixTimeSeconds(), null)
        };
    }

    private static DateTimeOffset NextTimeOfDay(DateTimeOffset now, int hour, int minute)
    {
        var candidate = new DateTimeOffset(now.Year, now.Month, now.Day, hour, minute, 0, now.Offset);
        return candidate <= now ? candidate.AddDays(1) : candidate;
    }

    private static DateTimeOffset NextWeekdayTime(DateTimeOffset now, int hour, int minute)
    {
        var candidate = NextTimeOfDay(now, hour, minute);
        while (candidate.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday)
        {
            candidate = candidate.AddDays(1);
        }
        return candidate;
    }

    private static string FormatRecurrence(string r) => r.Trim().ToLowerInvariant() switch
    {
        "daily" => "Every day",
        "weekdays" => "Weekdays",
        "weekly" => "Weekly",
        "hourly" => "Hourly",
        _ => r
    };
}
