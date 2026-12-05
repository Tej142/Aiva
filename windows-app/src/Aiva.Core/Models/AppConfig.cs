namespace Aiva.Core.Models;

/// <summary>Non-secret desktop client settings persisted in LocalApplicationData.</summary>
public sealed class AppConfig
{
    public const string DefaultCloudUrl = "https://aivaserve.duckdns.org";

    public string ServerUrl { get; set; } = DefaultCloudUrl;
    public string UserId { get; set; } = "";
    public string UserEmail { get; set; } = "";
    public string UserName { get; set; } = "";
    public string DeviceId { get; set; } = "";
    public string DeviceName { get; set; } = "";
    public bool StartWithWindows { get; set; } = false;
    public bool RunInBackground { get; set; } = true;
    public bool WakeWordEnabled { get; set; } = true;
    public bool VoiceRepliesEnabled { get; set; } = true;
    public ThemePreference ThemePreference { get; set; } = ThemePreference.Light;
    public string VoicePttHotkey { get; set; } = "Ctrl+Space";

    /// <summary>Normalize and validate server URL, enforcing HTTPS for remote endpoints.</summary>
    public static string NormalizeServerUrl(string? rawUrl, bool allowLocalHttp = true)
    {
        var candidate = (rawUrl ?? "").Trim().TrimEnd('/');
        if (string.IsNullOrWhiteSpace(candidate) ||
            candidate.Contains("aiva-hub", StringComparison.OrdinalIgnoreCase))
        {
            return DefaultCloudUrl;
        }

        if (!Uri.TryCreate(candidate, UriKind.Absolute, out var uri))
        {
            return DefaultCloudUrl;
        }

        if (uri.Scheme.Equals("https", StringComparison.OrdinalIgnoreCase))
        {
            return candidate;
        }

        if (allowLocalHttp &&
            uri.Scheme.Equals("http", StringComparison.OrdinalIgnoreCase) &&
            (uri.IsLoopback || uri.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase)))
        {
            return candidate;
        }

        return DefaultCloudUrl;
    }

    public static string ToWebSocketUrl(string httpBaseUrl, string relativePathWithQuery)
    {
        var normalized = NormalizeServerUrl(httpBaseUrl);
        var wsBase = normalized.StartsWith("https://", StringComparison.OrdinalIgnoreCase)
            ? "wss://" + normalized["https://".Length..]
            : "ws://" + normalized["http://".Length..];

        var path = relativePathWithQuery.StartsWith('/') ? relativePathWithQuery : "/" + relativePathWithQuery;
        return wsBase + path;
    }
}
