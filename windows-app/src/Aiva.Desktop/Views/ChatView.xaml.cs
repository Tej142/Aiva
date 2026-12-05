using Aiva.Core.Models;
using Aiva.Desktop.Helpers;
using Aiva.Desktop.ViewModels;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.System;

namespace Aiva.Desktop.Views;

public sealed class ChatMessageTemplateSelector : DataTemplateSelector
{
    public DataTemplate? UserTemplate { get; set; }
    public DataTemplate? AssistantTemplate { get; set; }

    protected override DataTemplate? SelectTemplateCore(object item)
    {
        if (item is ChatBubbleItem bubble)
        {
            return bubble.IsUser ? UserTemplate : AssistantTemplate;
        }
        return base.SelectTemplateCore(item);
    }

    protected override DataTemplate? SelectTemplateCore(object item, DependencyObject container) =>
        SelectTemplateCore(item);
}

public sealed partial class ChatView : UserControl
{
    private ChatViewModel? _vm;
    private Border[] _bars = [];
    private bool _isInputFocused;

    public ChatView()
    {
        InitializeComponent();
        _bars = [Bar0, Bar1, Bar2, Bar3, Bar4, Bar5, Bar6];
        Loaded += (_, _) => SyncChatColumnWidth();
        ActualThemeChanged += (_, _) => UpdateComposerFocusVisual(_isInputFocused);
    }

    public void Bind(ChatViewModel vm)
    {
        _vm = vm;
        ChatList.ItemsSource = _vm.Messages;
        _vm.Messages.CollectionChanged += (_, _) => DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            EmptyChatHint.Visibility = _vm.Messages.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
            MessagesScroller.Visibility = _vm.Messages.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
            SyncChatColumnWidth();
            MessagesScroller.UpdateLayout();
            MessagesScroller.ChangeView(0, MessagesScroller.ScrollableHeight, null, true);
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
        ChatBackHillsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-hills-back{suffix}.svg"));
        ChatFujiImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-fuji{suffix}.svg"));
        ChatCloudsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-clouds{suffix}.svg"));
        ChatFrontHillsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-hills-front{suffix}.svg"));
        RenderState();
    }

    private void UpdateComposerFocusVisual(bool focused)
    {
        _isInputFocused = focused;
        ComposerBorder.BorderBrush = ThemeResourceHelper.GetBrush(this, focused ? "AccentBrownBrush" : "StrongBorderBrush");
        ComposerBorder.BorderThickness = new Thickness(focused ? 1.5 : 1);
    }

    private void MessagesScroller_SizeChanged(object sender, SizeChangedEventArgs e) =>
        SyncChatColumnWidth(e.NewSize.Width);

    private void SyncChatColumnWidth(double fallbackWidth = 0)
    {
        var viewport = MessagesScroller.ViewportWidth > 0
            ? MessagesScroller.ViewportWidth
            : (MessagesScroller.ActualWidth > 0 ? MessagesScroller.ActualWidth : fallbackWidth);
        if (viewport > 0)
        {
            ChatColumnHost.Width = Math.Min(880, Math.Max(240, viewport - 64));
        }
    }

    private void ChatInputBox_GotFocus(object sender, RoutedEventArgs e) => UpdateComposerFocusVisual(true);
    private void ChatInputBox_LostFocus(object sender, RoutedEventArgs e) => UpdateComposerFocusVisual(false);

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
        MicButton.Background = ThemeResourceHelper.GetBrush(this, recording ? "SunCoralBrush" : "CardSubtleBrush");
        MicButton.BorderBrush = ThemeResourceHelper.GetBrush(this, recording ? "SunCoralBrush" : "BorderSubtleBrush");
        MicButton.Foreground = recording
            ? ThemeResourceHelper.GetBrush(this, ActualTheme == ElementTheme.Dark ? "AccentForegroundBrush" : "TextPrimaryBrush")
            : ThemeResourceHelper.GetBrush(this, "AccentBrownBrush");
        MicIcon.Glyph = recording ? "\uE71A" : "\uE720";
        VoiceStateDot.Fill = ThemeResourceHelper.GetBrush(this, activeVoice ? "SunCoralBrush" : "StatusOnlineBrush");

        SendIcon.Glyph = _vm.IsStreaming ? "\uE71A" : "\uE724";
        EmptyChatHint.Visibility = _vm.Messages.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        MessagesScroller.Visibility = _vm.Messages.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        SyncChatColumnWidth();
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

    private async void StarterChip_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null && sender is Button btn && btn.Tag is string prompt && !string.IsNullOrWhiteSpace(prompt))
        {
            await _vm.SendTextAsync(prompt);
        }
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
