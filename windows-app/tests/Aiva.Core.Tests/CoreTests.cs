using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class CoreTests
{
    [Fact]
    public void AppConfig_NormalizesUrlsSafely()
    {
        Assert.Equal(AppConfig.DefaultCloudUrl, AppConfig.NormalizeServerUrl(null));
        Assert.Equal(AppConfig.DefaultCloudUrl, AppConfig.NormalizeServerUrl("https://aiva-hub.example.com"));
        Assert.Equal(AppConfig.DefaultCloudUrl, AppConfig.NormalizeServerUrl("http://remote-insecure.example.com", allowLocalHttp: true));
        Assert.Equal("http://127.0.0.1:5000", AppConfig.NormalizeServerUrl("http://127.0.0.1:5000/", allowLocalHttp: true));
        Assert.Equal(AppConfig.DefaultCloudUrl, AppConfig.NormalizeServerUrl("http://127.0.0.1:5000", allowLocalHttp: false));
        Assert.Equal("wss://aivaserve.duckdns.org/ws/device?token=abc", AppConfig.ToWebSocketUrl("https://aivaserve.duckdns.org", "/ws/device?token=abc"));
    }

    [Fact]
    public void DpapiTokenStore_EncryptsAndRoundTripsSecrets()
    {
        var tempDir = Path.Combine(Path.GetTempPath(), "aiva_dpapi_test_" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new DpapiTokenStore(tempDir);
            var snapshot = new AuthSecretsSnapshot
            {
                AccessToken = "jwt.secret.token",
                RefreshToken = "refresh-64-hex",
                DeviceToken = "aiva_dev_123456"
            };
            store.Save(snapshot);

            var rawFile = File.ReadAllText(Path.Combine(tempDir, "tokens.dpapi"));
            Assert.DoesNotContain("jwt.secret.token", rawFile);
            Assert.DoesNotContain("aiva_dev_123456", rawFile);

            var loaded = store.Load();
            Assert.Equal(snapshot.AccessToken, loaded.AccessToken);
            Assert.Equal(snapshot.RefreshToken, loaded.RefreshToken);
            Assert.Equal(snapshot.DeviceToken, loaded.DeviceToken);

            store.Clear();
            var cleared = store.Load();
            Assert.Equal("", cleared.AccessToken);
            Assert.Equal("", cleared.DeviceToken);
        }
        finally
        {
            if (Directory.Exists(tempDir))
            {
                Directory.Delete(tempDir, recursive: true);
            }
        }
    }

    [Fact]
    public void ConfigStore_RoundTripsConfig()
    {
        var tempDir = Path.Combine(Path.GetTempPath(), "aiva_cfg_test_" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new ConfigStore(tempDir);
            var cfg = new AppConfig
            {
                UserEmail = "test@example.com",
                UserName = "Charan",
                ThemePreference = ThemePreference.Dark,
                StartWithWindows = true
            };
            store.Save(cfg);

            var loaded = store.Load();
            Assert.Equal("test@example.com", loaded.UserEmail);
            Assert.Equal("Charan", loaded.UserName);
            Assert.Equal(ThemePreference.Dark, loaded.ThemePreference);
            Assert.True(loaded.StartWithWindows);
        }
        finally
        {
            if (Directory.Exists(tempDir))
            {
                Directory.Delete(tempDir, recursive: true);
            }
        }
    }
}
