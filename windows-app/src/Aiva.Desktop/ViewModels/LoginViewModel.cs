using System.Text.RegularExpressions;
using Aiva.Core.Models;
using Aiva.Core.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace Aiva.Desktop.ViewModels;

public enum LoginStage
{
    EmailEntry,
    OtpEntry,
    VerificationGate,
    SignedIn
}

public sealed partial class LoginViewModel : ObservableObject
{
    private static readonly Regex EmailRegex = new(@"^[^\s@]+@[^\s@]+\.[^\s@]+$", RegexOptions.Compiled);

    private readonly IAivaApiClient _api;
    private readonly AuthSessionService _session;
    private readonly IConfigStore _config;
    private CancellationTokenSource? _countdownCts;

    [ObservableProperty]
    private bool _isRegisterMode;

    [ObservableProperty]
    private LoginStage _stage = LoginStage.EmailEntry;

    [ObservableProperty]
    private string _nameInput = "";

    [ObservableProperty]
    private string _emailInput = "";

    [ObservableProperty]
    private string _otpInput = "";

    [ObservableProperty]
    private string _serverUrlInput = AppConfig.DefaultCloudUrl;

    [ObservableProperty]
    private bool _isBusy;

    [ObservableProperty]
    private string _statusMessage = "";

    [ObservableProperty]
    private string _errorMessage = "";

    [ObservableProperty]
    private string _gateExplanation = "";

    [ObservableProperty]
    private int _resendCooldownSeconds;

    public bool CanResend => ResendCooldownSeconds <= 0 && !IsBusy;

    public event EventHandler? SignedInSucceeded;
    public event EventHandler? OpenWhatsAppSetupRequested;

    public LoginViewModel(IAivaApiClient api, AuthSessionService session, IConfigStore config)
    {
        _api = api;
        _session = session;
        _config = config;
        ServerUrlInput = _config.Load().ServerUrl;
    }

    public void SyncFromSession()
    {
        var cfg = _config.Load();
        ServerUrlInput = cfg.ServerUrl;
        if (_session.State == AuthSessionState.Active && _session.CurrentUser != null)
        {
            Stage = LoginStage.SignedIn;
            StatusMessage = $"Signed in as {_session.CurrentUser.Name} ({_session.CurrentUser.Email})";
            ErrorMessage = "";
        }
        else if (_session.State == AuthSessionState.VerificationPending)
        {
            Stage = LoginStage.VerificationGate;
            SetGateMessage(_session.CurrentUser?.GateState ?? "number_pending");
        }
        else
        {
            Stage = LoginStage.EmailEntry;
            StatusMessage = "";
            ErrorMessage = "";
        }
    }

    [RelayCommand]
    public void SelectMode(bool register)
    {
        IsRegisterMode = register;
        ErrorMessage = "";
        StatusMessage = "";
    }

    [RelayCommand]
    public void BackToEmail()
    {
        _countdownCts?.Cancel();
        ResendCooldownSeconds = 0;
        OtpInput = "";
        ErrorMessage = "";
        StatusMessage = "";
        Stage = LoginStage.EmailEntry;
    }

    [RelayCommand]
    public async Task SendOtpAsync()
    {
        ErrorMessage = "";
        StatusMessage = "";
        var email = (EmailInput ?? "").Trim();
        var name = (NameInput ?? "").Trim();

        if (!EmailRegex.IsMatch(email))
        {
            ErrorMessage = "Enter a valid email address.";
            return;
        }
        if (IsRegisterMode && string.IsNullOrWhiteSpace(name))
        {
            ErrorMessage = "Enter your name to create your account.";
            return;
        }

        PersistServerUrl();
        IsBusy = true;
        StatusMessage = "Sending 6-digit verification code...";
        try
        {
            var res = IsRegisterMode
                ? await _api.RegisterAsync(email, name)
                : await _api.RequestLoginOtpAsync(email);

            if (!res.Ok)
            {
                StatusMessage = "";
                ErrorMessage = string.IsNullOrWhiteSpace(res.ErrorMessage)
                    ? "Could not send verification code."
                    : res.ErrorMessage;
                return;
            }

            Stage = LoginStage.OtpEntry;
            StatusMessage = string.IsNullOrWhiteSpace(res.Data?.Message)
                ? $"Verification code sent to {email}."
                : res.Data.Message;
            StartResendCountdown(60);
        }
        finally
        {
            IsBusy = false;
            OnPropertyChanged(nameof(CanResend));
        }
    }

    [RelayCommand]
    public async Task VerifyOtpAsync()
    {
        ErrorMessage = "";
        var email = (EmailInput ?? "").Trim();
        var otp = (OtpInput ?? "").Trim();
        if (otp.Length != 6 || !otp.All(char.IsDigit))
        {
            ErrorMessage = "Enter the 6-digit numeric code from your email.";
            return;
        }

        IsBusy = true;
        StatusMessage = "Verifying code...";
        try
        {
            var res = await _session.CompleteOtpSignInAsync(email, otp, IsRegisterMode ? NameInput.Trim() : null);
            if (!res.Ok)
            {
                StatusMessage = "";
                var msg = res.ErrorMessage;
                if (msg.Contains("expired", StringComparison.OrdinalIgnoreCase))
                {
                    ErrorMessage = "This code has expired. Request a fresh code below.";
                }
                else
                {
                    ErrorMessage = string.IsNullOrWhiteSpace(msg) ? "Wrong verification code." : msg;
                }
                return;
            }

            _countdownCts?.Cancel();
            if (_session.State == AuthSessionState.VerificationPending)
            {
                Stage = LoginStage.VerificationGate;
                SetGateMessage(_session.CurrentUser?.GateState ?? "number_pending");
                StatusMessage = "Email verified. Complete WhatsApp linking to activate device control.";
            }
            else
            {
                Stage = LoginStage.SignedIn;
                StatusMessage = "Welcome to AIVA!";
                SignedInSucceeded?.Invoke(this, EventArgs.Empty);
            }
        }
        finally
        {
            IsBusy = false;
            OnPropertyChanged(nameof(CanResend));
        }
    }

    [RelayCommand]
    public async Task CheckVerificationGateAsync()
    {
        ErrorMessage = "";
        IsBusy = true;
        StatusMessage = "Checking account verification status...";
        try
        {
            var next = await _session.RestoreSessionAsync();
            if (next == AuthSessionState.Active)
            {
                Stage = LoginStage.SignedIn;
                StatusMessage = "Account active! This PC is linked.";
                SignedInSucceeded?.Invoke(this, EventArgs.Empty);
            }
            else if (next == AuthSessionState.VerificationPending)
            {
                SetGateMessage(_session.CurrentUser?.GateState ?? "number_pending");
                StatusMessage = "Still waiting for WhatsApp verification.";
            }
            else
            {
                Stage = LoginStage.EmailEntry;
                ErrorMessage = "Session expired. Please sign in again.";
            }
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    public void RequestOpenWhatsAppSetup() => OpenWhatsAppSetupRequested?.Invoke(this, EventArgs.Empty);

    [RelayCommand]
    public async Task SignOutAsync()
    {
        IsBusy = true;
        try
        {
            await _session.LogoutAsync();
            NameInput = "";
            OtpInput = "";
            StatusMessage = "Signed out securely.";
            ErrorMessage = "";
            Stage = LoginStage.EmailEntry;
        }
        finally
        {
            IsBusy = false;
        }
    }

    private void PersistServerUrl()
    {
        var cfg = _config.Load();
        cfg.ServerUrl = AppConfig.NormalizeServerUrl(ServerUrlInput);
        ServerUrlInput = cfg.ServerUrl;
        _config.Save(cfg);
    }

    private void SetGateMessage(string gateState)
    {
        GateExplanation = gateState.ToLowerInvariant() switch
        {
            "credential_pending" => "Verify your access credentials inside your WhatsApp chat with AIVA, then click Check Status.",
            "approval_pending" => "Your account is awaiting admin approval. Click Check Status once approved.",
            _ => "Link your personal WhatsApp number in Settings to activate remote laptop control."
        };
    }

    private void StartResendCountdown(int seconds)
    {
        _countdownCts?.Cancel();
        _countdownCts = new CancellationTokenSource();
        var token = _countdownCts.Token;
        ResendCooldownSeconds = seconds;
        OnPropertyChanged(nameof(CanResend));

        _ = Task.Run(async () =>
        {
            try
            {
                while (ResendCooldownSeconds > 0 && !token.IsCancellationRequested)
                {
                    await Task.Delay(1000, token);
                    ResendCooldownSeconds = Math.Max(0, ResendCooldownSeconds - 1);
                    OnPropertyChanged(nameof(CanResend));
                }
            }
            catch (OperationCanceledException)
            {
            }
        }, token);
    }
}
