namespace Aiva.Core.Services;

/// <summary>Allowlists and parameter validators shared between executor and tests.</summary>
public static class CommandValidator
{
    private static readonly Dictionary<string, string> AllowedAppsMap = new(StringComparer.OrdinalIgnoreCase)
    {
        ["notepad"] = "notepad.exe",
        ["calc"] = "calc.exe",
        ["calculator"] = "calc.exe",
        ["chrome"] = "chrome.exe",
        ["google chrome"] = "chrome.exe",
        ["browser"] = "chrome.exe",
        ["edge"] = "msedge.exe",
        ["msedge"] = "msedge.exe",
        ["microsoft edge"] = "msedge.exe",
        ["vscode"] = "code.cmd",
        ["code"] = "code.cmd",
        ["visual studio code"] = "code.cmd",
        ["explorer"] = "explorer.exe",
        ["paint"] = "mspaint.exe",
        ["mspaint"] = "mspaint.exe",
        ["taskmgr"] = "taskmgr.exe",
        ["cmd"] = "cmd.exe",
        ["terminal"] = "wt.exe",
        ["powershell"] = "powershell.exe",
        ["spotify"] = "spotify.exe",
        ["apple music"] = "mswindowsmusic:",
        ["applemusic"] = "mswindowsmusic:",
        ["music"] = "mswindowsmusic:"
    };

    public static bool TryResolveAllowedApp(string? appName, out string executableTarget)
    {
        executableTarget = "";
        var clean = (appName ?? "").Trim();
        if (string.IsNullOrEmpty(clean)) return false;
        return AllowedAppsMap.TryGetValue(clean, out executableTarget!);
    }

    public static bool TryValidateHttpUrl(string? rawUrl, out Uri? validatedUri)
    {
        validatedUri = null;
        if (string.IsNullOrWhiteSpace(rawUrl)) return false;
        if (!Uri.TryCreate(rawUrl.Trim(), UriKind.Absolute, out var uri)) return false;
        if (!uri.Scheme.Equals("http", StringComparison.OrdinalIgnoreCase) &&
            !uri.Scheme.Equals("https", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }
        validatedUri = uri;
        return true;
    }

    public static bool RequiresExplicitConfirmation(string action)
    {
        var act = (action ?? "").Trim().ToLowerInvariant();
        return act is "shutdown" or "restart" or "sleep" or "hibernate" or "close_app";
    }

    public static string FormatBytes(long bytes)
    {
        if (bytes < 1024) return $"{bytes} B";
        if (bytes < 1024 * 1024) return $"{bytes / 1024.0:0.0} KB";
        if (bytes < 1024 * 1024 * 1024) return $"{bytes / (1024.0 * 1024.0):0.0} MB";
        return $"{bytes / (1024.0 * 1024.0 * 1024.0):0.00} GB";
    }
}
