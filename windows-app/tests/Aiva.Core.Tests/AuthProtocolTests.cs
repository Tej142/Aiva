using System.Net;
using System.Text;
using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

internal sealed class StubHttpHandler : HttpMessageHandler
{
    private readonly Func<HttpRequestMessage, Task<HttpResponseMessage>> _handler;
    public List<(HttpMethod Method, string Path, string Body, string? Auth)> Requests { get; } = [];

    public StubHttpHandler(Func<HttpRequestMessage, Task<HttpResponseMessage>> handler) => _handler = handler;

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        var body = request.Content != null ? await request.Content.ReadAsStringAsync(cancellationToken) : "";
        Requests.Add((request.Method, request.RequestUri?.PathAndQuery ?? "", body, request.Headers.Authorization?.Parameter));
        return await _handler(request);
    }

    public static HttpResponseMessage Json(HttpStatusCode code, object payload) =>
        new(code) { Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json") };
}

public sealed class AuthProtocolTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_auth_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Fact]
    public async Task OtpSignIn_StoresEncryptedTokensAndRegistersWindowsDevice()
    {
        var futureJwt = MakeFakeJwt(DateTimeOffset.UtcNow.AddDays(10).ToUnixTimeSeconds());
        var handler = new StubHttpHandler(req =>
        {
            var path = req.RequestUri!.AbsolutePath;
            return path switch
            {
                "/api/auth/verify-otp" => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    message = "Verification successful.",
                    user = new { id = "u-1", email = "user@example.com", name = "AIVA User", gate_state = "active" },
                    tokens = new { access_token = futureJwt, refresh_token = "ref-1", token_type = "Bearer", expires_in = 2592000 }
                })),
                "/api/devices/register" => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    device = new { id = "dev-99", name = "MY-PC", platform = "windows", app_version = "1.0.0" },
                    device_token = "aiva_dev_abc123"
                })),
                _ => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.NotFound, new { error = "not_found" }))
            };
        });

        var cfgStore = new ConfigStore(_tempDir);
        var tokStore = new DpapiTokenStore(_tempDir);
        var api = new AivaApiClient(new HttpClient(handler), cfgStore, tokStore);
        var session = new AuthSessionService(api, tokStore, cfgStore);

        var res = await session.CompleteOtpSignInAsync("user@example.com", "123456");
        Assert.True(res.Ok);
        Assert.Equal(AuthSessionState.Active, session.State);

        var secrets = tokStore.Load();
        Assert.Equal(futureJwt, secrets.AccessToken);
        Assert.Equal("ref-1", secrets.RefreshToken);
        Assert.Equal("aiva_dev_abc123", secrets.DeviceToken);
        Assert.Equal("dev-99", cfgStore.Load().DeviceId);
    }

    [Fact]
    public async Task WrongOtp_ReturnsErrorAndLeavesTokenStoreEmpty()
    {
        var handler = new StubHttpHandler(_ => Task.FromResult(
            StubHttpHandler.Json(HttpStatusCode.BadRequest, new { status = "error", message = "Invalid verification code." })));

        var cfgStore = new ConfigStore(_tempDir);
        var tokStore = new DpapiTokenStore(_tempDir);
        var session = new AuthSessionService(new AivaApiClient(new HttpClient(handler), cfgStore, tokStore), tokStore, cfgStore);

        var res = await session.CompleteOtpSignInAsync("user@example.com", "000000");
        Assert.False(res.Ok);
        Assert.Equal("Invalid verification code.", res.ErrorMessage);
        Assert.Equal(AuthSessionState.SignedOut, session.State);
        Assert.Equal("", tokStore.Load().AccessToken);
    }

    [Fact]
    public async Task ExpiredAccessToken_AutomaticallyRefreshesViaRefreshEndpoint()
    {
        var expiredJwt = MakeFakeJwt(DateTimeOffset.UtcNow.AddMinutes(-10).ToUnixTimeSeconds());
        var freshJwt = MakeFakeJwt(DateTimeOffset.UtcNow.AddHours(12).ToUnixTimeSeconds());

        var handler = new StubHttpHandler(req =>
        {
            return req.RequestUri!.AbsolutePath switch
            {
                "/api/auth/refresh" => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    tokens = new { access_token = freshJwt, refresh_token = "ref-rotated", token_type = "Bearer", expires_in = 2592000 }
                })),
                "/api/devices" => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    devices = new[] { new { id = "dev-1", name = "Laptop", platform = "windows", status = "online", is_online = true } }
                })),
                _ => Task.FromResult(StubHttpHandler.Json(HttpStatusCode.NotFound, new { }))
            };
        });

        var cfgStore = new ConfigStore(_tempDir);
        var tokStore = new DpapiTokenStore(_tempDir);
        tokStore.Save(new AuthSecretsSnapshot { AccessToken = expiredJwt, RefreshToken = "ref-old", DeviceToken = "dev-tok" });

        var api = new AivaApiClient(new HttpClient(handler), cfgStore, tokStore);
        var devRes = await api.GetDevicesAsync();

        Assert.True(devRes.Ok);
        Assert.Single(devRes.Data!);
        Assert.Equal(freshJwt, tokStore.Load().AccessToken);
        Assert.Equal("ref-rotated", tokStore.Load().RefreshToken);
    }

    private static string MakeFakeJwt(long expUnix)
    {
        var h = Base64Url("""{"alg":"HS256","typ":"JWT"}""");
        var p = Base64Url($"{{\"sub\":\"u-1\",\"exp\":{expUnix}}}");
        return $"{h}.{p}.sig";
    }

    private static string Base64Url(string text) =>
        Convert.ToBase64String(Encoding.UTF8.GetBytes(text)).TrimEnd('=').Replace('+', '-').Replace('/', '_');
}
