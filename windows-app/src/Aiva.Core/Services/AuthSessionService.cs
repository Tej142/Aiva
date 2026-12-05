using System.Net;
using Aiva.Core.Models;
using Aiva.Core.Security;

namespace Aiva.Core.Services;

public enum AuthSessionState
{
    SignedOut,
    Active,
    VerificationPending,
    Revoked
}

public sealed class AuthSessionChangedEventArgs : EventArgs
{
    public AuthSessionState State { get; init; }
    public UserProfile? User { get; init; }
    public string GateState { get; init; } = "";
    public string DeviceToken { get; init; } = "";
}

public sealed class AuthSessionService
{
    private readonly IAivaApiClient _api;
    private readonly ISecureTokenStore _tokens;
    private readonly IConfigStore _config;

    public AuthSessionState State { get; private set; } = AuthSessionState.SignedOut;
    public UserProfile? CurrentUser { get; private set; }
    public List<DeviceDto> KnownDevices { get; private set; } = [];
    public string AppVersion { get; set; } = "1.0.0";

    public event EventHandler<AuthSessionChangedEventArgs>? SessionChanged;

    public AuthSessionService(IAivaApiClient api, ISecureTokenStore tokens, IConfigStore config)
    {
        _api = api;
        _tokens = tokens;
        _config = config;
    }

    public async Task<AuthSessionState> RestoreSessionAsync(CancellationToken ct = default)
    {
        var secrets = _tokens.Load();
        if (string.IsNullOrWhiteSpace(secrets.AccessToken) &&
            string.IsNullOrWhiteSpace(secrets.RefreshToken) &&
            string.IsNullOrWhiteSpace(secrets.DeviceToken))
        {
            UpdateState(AuthSessionState.SignedOut, null, "", "");
            return State;
        }

        var meRes = await _api.GetMeAsync(ct);
        if (!meRes.Ok || meRes.Data?.User == null)
        {
            if (meRes.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden)
            {
                if (meRes.ErrorCode is "verification_required" or "approval_required")
                {
                    UpdateState(AuthSessionState.VerificationPending, CurrentUser, meRes.GateState, secrets.DeviceToken);
                    return State;
                }
                ClearLocalSession();
                UpdateState(AuthSessionState.SignedOut, null, "", "");
            }
            return State;
        }

        return await ApplyAuthenticatedUserAsync(meRes.Data.User, meRes.Data.Devices, ct);
    }

    public async Task<ApiCallResult<VerifyOtpResponse>> CompleteOtpSignInAsync(
        string email,
        string otp,
        string? name = null,
        CancellationToken ct = default)
    {
        var res = await _api.VerifyOtpAsync(email, otp, name, ct);
        if (!res.Ok || res.Data?.Tokens == null || res.Data.User == null)
        {
            return res;
        }

        var existing = _tokens.Load();
        existing.AccessToken = res.Data.Tokens.AccessToken;
        existing.RefreshToken = res.Data.Tokens.RefreshToken;
        _tokens.Save(existing);

        var cfg = _config.Load();
        cfg.UserId = res.Data.User.Id;
        cfg.UserEmail = res.Data.User.Email;
        cfg.UserName = res.Data.User.Name;
        _config.Save(cfg);

        await ApplyAuthenticatedUserAsync(res.Data.User, KnownDevices, ct);
        return res;
    }

    public async Task LogoutAsync(CancellationToken ct = default)
    {
        var secrets = _tokens.Load();
        if (!string.IsNullOrWhiteSpace(secrets.RefreshToken))
        {
            try
            {
                await _api.LogoutAsync(secrets.RefreshToken, ct);
            }
            catch
            {
                // Always clear local session cleanly
            }
        }
        ClearLocalSession();
        UpdateState(AuthSessionState.SignedOut, null, "", "");
    }

    private async Task<AuthSessionState> ApplyAuthenticatedUserAsync(
        UserProfile user,
        List<DeviceDto> devices,
        CancellationToken ct)
    {
        CurrentUser = user;
        KnownDevices = devices ?? [];

        var cfg = _config.Load();
        cfg.UserId = user.Id;
        cfg.UserEmail = user.Email;
        if (!string.IsNullOrWhiteSpace(user.Name))
        {
            cfg.UserName = user.Name;
        }
        _config.Save(cfg);

        var secrets = _tokens.Load();
        if (!string.Equals(user.GateState, "active", StringComparison.OrdinalIgnoreCase))
        {
            UpdateState(AuthSessionState.VerificationPending, user, user.GateState, secrets.DeviceToken);
            return State;
        }

        if (string.IsNullOrWhiteSpace(secrets.DeviceToken))
        {
            var hostName = string.IsNullOrWhiteSpace(cfg.DeviceName) ? Environment.MachineName : cfg.DeviceName;
            var devRes = await _api.RegisterDeviceAsync(hostName, AppVersion, ct);
            if (devRes.Ok && devRes.Data?.Device != null && !string.IsNullOrWhiteSpace(devRes.Data.DeviceToken))
            {
                secrets.DeviceToken = devRes.Data.DeviceToken;
                if (devRes.Data.Tokens is { AccessToken.Length: > 0 })
                {
                    secrets.AccessToken = devRes.Data.Tokens.AccessToken;
                    if (!string.IsNullOrWhiteSpace(devRes.Data.Tokens.RefreshToken))
                    {
                        secrets.RefreshToken = devRes.Data.Tokens.RefreshToken;
                    }
                }
                _tokens.Save(secrets);
                cfg.DeviceId = devRes.Data.Device.Id;
                cfg.DeviceName = devRes.Data.Device.Name;
                _config.Save(cfg);
            }
            else if (devRes.StatusCode == HttpStatusCode.Forbidden &&
                     devRes.ErrorCode is "verification_required" or "approval_required")
            {
                UpdateState(AuthSessionState.VerificationPending, user, devRes.GateState, "");
                return State;
            }
        }

        UpdateState(AuthSessionState.Active, user, user.GateState, _tokens.Load().DeviceToken);
        return State;
    }

    private void ClearLocalSession()
    {
        _tokens.Clear();
        var cfg = _config.Load();
        cfg.UserId = "";
        cfg.UserEmail = "";
        cfg.UserName = "";
        cfg.DeviceId = "";
        cfg.DeviceName = "";
        _config.Save(cfg);
        CurrentUser = null;
        KnownDevices = [];
    }

    private void UpdateState(AuthSessionState next, UserProfile? user, string gateState, string deviceToken)
    {
        State = next;
        SessionChanged?.Invoke(this, new AuthSessionChangedEventArgs
        {
            State = next,
            User = user,
            GateState = gateState,
            DeviceToken = deviceToken
        });
    }
}
