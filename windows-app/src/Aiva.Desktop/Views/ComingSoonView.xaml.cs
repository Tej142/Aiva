using Microsoft.UI.Xaml.Controls;

namespace Aiva.Desktop.Views;

public sealed partial class ComingSoonView : UserControl
{
    public ComingSoonView()
    {
        InitializeComponent();
    }

    public void SetContent(string title, string subtitle)
    {
        TitleBlock.Text = title;
        SubtitleBlock.Text = subtitle;
    }
}
