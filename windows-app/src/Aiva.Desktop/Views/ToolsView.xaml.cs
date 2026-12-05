using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace Aiva.Desktop.Views;

public sealed partial class ToolsView : UserControl
{
    public event EventHandler<string>? ActionPromptSubmitted;

    public ToolsView()
    {
        InitializeComponent();
    }

    private void ScreenshotTool_Click(object sender, RoutedEventArgs e) =>
        ActionPromptSubmitted?.Invoke(this, "Take a screenshot of my screen");

    private async void ClipboardTool_Click(object sender, RoutedEventArgs e)
    {
        var input = await PromptInputAsync("Clipboard", "Enter text to copy or send to your device:", "Type or paste text...");
        if (!string.IsNullOrWhiteSpace(input))
        {
            ActionPromptSubmitted?.Invoke(this, $"Copy this text to my clipboard: {input}");
        }
    }

    private async void FilesTool_Click(object sender, RoutedEventArgs e)
    {
        var input = await PromptInputAsync("Files", "Search for a file or leave empty for recent downloads:", "e.g. resume, pdf, report (or leave blank)", allowEmpty: true);
        if (input == null) return;
        var prompt = string.IsNullOrWhiteSpace(input)
            ? "Show my recent downloads"
            : $"Find files matching '{input}'";
        ActionPromptSubmitted?.Invoke(this, prompt);
    }

    private async void WebSearchTool_Click(object sender, RoutedEventArgs e)
    {
        var input = await PromptInputAsync("Web search", "What would you like AIVA to research?", "Search topic or question...");
        if (!string.IsNullOrWhiteSpace(input))
        {
            ActionPromptSubmitted?.Invoke(this, input);
        }
    }

    private async void OpenAppTool_Click(object sender, RoutedEventArgs e)
    {
        var input = await PromptInputAsync("Open app", "Which application should AIVA launch?", "e.g. Chrome, VS Code, Notepad, Spotify");
        if (!string.IsNullOrWhiteSpace(input))
        {
            ActionPromptSubmitted?.Invoke(this, $"Open {input}");
        }
    }

    private async void NotesTool_Click(object sender, RoutedEventArgs e)
    {
        var input = await PromptInputAsync("Notes", "Save a note or fact to your personal memory:", "Write something to remember...");
        if (!string.IsNullOrWhiteSpace(input))
        {
            ActionPromptSubmitted?.Invoke(this, $"Remember: {input}");
        }
    }

    private async Task<string?> PromptInputAsync(string title, string label, string placeholder, bool allowEmpty = false)
    {
        var box = new TextBox
        {
            PlaceholderText = placeholder,
            Style = (Style)Application.Current.Resources["AivaTextBoxStyle"]
        };
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock
        {
            Text = label,
            FontSize = 13,
            TextWrapping = TextWrapping.Wrap
        });
        panel.Children.Add(box);

        var dlg = new ContentDialog
        {
            Title = title,
            Content = panel,
            PrimaryButtonText = "Run",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        var res = await dlg.ShowAsync();
        if (res != ContentDialogResult.Primary) return null;
        var val = (box.Text ?? "").Trim();
        return (!allowEmpty && string.IsNullOrEmpty(val)) ? null : val;
    }
}
