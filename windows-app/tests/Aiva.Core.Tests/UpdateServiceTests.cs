using System.Net;
using System.Security.Cryptography;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class UpdateServiceTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_upd_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Fact]
    public async Task CheckForUpdate_DetectsNewerVersionAndVerifiesSha256Download()
    {
        var payload = "FAKE-MSI-OR-SETUP-BINARY"u8.ToArray();
        var expectedHash = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();

        var handler = new StubHttpHandler(req =>
        {
            if (req.RequestUri!.AbsolutePath == "/api/releases/latest")
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    updated_at = "2026-12-03T00:00:00Z",
                    platforms = new
                    {
                        windows = new
                        {
                            platform = "windows",
                            version = "1.2.0",
                            filename = "AIVA-Setup.exe",
                            url = "/downloads/AIVA-Setup.exe",
                            size_bytes = payload.Length,
                            size_human = "1.0 KB",
                            sha256 = expectedHash,
                            release_date = "2026-12-03"
                        }
                    }
                }));
            }
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new ByteArrayContent(payload)
            });
        });

        var cfgStore = new ConfigStore(_tempDir);
        var http = new HttpClient(handler);
        var api = new AivaApiClient(http, cfgStore, new DpapiTokenStore(_tempDir));
        var updater = new UpdateService(api, cfgStore, http);

        var check = await updater.CheckForUpdateAsync(new Version(1, 0, 0));
        Assert.True(check.UpdateAvailable);
        Assert.Equal("https://aivaserve.duckdns.org/downloads/AIVA-Setup.exe", check.DownloadUrl);

        var (ok, path, err) = await updater.DownloadAndVerifyInstallerAsync(check.DownloadUrl, expectedHash);
        Assert.True(ok, err);
        Assert.True(File.Exists(path));
        File.Delete(path);

        var (badOk, _, badErr) = await updater.DownloadAndVerifyInstallerAsync(check.DownloadUrl, new string('0', 64));
        Assert.False(badOk);
        Assert.Contains("SHA-256", badErr);
    }
}
