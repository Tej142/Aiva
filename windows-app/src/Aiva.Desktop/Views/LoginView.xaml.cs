using Aiva.Desktop.Helpers;
using Aiva.Desktop.ViewModels;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.System;

namespace Aiva.Desktop.Views;

public sealed partial class LoginView : UserControl
{
    private LoginViewModel? _vm;

    public LoginView()
    {
        InitializeComponent();
        Loaded += (_, _) => UpdateLogoTheme();
        ActualThemeChanged += (_, _) =>
        {
            UpdateLogoTheme();
            RenderState();
        };
    }

    private void UpdateLogoTheme()
    {
        var suffix = ActualTheme == ElementTheme.Dark ? "-dark" : "";
        LoginLogoImage.Source = new Microsoft.UI.Xaml.Media.Imaging.SvgImageSource(
            new Uri($"ms-appx:///Assets/Images/aiva-mark{suffix}.svg"));
    }

    public void Bind(LoginViewModel vm)
    {
        _vm = vm;
        _vm.PropertyChanged += (_, _) => DispatcherQueue.TryEnqueue(RenderState);
        EmailBox.Text = _vm.EmailInput;
        NameBox.Text = _vm.NameInput;
        ServerUrlBox.Text = _vm.ServerUrlInput;
        _vm.SyncFromSession();
        RenderState();
    }

    private void RenderState()
    {
        if (_vm == null) return;

        EmailStagePanel.Visibility = _vm.Stage == LoginStage.EmailEntry ? Visibility.Visible : Visibility.Collapsed;
        OtpStagePanel.Visibility = _vm.Stage == LoginStage.OtpEntry ? Visibility.Visible : Visibility.Collapsed;
        GateStagePanel.Visibility = _vm.Stage == LoginStage.VerificationGate ? Visibility.Visible : Visibility.Collapsed;
        SignedInStagePanel.Visibility = _vm.Stage == LoginStage.SignedIn ? Visibility.Visible : Visibility.Collapsed;

        NameFieldPanel.Visibility = _vm.IsRegisterMode ? Visibility.Visible : Visibility.Collapsed;
        TabSignIn.Background = _vm.IsRegisterMode
            ? new SolidColorBrush(Colors.Transparent)
            : ThemeResourceHelper.GetBrush(this, "CardHoverBackgroundBrush");
        TabRegister.Background = _vm.IsRegisterMode
            ? ThemeResourceHelper.GetBrush(this, "CardHoverBackgroundBrush")
            : new SolidColorBrush(Colors.Transparent);

        bool hasErr = !string.IsNullOrWhiteSpace(_vm.ErrorMessage);
        ErrorBanner.Visibility = hasErr ? Visibility.Visible : Visibility.Collapsed;
        ErrorText.Text = _vm.ErrorMessage;

        bool hasStatus = !string.IsNullOrWhiteSpace(_vm.StatusMessage);
        StatusBanner.Visibility = (hasStatus && _vm.Stage != LoginStage.SignedIn) ? Visibility.Visible : Visibility.Collapsed;
        StatusText.Text = _vm.StatusMessage;
        BusySpinner.IsActive = _vm.IsBusy;
        BusySpinner.Visibility = _vm.IsBusy ? Visibility.Visible : Visibility.Collapsed;

        SendOtpButton.IsEnabled = !_vm.IsBusy;
        VerifyOtpButton.IsEnabled = !_vm.IsBusy;
        OtpTargetLabel.Text = $"Code sent to {_vm.EmailInput.Trim()} (valid for 10 minutes).";
        ResendOtpButton.IsEnabled = _vm.CanResend;
        ResendOtpButton.Content = _vm.ResendCooldownSeconds > 0
            ? $"Resend code ({_vm.ResendCooldownSeconds}s)"
            : "Resend code";

        GateDetailText.Text = _vm.GateExplanation;
        SignedInSummaryText.Text = _vm.StatusMessage;
    }

    private void TabSignIn_Click(object sender, RoutedEventArgs e) => _vm?.SelectMode(false);
    private void TabRegister_Click(object sender, RoutedEventArgs e) => _vm?.SelectMode(true);

    private async void SendOtpButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm == null) return;
        _vm.NameInput = NameBox.Text;
        _vm.EmailInput = EmailBox.Text;
        _vm.ServerUrlInput = ServerUrlBox.Text;
        await _vm.SendOtpAsync();
    }

    private async void VerifyOtpButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm == null) return;
        _vm.OtpInput = OtpBox.Text;
        await _vm.VerifyOtpAsync();
    }

    private void BackEmailButton_Click(object sender, RoutedEventArgs e)
    {
        OtpBox.Text = "";
        _vm?.BackToEmail();
    }

    private async void ResendOtpButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.SendOtpAsync();
    }

    private async void CheckGateButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.CheckVerificationGateAsync();
    }

    private void OpenWhatsAppButton_Click(object sender, RoutedEventArgs e) => _vm?.RequestOpenWhatsAppSetup();

    private async void SignOutButton_Click(object sender, RoutedEventArgs e)
    {
        if (_vm != null) await _vm.SignOutAsync();
    }

    private void EmailBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) SendOtpButton_Click(sender, new RoutedEventArgs());
    }

    private void OtpBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) VerifyOtpButton_Click(sender, new RoutedEventArgs());
    }
}
