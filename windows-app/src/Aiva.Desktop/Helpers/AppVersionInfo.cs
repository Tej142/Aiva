using System.Reflection;

namespace Aiva.Desktop.Helpers;

public static class AppVersionInfo
{
    public static Version VersionObject { get; } = ResolveVersion();

    public static string ShortVersion { get; } = FormatShortVersion(VersionObject);

    public static string AppDisplayName { get; } = $"AIVA {ShortVersion}";

    private static Version ResolveVersion()
    {
        var raw = Assembly.GetExecutingAssembly().GetName().Version ?? new Version(1, 1, 0);
        return new Version(raw.Major, Math.Max(0, raw.Minor), Math.Max(0, raw.Build));
    }

    private static string FormatShortVersion(Version v) =>
        v.Build > 0 ? $"{v.Major}.{v.Minor}.{v.Build}" : $"{v.Major}.{v.Minor}";
}
