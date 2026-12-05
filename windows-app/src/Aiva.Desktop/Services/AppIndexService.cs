using System.Diagnostics;
using System.Text.Json;

namespace Aiva.Desktop.Services;

public sealed record IndexedAppEntry(string Name, string LaunchTarget, string Source);

/// <summary>
/// Dynamically indexes installed Windows applications from Start Menu shortcuts (.lnk)
/// and Store/UWP apps (Get-StartApps AUMIDs -> shell:AppsFolder\AUMID).
/// </summary>
public sealed class AppIndexService
{
    private readonly SemaphoreSlim _refreshLock = new(1, 1);
    private List<IndexedAppEntry> _cache = [];
    private DateTimeOffset _lastIndexed = DateTimeOffset.MinValue;

    public async Task<IndexedAppEntry?> ResolveAsync(string appName, CancellationToken ct = default)
    {
        var query = (appName ?? "").Trim();
        if (string.IsNullOrEmpty(query)) return null;

        await EnsureIndexedAsync(ct);

        // 1. Exact case-insensitive match
        var exact = _cache.FirstOrDefault(e => e.Name.Equals(query, StringComparison.OrdinalIgnoreCase));
        if (exact != null) return exact;

        // 2. Prefix match
        var prefix = _cache.FirstOrDefault(e => e.Name.StartsWith(query, StringComparison.OrdinalIgnoreCase));
        if (prefix != null) return prefix;

        // 3. Substring match (prefer shortest name)
        var contains = _cache
            .Where(e => e.Name.Contains(query, StringComparison.OrdinalIgnoreCase))
            .OrderBy(e => e.Name.Length)
            .FirstOrDefault();
        return contains;
    }

    public async Task<IReadOnlyList<IndexedAppEntry>> ListAllAsync(CancellationToken ct = default)
    {
        await EnsureIndexedAsync(ct);
        return _cache;
    }

    private async Task EnsureIndexedAsync(CancellationToken ct)
    {
        if (_cache.Count > 0 && (DateTimeOffset.UtcNow - _lastIndexed).TotalMinutes < 10)
        {
            return;
        }

        await _refreshLock.WaitAsync(ct);
        try
        {
            if (_cache.Count > 0 && (DateTimeOffset.UtcNow - _lastIndexed).TotalMinutes < 10)
            {
                return;
            }

            var items = new Dictionary<string, IndexedAppEntry>(StringComparer.OrdinalIgnoreCase);

            // 1. Start Menu shortcuts (.lnk / .url)
            var startDirs = new[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs)
            };
            foreach (var dir in startDirs.Where(d => !string.IsNullOrWhiteSpace(d) && Directory.Exists(d)))
            {
                try
                {
                    foreach (var file in Directory.EnumerateFiles(dir, "*.lnk", SearchOption.AllDirectories))
                    {
                        var name = Path.GetFileNameWithoutExtension(file);
                        if (!string.IsNullOrWhiteSpace(name) && !items.ContainsKey(name))
                        {
                            items[name] = new IndexedAppEntry(name, file, "start_menu");
                        }
                    }
                }
                catch
                {
                    // Skip unreadable Start Menu subtrees
                }
            }

            // 2. Get-StartApps (Store/UWP + Win32 AUMIDs)
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "powershell.exe",
                    Arguments = "-NoProfile -NonInteractive -Command \"Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress\"",
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                using var proc = Process.Start(psi);
                if (proc != null)
                {
                    var stdout = await proc.StandardOutput.ReadToEndAsync(ct);
                    await proc.WaitForExitAsync(ct);
                    if (proc.ExitCode == 0 && !string.IsNullOrWhiteSpace(stdout))
                    {
                        using var doc = JsonDocument.Parse(stdout);
                        if (doc.RootElement.ValueKind == JsonValueKind.Array)
                        {
                            foreach (var el in doc.RootElement.EnumerateArray())
                            {
                                var name = el.TryGetProperty("Name", out var n) ? (n.GetString() ?? "").Trim() : "";
                                var appId = el.TryGetProperty("AppID", out var a) ? (a.GetString() ?? "").Trim() : "";
                                if (!string.IsNullOrEmpty(name) && !string.IsNullOrEmpty(appId))
                                {
                                    // Prefer shell:AppsFolder\<AUMID> for Store/packaged apps or if not already indexed
                                    var target = $@"shell:AppsFolder\{appId}";
                                    items.TryAdd(name, new IndexedAppEntry(name, target, "start_apps"));
                                }
                            }
                        }
                    }
                }
            }
            catch
            {
                // Fall back to Start Menu + CommandValidator allowlist
            }

            _cache = [.. items.Values];
            _lastIndexed = DateTimeOffset.UtcNow;
        }
        finally
        {
            _refreshLock.Release();
        }
    }
}
