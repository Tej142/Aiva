using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Security;

namespace Aiva.Core.Services;

public sealed record ApiCallResult<T>(
    bool Ok,
    HttpStatusCode StatusCode,
    T? Data,
    string ErrorCode,
    string ErrorMessage,
    string GateState = "");

public interface IAivaApiClient
{
    Task<ApiCallResult<ApiStatusMessage>> RegisterAsync(string email, string? name, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> RequestLoginOtpAsync(string email, CancellationToken ct = default);
    Task<ApiCallResult<VerifyOtpResponse>> VerifyOtpAsync(string email, string otp, string? name = null, CancellationToken ct = default);
    Task<ApiCallResult<RefreshResponse>> RefreshTokensAsync(string refreshToken, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> LogoutAsync(string? refreshToken, CancellationToken ct = default);
    Task<ApiCallResult<AuthMeResponse>> GetMeAsync(CancellationToken ct = default);
    Task<ApiCallResult<RegisterDeviceResponse>> RegisterDeviceAsync(string name, string appVersion, CancellationToken ct = default);
    Task<ApiCallResult<List<DeviceDto>>> GetDevicesAsync(CancellationToken ct = default);
    Task<ApiCallResult<DeviceDto>> RenameDeviceAsync(string deviceId, string newName, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteDeviceAsync(string deviceId, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> ApproveDeviceAsync(string deviceId, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DenyDeviceAsync(string deviceId, CancellationToken ct = default);
    Task<ApiCallResult<List<DeviceApprovalDto>>> GetPendingApprovalsAsync(CancellationToken ct = default);
    Task<ApiCallResult<ArtifactDto>> UploadArtifactAsync(byte[] data, string filename, string mimeType, CancellationToken ct = default);
    Task<ApiCallResult<List<AuditLogEntry>>> GetAuditLogsAsync(int limit = 50, CancellationToken ct = default);
    Task<ApiCallResult<ReleaseManifest>> GetLatestReleasesAsync(CancellationToken ct = default);
    Task<ApiCallResult<List<HistoryItemDto>>> GetHistoryAsync(CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> ClearHistoryAsync(CancellationToken ct = default);
    Task<ApiCallResult<string>> TranscribeAudioAsync(byte[] wavBytes, string fileName = "speech.wav", CancellationToken ct = default);
    Task StreamChatAsync(string message, string sessionId, bool includeAudio, Func<ChatStreamEvent, Task> onEvent, CancellationToken ct = default);
    Task<ApiCallResult<MemoryOverviewResponse>> GetMemoryOverviewAsync(string? type = null, string? query = null, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteMemoryAsync(string memoryId, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> ForgetAllMemoriesAsync(CancellationToken ct = default);
    Task<ApiCallResult<MemorySettingsDto>> UpdateMemorySettingsAsync(MemorySettingsDto settings, CancellationToken ct = default);
    Task<ApiCallResult<string>> ExportMemoriesRawJsonAsync(CancellationToken ct = default);
    Task<ApiCallResult<List<ReminderDto>>> GetRemindersAsync(string? status = null, CancellationToken ct = default);
    Task<ApiCallResult<ReminderDto>> CreateReminderAsync(string text, double dueAtEpochSeconds, string? recurrence = null, CancellationToken ct = default);
    Task<ApiCallResult<ReminderDto>> UpdateReminderAsync(string reminderId, string? status = null, string? text = null, double? dueAt = null, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteReminderAsync(string reminderId, CancellationToken ct = default);
    Task<ApiCallResult<WhatsAppOverviewDto>> GetWhatsAppStatusAsync(CancellationToken ct = default);
    Task<ApiCallResult<WhatsAppLinkStartResult>> StartWhatsAppLinkAsync(string phone, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> VerifyOutboundWhatsAppAsync(string code, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> UnlinkWhatsAppAsync(CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> SendWhatsAppTestAsync(CancellationToken ct = default);
    Task<ApiCallResult<List<WhatsAppContactDto>>> GetWhatsAppContactsAsync(CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> AddWhatsAppContactAsync(string displayName, string phone, string aliasesCsv, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteWhatsAppContactAsync(string contactId, CancellationToken ct = default);
    Task<ApiCallResult<DiscoveryStatusDto>> GetDiscoveryStatusAsync(CancellationToken ct = default);
    Task<ApiCallResult<DiscoveryStatusDto>> ToggleDiscoveryAsync(bool enabled, CancellationToken ct = default);
    Task<ApiCallResult<DiscoveryRunDto>> RunDiscoveryNowAsync(string? topic = null, CancellationToken ct = default);
    Task<ApiCallResult<List<DiscoveryItemDto>>> GetDiscoveryItemsAsync(string? status = null, string? kind = null, string? query = null, CancellationToken ct = default);
    Task<ApiCallResult<DiscoveryItemDto>> PatchDiscoveryItemAsync(string itemId, string? action = null, string? status = null, bool? pinned = null, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteDiscoveryItemAsync(string itemId, CancellationToken ct = default);
    Task<ApiCallResult<List<DiscoveryTopicDto>>> GetDiscoveryTopicsAsync(CancellationToken ct = default);
    Task<ApiCallResult<DiscoveryTopicDto>> AddDiscoveryTopicAsync(string topic, int priority = 60, CancellationToken ct = default);
    Task<ApiCallResult<ApiStatusMessage>> DeleteDiscoveryTopicAsync(string topicId, CancellationToken ct = default);
    Task<ApiCallResult<List<DiscoveryRunDto>>> GetDiscoveryRunsAsync(int limit = 30, CancellationToken ct = default);
}

public sealed partial class AivaApiClient : IAivaApiClient
{
    private static readonly JsonSerializerOptions JsonOpts = new() { PropertyNameCaseInsensitive = true };

    private readonly HttpClient _http;
    private readonly IConfigStore _configStore;
    private readonly ISecureTokenStore _tokenStore;
    private readonly SemaphoreSlim _refreshLock = new(1, 1);

    public AivaApiClient(HttpClient http, IConfigStore configStore, ISecureTokenStore tokenStore)
    {
        _http = http;
        _configStore = configStore;
        _tokenStore = tokenStore;
    }

    private string BaseUrl => AppConfig.NormalizeServerUrl(_configStore.Load().ServerUrl);

    public Task<ApiCallResult<ApiStatusMessage>> RegisterAsync(string email, string? name, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/auth/register", new { email = email.Trim(), name = (name ?? "").Trim() }, authorize: false, ct);

    public Task<ApiCallResult<ApiStatusMessage>> RequestLoginOtpAsync(string email, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/auth/login", new { email = email.Trim() }, authorize: false, ct);

    public Task<ApiCallResult<VerifyOtpResponse>> VerifyOtpAsync(string email, string otp, string? name = null, CancellationToken ct = default) =>
        SendJsonAsync<VerifyOtpResponse>(HttpMethod.Post, "/api/auth/verify-otp", new { email = email.Trim(), otp = otp.Trim(), name = (name ?? "").Trim() }, authorize: false, ct);

    public Task<ApiCallResult<RefreshResponse>> RefreshTokensAsync(string refreshToken, CancellationToken ct = default) =>
        SendJsonAsync<RefreshResponse>(HttpMethod.Post, "/api/auth/refresh", new { refresh_token = refreshToken }, authorize: false, ct);

    public Task<ApiCallResult<ApiStatusMessage>> LogoutAsync(string? refreshToken, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/auth/logout", new { refresh_token = refreshToken ?? "" }, authorize: false, ct);

    public Task<ApiCallResult<AuthMeResponse>> GetMeAsync(CancellationToken ct = default) =>
        SendJsonAsync<AuthMeResponse>(HttpMethod.Get, "/api/auth/me", body: null, authorize: true, ct, allowDeviceTokenFallback: true);

    public Task<ApiCallResult<RegisterDeviceResponse>> RegisterDeviceAsync(string name, string appVersion, CancellationToken ct = default) =>
        SendJsonAsync<RegisterDeviceResponse>(
            HttpMethod.Post,
            "/api/devices/register",
            new
            {
                name,
                platform = "windows",
                app_version = appVersion,
                capabilities = WindowsToolCatalog.GetAllTools()
            },
            authorize: true,
            ct);

    public async Task<ApiCallResult<List<DeviceDto>>> GetDevicesAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/devices", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("devices", out var arr)
            ? JsonSerializer.Deserialize<List<DeviceDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public async Task<ApiCallResult<DeviceDto>> RenameDeviceAsync(string deviceId, string newName, CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Patch, $"/api/devices/{Uri.EscapeDataString(deviceId)}", new { name = newName }, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dev = raw.Data.TryGetProperty("device", out var d) ? JsonSerializer.Deserialize<DeviceDto>(d.GetRawText(), JsonOpts) : null;
        return new(true, raw.StatusCode, dev, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteDeviceAsync(string deviceId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/api/devices/{Uri.EscapeDataString(deviceId)}", null, authorize: true, ct);

    public Task<ApiCallResult<ApiStatusMessage>> ApproveDeviceAsync(string deviceId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, $"/api/devices/{Uri.EscapeDataString(deviceId)}/approve", new { }, authorize: true, ct);

    public Task<ApiCallResult<ApiStatusMessage>> DenyDeviceAsync(string deviceId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, $"/api/devices/{Uri.EscapeDataString(deviceId)}/deny", new { }, authorize: true, ct);

    public async Task<ApiCallResult<List<DeviceApprovalDto>>> GetPendingApprovalsAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/devices/approvals", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("approvals", out var arr)
            ? JsonSerializer.Deserialize<List<DeviceApprovalDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public async Task<ApiCallResult<ArtifactDto>> UploadArtifactAsync(byte[] data, string filename, string mimeType, CancellationToken ct = default)
    {
        var ticketRes = await SendJsonAsync<ArtifactUploadTicketDto>(
            HttpMethod.Post,
            "/api/artifacts/upload-url",
            new
            {
                filename,
                mime_type = mimeType,
                device_id = _configStore.Load().DeviceId
            },
            authorize: true,
            ct,
            allowDeviceTokenFallback: true);
        if (!ticketRes.Ok || ticketRes.Data == null || string.IsNullOrWhiteSpace(ticketRes.Data.UploadPath))
        {
            return new(false, ticketRes.StatusCode, null, ticketRes.ErrorCode, ticketRes.ErrorMessage, ticketRes.GateState);
        }

        var uploadUrl = BaseUrl + (ticketRes.Data.UploadPath.StartsWith('/') ? ticketRes.Data.UploadPath : "/" + ticketRes.Data.UploadPath);
        using var req = new HttpRequestMessage(HttpMethod.Put, uploadUrl);
        req.Content = new ByteArrayContent(data);
        req.Content.Headers.ContentType = new MediaTypeHeaderValue(mimeType);
        try
        {
            using var resp = await _http.SendAsync(req, ct);
            var rawBody = await resp.Content.ReadAsStringAsync(ct);
            if (!resp.IsSuccessStatusCode)
            {
                var (errCode, errMsg, gateState) = ParseErrorBody(rawBody, resp.StatusCode);
                return new(false, resp.StatusCode, null, errCode, errMsg, gateState);
            }
            using var doc = JsonDocument.Parse(rawBody);
            if (doc.RootElement.TryGetProperty("artifact", out var artEl))
            {
                var dto = JsonSerializer.Deserialize<ArtifactDto>(artEl.GetRawText(), JsonOpts);
                return new(true, resp.StatusCode, dto, "", "");
            }
            return new(false, resp.StatusCode, null, "invalid_response", "Missing artifact metadata.");
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            return new(false, HttpStatusCode.ServiceUnavailable, null, "network_error", $"Artifact upload failed: {ex.Message}");
        }
    }

    public async Task<ApiCallResult<List<AuditLogEntry>>> GetAuditLogsAsync(int limit = 50, CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, $"/api/devices/audit-logs?limit={Math.Clamp(limit, 1, 200)}", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("audit_logs", out var arr)
            ? JsonSerializer.Deserialize<List<AuditLogEntry>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public Task<ApiCallResult<ReleaseManifest>> GetLatestReleasesAsync(CancellationToken ct = default) =>
        SendJsonAsync<ReleaseManifest>(HttpMethod.Get, "/api/releases/latest", null, authorize: false, ct);

    public async Task<string?> EnsureFreshAccessTokenAsync(CancellationToken ct = default)
    {
        var secrets = _tokenStore.Load();
        if (!string.IsNullOrWhiteSpace(secrets.AccessToken) &&
            !JwtHelpers.IsTokenExpiringSoon(secrets.AccessToken, TimeSpan.FromSeconds(60)))
        {
            return secrets.AccessToken;
        }

        if (string.IsNullOrWhiteSpace(secrets.RefreshToken))
        {
            return string.IsNullOrWhiteSpace(secrets.AccessToken) ? null : secrets.AccessToken;
        }

        await _refreshLock.WaitAsync(ct);
        try
        {
            secrets = _tokenStore.Load();
            if (!string.IsNullOrWhiteSpace(secrets.AccessToken) &&
                !JwtHelpers.IsTokenExpiringSoon(secrets.AccessToken, TimeSpan.FromSeconds(60)))
            {
                return secrets.AccessToken;
            }

            if (string.IsNullOrWhiteSpace(secrets.RefreshToken)) return null;

            var refreshRes = await RefreshTokensAsync(secrets.RefreshToken, ct);
            if (refreshRes.Ok && refreshRes.Data?.Tokens is { AccessToken.Length: > 0 } next)
            {
                secrets.AccessToken = next.AccessToken;
                if (!string.IsNullOrWhiteSpace(next.RefreshToken))
                {
                    secrets.RefreshToken = next.RefreshToken;
                }
                _tokenStore.Save(secrets);
                return secrets.AccessToken;
            }
            return null;
        }
        finally
        {
            _refreshLock.Release();
        }
    }

    private async Task<ApiCallResult<T>> SendJsonAsync<T>(
        HttpMethod method,
        string path,
        object? body,
        bool authorize,
        CancellationToken ct,
        bool allowDeviceTokenFallback = false,
        bool isRetryAfterRefresh = false)
    {
        var url = BaseUrl + (path.StartsWith('/') ? path : "/" + path);
        using var req = new HttpRequestMessage(method, url);
        if (body != null)
        {
            req.Content = new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json");
        }

        if (authorize)
        {
            var token = await EnsureFreshAccessTokenAsync(ct);
            if (!string.IsNullOrWhiteSpace(token))
            {
                req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            }
            else if (allowDeviceTokenFallback)
            {
                var devTok = _tokenStore.Load().DeviceToken;
                if (!string.IsNullOrWhiteSpace(devTok))
                {
                    req.Headers.TryAddWithoutValidation("X-Device-Token", devTok);
                }
            }
        }

        try
        {
            using var resp = await _http.SendAsync(req, ct);
            var rawBody = await resp.Content.ReadAsStringAsync(ct);

            if (resp.StatusCode == HttpStatusCode.Unauthorized && authorize && !isRetryAfterRefresh)
            {
                var secrets = _tokenStore.Load();
                if (!string.IsNullOrWhiteSpace(secrets.RefreshToken))
                {
                    secrets.AccessToken = "";
                    _tokenStore.Save(secrets);
                    var renewed = await EnsureFreshAccessTokenAsync(ct);
                    if (!string.IsNullOrWhiteSpace(renewed))
                    {
                        return await SendJsonAsync<T>(method, path, body, authorize, ct, allowDeviceTokenFallback, isRetryAfterRefresh: true);
                    }
                }
            }

            if (!resp.IsSuccessStatusCode)
            {
                var (errCode, errMsg, gateState) = ParseErrorBody(rawBody, resp.StatusCode);
                return new(false, resp.StatusCode, default, errCode, errMsg, gateState);
            }

            var parsed = string.IsNullOrWhiteSpace(rawBody)
                ? default
                : JsonSerializer.Deserialize<T>(rawBody, JsonOpts);
            return new(true, resp.StatusCode, parsed, "", "");
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex)
        {
            return new(false, HttpStatusCode.ServiceUnavailable, default, "network_error", $"Could not reach server: {ex.Message}");
        }
    }

    private static (string code, string message, string gateState) ParseErrorBody(string rawBody, HttpStatusCode status)
    {
        if (string.IsNullOrWhiteSpace(rawBody))
        {
            return ("http_error", $"Request failed ({(int)status}).", "");
        }

        try
        {
            using var doc = JsonDocument.Parse(rawBody);
            var root = doc.RootElement;
            string code = root.TryGetProperty("code", out var c) ? c.GetString() ?? ""
                : (root.TryGetProperty("error", out var e) ? e.GetString() ?? "" : "http_error");
            string msg = root.TryGetProperty("message", out var m) ? m.GetString() ?? ""
                : (root.TryGetProperty("error", out var e2) ? e2.GetString() ?? "" : $"Request failed ({(int)status}).");
            string gate = root.TryGetProperty("gate_state", out var g) ? g.GetString() ?? "" : "";
            return (code, msg, gate);
        }
        catch
        {
            return ("http_error", $"Request failed ({(int)status}).", "");
        }
    }
}
