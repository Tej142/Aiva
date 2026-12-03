using Aiva.Core.Models;
using Aiva.Desktop.ViewModels;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.System;

namespace Aiva.Desktop.Views;

public sealed partial class ChatView : UserControl
{
    private ChatViewModel? _vm;
    private Border[] _bars = [];

    public ChatView()
    {
        InitializeComponent();
        _bars = [Bar0, Bar1, Bar2, Bar3, Bar4, Bar5, Bar6];
    }

    public void Bind(ChatViewModel vm)
    {
        _vm = vm;
        ChatList.ItemsSource = _vm.Messages;
        _vm.Messages.CollectionChanged += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            EmptyChatHint.Visibility = _vm.Messages.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
            MessagesScroller.ChangeView(null, MessagesScroller.ScrollableHeight, null);
        });
        _vm.PropertyChanged += (_, args) => DispatcherQueue.TryEnqueue(() =>
        {
            if (args.PropertyName == nameof(ChatViewModel.FrequencyLevels))
            {
                UpdateFrequencyBars(_vm.FrequencyLevels);
            }
            else
            {
                RenderState();
            }
        });

        UpdateBannerArtwork(ActualTheme == ElementTheme.Dark);
        RenderState();
    }

    public void UpdateBannerArtwork(bool isDark)
    {
        var suffix = isDark ? "-dark" : "";
        SlimBannerArt.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-fuji{suffix}.svg"));
    }

    private void UpdateFrequencyBars(double[] levels)
    {
        for (int i = 0; i < Math.Min(_bars.Length, levels.Length); i++)
        {
            _bars[i].Height = 8 + Math.Clamp(levels[i], 0.05, 1.0) * 22;
        }
    }

    private void RenderState()
    {
        if (_vm == null) return;
        VoiceStateBadgeText.Text = _vm.StatusPillText;

        bool activeVoice = _vm.VoiceState is VoiceInteractionState.Listening or VoiceInteractionState.Thinking or VoiceInteractionState.Speaking;
        FrequencyStrip.Visibility = activeVoice ? Visibility.Visible : Visibility.Collapsed;
        FrequencyLabel.Text = _vm.StatusPillText;

        bool recording = _vm.VoiceState == VoiceInteractionState.Listening;
        MicButton.Background = (Brush)Application.Current.Resources[recording ? "SunCoralBrush" : "PlaceholderBgBrush"];
        MicIcon.Glyph = recording ? "\uE71A" : "\uE720";

        SendIcon.Glyph = _vm.IsStreaming ? "\uE71A" : "\uE724";
        EmptyChatHint.Visibility = _vm.Messages.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private async void ChatInputBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter && _vm != null)
        {
            var text = ChatInputBox.Text;
            ChatInputBox.Text = "";
            await _vm.SendTextAsync(text);
            e.Handled = true;
        }
    }

    private async void SendOrStopButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm == null) return;
        if (_vm.IsStreaming)
        {
            _vm.StopActiveOperation();
            return;
        }
        var text = ChatInputBox.Text;
        ChatInputBox.Text = "";
        await _vm.SendTextAsync(text);
    }

    private async void MicButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.ToggleVoiceListeningAsync();
    }

    private async void RefreshHistory_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.LoadHistoryAsync();
    }

    private async void ClearChat_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.ClearConversationAsync();
    }

    private void SpeakToggle_Changed(object sender, RoutedEventArgs e)
    {
        if (_vm != null) _vm.SpeakReplies = SpeakToggle.IsChecked == true;
    }
}
