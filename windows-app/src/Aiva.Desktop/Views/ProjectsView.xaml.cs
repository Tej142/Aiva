using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Services;
using Aiva.Desktop.Helpers;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;

namespace Aiva.Desktop.Views;

public sealed class WorkspaceProjectItem
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N");
    public string Name { get; set; } = "";
    public string Description { get; set; } = "";
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.Now;
}

public sealed partial class ProjectsView : UserControl
{
    private IAivaApiClient? _api;
    private readonly string _projectsFilePath;
    private List<WorkspaceProjectItem> _projects = [];
    private List<HistoryItemDto> _lastHistory = [];

    public event EventHandler<string>? OpenProjectInChatRequested;
    public event EventHandler? OpenChatRequested;

    public ProjectsView()
    {
        InitializeComponent();
        var dir = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Aiva");
        Directory.CreateDirectory(dir);
        _projectsFilePath = System.IO.Path.Combine(dir, "projects.json");
        LoadProjects();
        ActualThemeChanged += (_, _) =>
        {
            RenderProjectCards();
            RenderRecentSessions(_lastHistory);
        };
    }

    public void Initialize(IAivaApiClient api)
    {
        _api = api;
        RenderProjectCards();
    }

    public async Task RefreshAsync()
    {
        RenderProjectCards();
        if (_api == null) return;
        var res = await _api.GetHistoryAsync();
        if (res.Ok && res.Data != null)
        {
            _lastHistory = res.Data;
            RenderRecentSessions(res.Data);
        }
        else
        {
            RenderRecentSessions([]);
        }
    }

    private void LoadProjects()
    {
        try
        {
            if (File.Exists(_projectsFilePath))
            {
                var json = File.ReadAllText(_projectsFilePath);
                _projects = JsonSerializer.Deserialize<List<WorkspaceProjectItem>>(json) ?? [];
            }
        }
        catch
        {
            _projects = [];
        }
    }

    private void SaveProjects()
    {
        try
        {
            var json = JsonSerializer.Serialize(_projects, new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(_projectsFilePath, json);
        }
        catch
        {
            // Ignore local storage errors
        }
    }

    private void RenderProjectCards()
    {
        ProjectsGrid.Children.Clear();
        ProjectsGrid.ColumnDefinitions.Clear();
        ProjectsGrid.RowDefinitions.Clear();

        for (int c = 0; c < 4; c++)
        {
            ProjectsGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        }

        int totalCells = _projects.Count + 1;
        int rows = Math.Max(1, (int)Math.Ceiling(totalCells / 4.0));
        for (int r = 0; r < rows; r++)
        {
            ProjectsGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        }

        int index = 0;
        foreach (var proj in _projects)
        {
            var cardBtn = BuildProjectCard(proj);
            Grid.SetRow(cardBtn, index / 4);
            Grid.SetColumn(cardBtn, index % 4);
            ProjectsGrid.Children.Add(cardBtn);
            index++;
        }

        var addCard = BuildDashedNewProjectCard();
        Grid.SetRow(addCard, index / 4);
        Grid.SetColumn(addCard, index % 4);
        ProjectsGrid.Children.Add(addCard);
    }

    private Button BuildProjectCard(WorkspaceProjectItem proj)
    {
        var btn = new Button
        {
            Style = (Style)Application.Current.Resources["InteractiveCardButtonStyle"],
            Height = 140,
            Padding = new Thickness(18)
        };

        var flyout = new MenuFlyout();
        var openItem = new MenuFlyoutItem { Text = "Open in Chat" };
        openItem.Click += (_, _) => OpenProject(proj);
        var renameItem = new MenuFlyoutItem { Text = "Rename" };
        renameItem.Click += async (_, _) => await PromptRenameProjectAsync(proj);
        var deleteItem = new MenuFlyoutItem { Text = "Delete" };
        deleteItem.Click += (_, _) =>
        {
            _projects.RemoveAll(p => p.Id == proj.Id);
            SaveProjects();
            RenderProjectCards();
        };
        flyout.Items.Add(openItem);
        flyout.Items.Add(renameItem);
        flyout.Items.Add(deleteItem);
        btn.ContextFlyout = flyout;
        btn.Click += (_, _) => OpenProject(proj);

        var stack = new StackPanel { Spacing = 10, VerticalAlignment = VerticalAlignment.Center };

        var iconBox = new Border
        {
            Width = 36,
            Height = 36,
            CornerRadius = new CornerRadius(10),
            Background = ThemeResourceHelper.GetBrush(this, "CardSubtleBrush"),
            HorizontalAlignment = HorizontalAlignment.Left,
            Child = new FontIcon
            {
                Glyph = "\uE8B7",
                FontSize = 16,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            }
        };

        var title = new TextBlock
        {
            Text = proj.Name,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            FontSize = 15,
            TextTrimming = TextTrimming.CharacterEllipsis,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
        };

        var sub = new TextBlock
        {
            Text = FormatUpdatedLabel(proj.UpdatedAt),
            FontSize = 12.5,
            TextTrimming = TextTrimming.CharacterEllipsis,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
        };

        stack.Children.Add(iconBox);
        stack.Children.Add(title);
        stack.Children.Add(sub);
        btn.Content = stack;
        return btn;
    }

    private Grid BuildDashedNewProjectCard()
    {
        var host = new Grid { Height = 140 };
        var dashedRect = new Rectangle
        {
            RadiusX = 16,
            RadiusY = 16,
            Stroke = ThemeResourceHelper.GetBrush(this, "StrongBorderBrush"),
            StrokeThickness = 1.5,
            StrokeDashArray = new DoubleCollection { 4, 3 },
            Fill = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            IsHitTestVisible = false
        };

        var btn = new Button
        {
            Style = (Style)Application.Current.Resources["InteractiveCardButtonStyle"],
            Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            BorderThickness = new Thickness(0),
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        btn.Click += NewProject_Click;

        var content = new StackPanel
        {
            Spacing = 8,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center
        };
        content.Children.Add(new FontIcon
        {
            Glyph = "\uE710",
            FontSize = 18,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
        });
        content.Children.Add(new TextBlock
        {
            Text = "New project",
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            FontSize = 14,
            Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
        });
        btn.Content = content;

        host.Children.Add(btn);
        host.Children.Add(dashedRect);
        return host;
    }

    private void RenderRecentSessions(List<HistoryItemDto> history)
    {
        RecentSessionsPanel.Children.Clear();

        var userTurns = history
            .Where(h => h.Role.Equals("user", StringComparison.OrdinalIgnoreCase) && !string.IsNullOrWhiteSpace(h.Message))
            .Reverse()
            .Take(6)
            .ToList();

        SessionsEmptyText.Visibility = userTurns.Count == 0 ? Visibility.Visible : Visibility.Collapsed;

        for (int i = 0; i < userTurns.Count; i++)
        {
            if (i > 0)
            {
                RecentSessionsPanel.Children.Add(new Border
                {
                    Height = 1,
                    Margin = new Thickness(22, 0, 22, 0),
                    Background = ThemeResourceHelper.GetBrush(this, "DividerLineBrush")
                });
            }

            var item = userTurns[i];
            var rowBtn = new Button
            {
                Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
                BorderThickness = new Thickness(0),
                CornerRadius = new CornerRadius(0),
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Padding = new Thickness(22, 14, 22, 14)
            };
            rowBtn.Click += (_, _) => OpenChatRequested?.Invoke(this, EventArgs.Empty);

            var g = new Grid { ColumnSpacing = 12 };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var textStack = new StackPanel { Spacing = 2 };
            textStack.Children.Add(new TextBlock
            {
                Text = item.Message.Trim(),
                FontSize = 14,
                FontWeight = Microsoft.UI.Text.FontWeights.Medium,
                TextTrimming = TextTrimming.CharacterEllipsis,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextPrimaryBrush")
            });

            var dt = item.CreatedAt > 0
                ? DateTimeOffset.FromUnixTimeSeconds((long)item.CreatedAt).ToLocalTime()
                : DateTimeOffset.Now;
            var channel = string.IsNullOrWhiteSpace(item.Channel) ? "HUD" : item.Channel.ToUpperInvariant();
            textStack.Children.Add(new TextBlock
            {
                Text = $"{FormatSessionDay(dt)} · {dt:HH:mm} · {channel}",
                FontSize = 12.5,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush")
            });

            var chevron = new FontIcon
            {
                Glyph = "\uE76C",
                FontSize = 12,
                Foreground = ThemeResourceHelper.GetBrush(this, "TextSecondaryBrush"),
                VerticalAlignment = VerticalAlignment.Center
            };

            Grid.SetColumn(textStack, 0);
            Grid.SetColumn(chevron, 1);
            g.Children.Add(textStack);
            g.Children.Add(chevron);
            rowBtn.Content = g;
            RecentSessionsPanel.Children.Add(rowBtn);
        }
    }

    private void OpenProject(WorkspaceProjectItem proj)
    {
        proj.UpdatedAt = DateTimeOffset.Now;
        SaveProjects();
        RenderProjectCards();
        var prompt = string.IsNullOrWhiteSpace(proj.Description)
            ? $"Let's continue working on project: {proj.Name}."
            : $"Let's work on project '{proj.Name}' ({proj.Description}).";
        OpenProjectInChatRequested?.Invoke(this, prompt);
    }

    private async void NewProject_Click(object sender, RoutedEventArgs e)
    {
        var nameBox = new TextBox
        {
            PlaceholderText = "Project name (e.g. Project Plan, Python Debug)",
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };
        var descBox = new TextBox
        {
            PlaceholderText = "Short goal or context (optional)",
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(nameBox);
        panel.Children.Add(descBox);

        var dlg = new ContentDialog
        {
            Title = "New Project",
            Content = panel,
            PrimaryButtonText = "Create",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        if (await dlg.ShowAsync() == ContentDialogResult.Primary && !string.IsNullOrWhiteSpace(nameBox.Text))
        {
            _projects.Insert(0, new WorkspaceProjectItem
            {
                Name = nameBox.Text.Trim(),
                Description = (descBox.Text ?? "").Trim(),
                UpdatedAt = DateTimeOffset.Now
            });
            SaveProjects();
            RenderProjectCards();
        }
    }

    private async Task PromptRenameProjectAsync(WorkspaceProjectItem proj)
    {
        var nameBox = new TextBox
        {
            Text = proj.Name,
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };
        var dlg = new ContentDialog
        {
            Title = "Rename Project",
            Content = nameBox,
            PrimaryButtonText = "Save",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };
        if (await dlg.ShowAsync() == ContentDialogResult.Primary && !string.IsNullOrWhiteSpace(nameBox.Text))
        {
            proj.Name = nameBox.Text.Trim();
            proj.UpdatedAt = DateTimeOffset.Now;
            SaveProjects();
            RenderProjectCards();
        }
    }

    private static string FormatUpdatedLabel(DateTimeOffset dt)
    {
        var days = (DateTimeOffset.Now.Date - dt.LocalDateTime.Date).Days;
        return days switch
        {
            0 => "Updated today",
            1 => "Updated yesterday",
            < 7 => "Updated this week",
            _ => $"Updated {dt:MMM d}"
        };
    }

    private static string FormatSessionDay(DateTimeOffset dt)
    {
        var days = (DateTimeOffset.Now.Date - dt.LocalDateTime.Date).Days;
        return days switch
        {
            0 => "Today",
            1 => "Yesterday",
            _ => dt.ToString("ddd")
        };
    }
}
