using Aiva.Desktop.Helpers;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.System;
using Windows.UI.ViewManagement;

namespace Aiva.Desktop.Views;

public sealed partial class HomeView : UserControl
{
    private Storyboard? _cloudStoryboard;
    private readonly UISettings _uiSettings = new();

    public event EventHandler<string>? CommandSubmitted;
    public event EventHandler? VoiceRequested;
    public event EventHandler? DevicesRequested;
    public event EventHandler? HistoryRequested;

    public HomeView()
    {
        InitializeComponent();
        HeroVersionBadge.Text = AppVersionInfo.ShortVersion;
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
        ActualThemeChanged += (_, _) => UpdateCommandBarFocusVisual(_isInputFocused);
    }

    private bool _isInputFocused;

    private void UpdateCommandBarFocusVisual(bool focused)
    {
        _isInputFocused = focused;
        CommandBarBorder.BorderBrush = ThemeResourceHelper.GetBrush(this, focused ? "AccentBrownBrush" : "StrongBorderBrush");
        CommandBarBorder.BorderThickness = new Thickness(focused ? 1.5 : 1);
    }

    private void CommandInputBox_GotFocus(object sender, RoutedEventArgs e) => UpdateCommandBarFocusVisual(true);
    private void CommandInputBox_LostFocus(object sender, RoutedEventArgs e) => UpdateCommandBarFocusVisual(false);

    public void UpdateArtworkTheme(bool isDark)
    {
        var suffix = isDark ? "-dark" : "";
        BackHillsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-hills-back{suffix}.svg"));
        FujiImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-fuji{suffix}.svg"));
        CloudsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-clouds{suffix}.svg"));
        FrontHillsImage.Source = new SvgImageSource(new Uri($"ms-appx:///Assets/Images/hero-hills-front{suffix}.svg"));
        var waveUri = new Uri($"ms-appx:///Assets/Images/wave-corner{suffix}.svg");
        WaveBg0.Source = new SvgImageSource(waveUri);
        WaveBg1.Source = new SvgImageSource(waveUri);
        WaveBg2.Source = new SvgImageSource(waveUri);
        WaveBg3.Source = new SvgImageSource(waveUri);
    }

    public void SetDeviceStatus(bool isOnline, string summaryText)
    {
        DeviceStatusWord.Text = isOnline ? "Online" : "Offline";
        DeviceStatusDot.Fill = ThemeResourceHelper.GetBrush(this, isOnline ? "StatusOnlineBrush" : "StatusOfflineBrush");
        ConnectedDevicesSummary.Text = summaryText;
    }

    public void SetRecentSessionsSummary(string summaryText)
    {
        RecentSessionsSummary.Text = summaryText;
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        UpdateArtworkTheme(ActualTheme == ElementTheme.Dark);
        StartOrStopCloudAnimation();
    }

    private void OnUnloaded(object sender, RoutedEventArgs e)
    {
        _cloudStoryboard?.Stop();
    }

    private void StartOrStopCloudAnimation()
    {
        _cloudStoryboard?.Stop();
        if (!_uiSettings.AnimationsEnabled)
        {
            CloudDriftTransform.X = 0;
            return;
        }

        var anim = new DoubleAnimation
        {
            From = 0,
            To = 14,
            Duration = TimeSpan.FromSeconds(22),
            AutoReverse = true,
            RepeatBehavior = RepeatBehavior.Forever
        };
        Storyboard.SetTarget(anim, CloudDriftTransform);
        Storyboard.SetTargetProperty(anim, "X");

        _cloudStoryboard = new Storyboard();
        _cloudStoryboard.Children.Add(anim);
        _cloudStoryboard.Begin();
    }

    private void CommandInputBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter)
        {
            SubmitCurrentText();
            e.Handled = true;
        }
    }

    private void SendCommandButton_Click(object sender, RoutedEventArgs e) => SubmitCurrentText();

    private void SubmitCurrentText()
    {
        var text = (CommandInputBox.Text ?? "").Trim();
        if (string.IsNullOrEmpty(text))
        {
            return;
        }
        CommandInputBox.Text = "";
        CommandSubmitted?.Invoke(this, text);
    }

    private void ProminentMicButton_Click(object sender, RoutedEventArgs e) =>
        VoiceRequested?.Invoke(this, EventArgs.Empty);

    private void QuickPrompt_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn && btn.Tag is string prompt && !string.IsNullOrWhiteSpace(prompt))
        {
            CommandSubmitted?.Invoke(this, prompt);
        }
    }

    private void OpenDevices_Click(object sender, RoutedEventArgs e) =>
        DevicesRequested?.Invoke(this, EventArgs.Empty);

    private void OpenRecentSessions_Click(object sender, RoutedEventArgs e) =>
        HistoryRequested?.Invoke(this, EventArgs.Empty);
}
