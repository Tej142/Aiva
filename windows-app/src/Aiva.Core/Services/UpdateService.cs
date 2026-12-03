using System.Security.Cryptography;
using Aiva.Core.Models;

namespace Aiva.Core.Services;

public sealed record UpdateCheckResult(
    bool UpdateAvailable,
    string InstalledVersion,
    ReleasePlatformInfo? RemoteInfo,
    string DownloadUrl,
    string ErrorMessage = "");

public sealed class UpdateService
{
    private readonly IAivaApiClient _api;
    private readonly IConfigStore _config;
    private readonly HttpClient _http;

    public UpdateService(IAivaApiClient api, IConfigStore config, HttpClient http)
    {
        _api = api;
        _config = config;
        _http = http;
    }

    public static bool IsNewerVersion(string? remoteVersion, Version installedVersion)
    {
        if (string.IsNullOrWhiteSpace(remoteVersion)) return false;
        var clean = remoteVersion.Trim().TrimStart('v', 'V').Split('-')[0];
        if (!Version.TryParse(clean, out var parsed)) return false;

        var remoteNorm = new Version(parsed.Major, Math.Max(0, parsed.Minor), Math.Max(0, parsed.Build));
        var localNorm = new Version(installedVersion.Major, Math.Max(0, installedVersion.Minor), Math.Max(0, installedVersion.Build));
        return remoteNorm > localNorm;
    }

    public async Task<UpdateCheckResult> CheckForUpdateAsync(Version installedVersion, CancellationToken ct = default)
    {
        var verStr = $"{installedVersion.Major}.{installedVersion.Minor}.{Math.Max(0, installedVersion.Build)}";
        var res = await _api.GetLatestReleasesAsync(ct);
        if (!res.Ok || res.Data == null || !res.Data.Platforms.TryGetValue("windows", out var win))
        {
            return new UpdateCheckResult(false, verStr, null, "", res.ErrorMessage);
        }

        if (string.IsNullOrWhiteSpace(win.Url))
        {
            return new UpdateCheckResult(false, verStr, win, "", "");
        }

        var baseUrl = AppConfig.NormalizeServerUrl(_config.Load().ServerUrl);
        var fullUrl = win.Url.StartsWith("http", StringComparison.OrdinalIgnoreCase)
            ? win.Url
            : baseUrl + (win.Url.StartsWith('/') ? win.Url : "/" + win.Url);

        bool newer = IsNewerVersion(win.Version, installedVersion);
        return new UpdateCheckResult(newer, verStr, win, fullUrl);
    }

    public async Task<(bool Ok, string FilePath, string Error)> DownloadAndVerifyInstallerAsync(
        string downloadUrl,
        string? expectedSha256,
        string fileName = "AIVA-Setup.exe",
        CancellationToken ct = default)
    {
        if (!CommandValidator.TryValidateHttpUrl(downloadUrl, out var uri) || uri == null)
        {
            return (false, "", "Invalid download URL.");
        }

        var safeName = Path.GetFileName(fileName);
        if (string.IsNullOrWhiteSpace(safeName)) safeName = "AIVA-Setup.exe";
        var targetPath = Path.Combine(Path.GetTempPath(), $"aiva_update_{Guid.NewGuid():N}_{safeName}");

        try
        {
            using var resp = await _http.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!resp.IsSuccessStatusCode)
            {
                return (false, "", $"Download failed ({(int)resp.StatusCode}).");
            }

            await using (var fs = new FileStream(targetPath, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                await resp.Content.CopyToAsync(fs, ct);
            }

            if (!string.IsNullOrWhiteSpace(expectedSha256))
            {
                byte[] hashBytes;
                await using (var checkStream = File.OpenRead(targetPath))
                {
                    hashBytes = await SHA256.HashDataAsync(checkStream, ct);
                }
                var actualHex = Convert.ToHexString(hashBytes).ToLowerInvariant();
                if (!actualHex.Equals(expectedSha256.Trim(), StringComparison.OrdinalIgnoreCase))
                {
                    File.Delete(targetPath);
                    return (false, "", "SHA-256 verification failed. Update aborted.");
                }
            }

            return (true, targetPath, "");
        }
        catch (Exception ex)
        {
            try { if (File.Exists(targetPath)) File.Delete(targetPath); } catch { }
            return (false, "", ex.Message);
        }
    }
}
