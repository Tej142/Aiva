using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using NAudio.CoreAudioApi;
using Windows.ApplicationModel.DataTransfer;
using Windows.UI.Notifications;

namespace Aiva.Desktop.Services;

/// <summary>
/// Native Windows API implementation of AIVA device control commands.
/// Every command validates capability permissions, lock state, path/app allowlists,
/// and prompts explicitly via UI dispatcher for destructive actions.
/// </summary>
public sealed partial class WindowsCommandExecutor : IDeviceCommandExecutor
{
    private readonly PermissionsStore _perms;
    private readonly Func<string, string, Task<bool>> _confirmAsync;
    private readonly Action<Action> _dispatchToUi;
    private readonly Action<string, string>? _showBalloonFallback;
    private readonly ILockStateProvider _lockState;
    private readonly IAivaApiClient? _api;

    public bool IsPaused { get; set; }

    public WindowsCommandExecutor(
        PermissionsStore perms,
        Func<string, string, Task<bool>> confirmAsync,
        Action<Action> dispatchToUi,
        Action<string, string>? showBalloonFallback = null,
        ILockStateProvider? lockState = null,
        IAivaApiClient? apiClient = null)
    {
        _perms = perms;
        _confirmAsync = confirmAsync;
        _dispatchToUi = dispatchToUi;
        _showBalloonFallback = showBalloonFallback;
        _lockState = lockState ?? new WindowsLockStateMonitor(subscribeSystemEvents: true);
        _api = apiClient;
    }

    public Dictionary<string, object?> GetHeartbeatState()
    {
        Dictionary<string, object?>? battery = null;
        if (GetSystemPowerStatus(out var pwr) && pwr.BatteryFlag != 128 && pwr.BatteryLifePercent <= 100)
        {
            battery = new()
            {
                ["percent"] = (int)pwr.BatteryLifePercent,
                ["charging"] = pwr.ACLineStatus == 1
            };
        }
        return new()
        {
            ["locked"] = _lockState.IsLocked,
            ["paused"] = IsPaused,
            ["battery"] = battery
        };
    }

    public async Task<CommandExecutionResult> ExecuteAsync(string action, JsonElement p, CancellationToken ct = default)
    {
        if (IsPaused)
        {
            return new("denied", new()
            {
                ["error"] = "control_paused",
                ["message"] = "Device control is paused by user from the system tray."
            }, ErrorCode: "CONTROL_PAUSED");
        }

        var act = (action ?? "").Trim().ToLowerInvariant();
        if (!_perms.IsActionPermitted(act))
        {
            return new("denied", new()
            {
                ["error"] = "permission_denied",
                ["message"] = $"Action '{action}' is blocked because its capability group is disabled in Settings."
            }, ErrorCode: "PERMISSION_DENIED");
        }

        if (_lockState.IsLocked && act is "screenshot" or "take_screenshot" or "type_text" or "press_key" or "hotkey"
            or "vision_click" or "vision_type" or "uia_find" or "uia_invoke")
        {
            return new("error", new()
            {
                ["error"] = "pc_locked",
                ["message"] = "Your laptop is locked. Unlock it first."
            }, ErrorCode: "PC_LOCKED");
        }

        try
        {
            return act switch
            {
                "open_url" => ExecuteOpenUrl(p),
                "open_app" => ExecuteOpenApp(p),
                "close_app" => await ExecuteCloseAppAsync(p),
                "list_running_apps" => ExecuteListRunningApps(),
                "media_play_pause" => SendMediaKey(0xB3, "Media playback toggled."),
                "media_next" => SendMediaKey(0xB0, "Next track triggered."),
                "media_prev" => SendMediaKey(0xB1, "Previous track triggered."),
                "volume_mute" => ExecuteVolumeMute(),
                "volume_set" or "set_volume" => ExecuteVolumeSet(p),
                "brightness_set" or "set_brightness" => await ExecuteBrightnessSetAsync(p, ct),
                "type_text" => await ExecuteTypeTextAsync(p),
                "press_key" => ExecutePressKey(p),
                "hotkey" => ExecuteHotkey(p),
                "clipboard_get" or "get_clipboard" => await ExecuteClipboardGetAsync(),
                "clipboard_set" or "set_clipboard" => await ExecuteClipboardSetAsync(p),
                "show_toast" or "show_notification" => ExecuteShowToast(p),
                "list_monitors" => ExecuteListMonitors(),
                "screenshot" or "take_screenshot" => await ExecuteScreenshotAsync(p, ct),
                "lock_screen" => ExecuteLockScreen(),
                "sleep" or "hibernate" or "restart" or "shutdown" => await ExecutePowerAsync(act),
                "get_device_info" or "system_info" or "get_system_status" => ExecuteGetDeviceInfo(),
                "list_files" => ExecuteListFiles(p),
                "search_files" => ExecuteSearchFiles(p),
                "open_folder" => ExecuteOpenFolder(p),
                "open_file" => ExecuteOpenFile(p),
                "send_file" => await ExecuteSendFileAsync(p, ct),
                _ => new("error", new() { ["message"] = $"Unsupported action: '{action}'" }, ErrorCode: "TOOL_NOT_AVAILABLE")
            };
        }
        catch (Win32Exception w32) when (w32.NativeErrorCode is 740 or 5)
        {
            return new("error", new()
            {
                ["error"] = "elevation_required",
                ["message"] = "This action requires administrator approval (UAC) on the PC. Please approve or complete it directly on your laptop."
            }, ErrorCode: "ELEVATION_REQUIRED");
        }
        catch (UnauthorizedAccessException)
        {
            return new("error", new()
            {
                ["error"] = "elevation_required",
                ["message"] = "Access denied or UAC elevation required on the PC. Please approve or perform it directly on your laptop."
            }, ErrorCode: "ELEVATION_REQUIRED");
        }
        catch (Exception ex)
        {
            return new("error", new()
            {
                ["error"] = ex.Message,
                ["message"] = $"Execution error: {ex.Message}"
            }, ErrorCode: "EXECUTION_ERROR");
        }
    }

    private static CommandExecutionResult ExecuteOpenUrl(JsonElement p)
    {
        var rawUrl = GetStr(p, "url");
        if (!CommandValidator.TryValidateHttpUrl(rawUrl, out var uri) || uri == null)
        {
            return new("error", new() { ["message"] = "Invalid URL. Only HTTP and HTTPS protocols are permitted." });
        }

        Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
        return new("success", new() { ["message"] = $"Opened URL: {uri.AbsoluteUri}" });
    }

    private static CommandExecutionResult ExecuteOpenApp(JsonElement p)
    {
        var appName = GetStr(p, "app_name");
        if (!CommandValidator.TryResolveAllowedApp(appName, out var target))
        {
            return new("error", new() { ["message"] = $"Application '{appName}' is not in the permitted apps allowlist." });
        }

        Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
        return new("success", new() { ["message"] = $"{appName} opened successfully." });
    }

    private async Task<CommandExecutionResult> ExecuteCloseAppAsync(JsonElement p)
    {
        var appName = GetStr(p, "app_name");
        if (!CommandValidator.TryResolveAllowedApp(appName, out var exeTarget))
        {
            return new("error", new() { ["message"] = $"Cannot close unknown application '{appName}'." });
        }

        bool allowed = await _confirmAsync("Confirm Close Application", $"AIVA wants to close {appName}. Allow this?");
        if (!allowed)
        {
            return new("denied", new() { ["message"] = $"Closing '{appName}' was declined by user." });
        }

        var procName = exeTarget.Replace(".exe", "", StringComparison.OrdinalIgnoreCase)
                                .Replace(".cmd", "", StringComparison.OrdinalIgnoreCase);
        int killed = 0;
        foreach (var proc in Process.GetProcessesByName(procName))
        {
            try
            {
                proc.Kill(entireProcessTree: true);
                killed++;
            }
            catch
            {
                // Best effort per process instance
            }
        }
        return new("success", new() { ["message"] = killed > 0 ? $"Closed {appName}." : $"No running instance of {appName} found." });
    }

    private static CommandExecutionResult ExecuteListRunningApps()
    {
        var apps = Process.GetProcesses()
            .Where(pr => !string.IsNullOrWhiteSpace(pr.MainWindowTitle))
            .Select(pr => new Dictionary<string, object?>
            {
                ["name"] = pr.ProcessName,
                ["title"] = pr.MainWindowTitle
            })
            .Take(60)
            .ToList();

        return new("success", new() { ["apps"] = apps, ["message"] = $"Found {apps.Count} open windows." });
    }

    private static CommandExecutionResult SendMediaKey(byte vk, string msg)
    {
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        keybd_event(vk, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        return new("success", new() { ["message"] = msg });
    }

    private static CommandExecutionResult ExecuteVolumeMute()
    {
        using var enumerator = new MMDeviceEnumerator();
        using var device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
        bool nextMute = !device.AudioEndpointVolume.Mute;
        device.AudioEndpointVolume.Mute = nextMute;
        return new("success", new() { ["muted"] = nextMute, ["message"] = nextMute ? "Volume muted." : "Volume unmuted." });
    }

    private static CommandExecutionResult ExecuteVolumeSet(JsonElement p)
    {
        using var enumerator = new MMDeviceEnumerator();
        using var device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
        float current = device.AudioEndpointVolume.MasterVolumeLevelScalar * 100f;

        if (TryGetDouble(p, "level", out var targetLevel))
        {
            var clamped = Math.Clamp((float)targetLevel, 0f, 100f);
            device.AudioEndpointVolume.Mute = false;
            device.AudioEndpointVolume.MasterVolumeLevelScalar = clamped / 100f;
            return new("success", new() { ["level"] = (int)Math.Round(clamped), ["message"] = $"Volume set to {Math.Round(clamped)}%." });
        }

        double delta = TryGetDouble(p, "delta", out var d) ? Math.Clamp(d, -100, 100) : 10;
        float updated = Math.Clamp(current + (float)delta, 0f, 100f);
        device.AudioEndpointVolume.Mute = false;
        device.AudioEndpointVolume.MasterVolumeLevelScalar = updated / 100f;
        var verb = delta >= 0 ? $"increased to {Math.Round(updated)}%" : $"decreased to {Math.Round(updated)}%";
        return new("success", new() { ["level"] = (int)Math.Round(updated), ["message"] = $"Volume {verb}." });
    }

    private static async Task<CommandExecutionResult> ExecuteBrightnessSetAsync(JsonElement p, CancellationToken ct)
    {
        if (!TryGetDouble(p, "level", out var level))
        {
            return new("error", new() { ["message"] = "Brightness level (0-100) is required." });
        }

        int pct = Math.Clamp((int)Math.Round(level), 5, 100);
        var psi = new ProcessStartInfo
        {
            FileName = "powershell.exe",
            Arguments = $"-NoProfile -NonInteractive -Command \"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods) | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={pct}}}\"",
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardError = true
        };
        using var proc = Process.Start(psi);
        if (proc != null)
        {
            await proc.WaitForExitAsync(ct);
            if (proc.ExitCode == 0)
            {
                return new("success", new() { ["level"] = pct, ["message"] = $"Screen brightness set to {pct}%." });
            }
        }
        return new("error", new() { ["message"] = "Display brightness adjustment is not supported on this monitor." });
    }

    private async Task<CommandExecutionResult> ExecuteTypeTextAsync(JsonElement p)
    {
        var text = GetStr(p, "text");
        if (string.IsNullOrEmpty(text))
        {
            return new("error", new() { ["message"] = "No text provided." });
        }

        await RunOnUiAsync(() =>
        {
            var dp = new DataPackage();
            dp.SetText(text);
            Clipboard.SetContent(dp);
            Clipboard.Flush();
        });
        await Task.Delay(50);

        // Send Ctrl+V
        keybd_event(0x11, 0, 0, UIntPtr.Zero); // VK_CONTROL
        keybd_event(0x56, 0, 0, UIntPtr.Zero); // V
        keybd_event(0x56, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        keybd_event(0x11, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        return new("success", new() { ["message"] = "Text typed on active window." });
    }

    private static CommandExecutionResult ExecutePressKey(JsonElement p)
    {
        var key = (GetStr(p, "key") ?? "enter").Trim().ToLowerInvariant();
        byte vk = key switch
        {
            "enter" or "return" => 0x0D,
            "tab" => 0x09,
            "escape" or "esc" => 0x1B,
            "space" => 0x20,
            "backspace" => 0x08,
            "up" => 0x26,
            "down" => 0x28,
            _ => 0x0D
        };
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        keybd_event(vk, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        return new("success", new() { ["message"] = $"Pressed key: {key}" });
    }

    private static CommandExecutionResult ExecuteHotkey(JsonElement p)
    {
        var keys = new List<string>();
        if (p.ValueKind == JsonValueKind.Object && p.TryGetProperty("keys", out var arr) && arr.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in arr.EnumerateArray())
            {
                var k = item.GetString()?.Trim().ToLowerInvariant();
                if (!string.IsNullOrEmpty(k)) keys.Add(k);
            }
        }

        var combo = string.Join("+", keys);
        (byte mod, byte key)? allowed = combo switch
        {
            "ctrl+c" => (0x11, (byte)'C'),
            "ctrl+v" => (0x11, (byte)'V'),
            "ctrl+a" => (0x11, (byte)'A'),
            "ctrl+z" => (0x11, (byte)'Z'),
            "alt+tab" => (0x12, 0x09),
            "win+d" => (0x5B, (byte)'D'),
            _ => null
        };
        if (allowed == null)
        {
            return new("denied", new() { ["message"] = $"Hotkey '{combo}' is not allowlisted." });
        }

        keybd_event(allowed.Value.mod, 0, 0, UIntPtr.Zero);
        keybd_event(allowed.Value.key, 0, 0, UIntPtr.Zero);
        keybd_event(allowed.Value.key, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        keybd_event(allowed.Value.mod, 0, KEYEVENTF_KEYUP, UIntPtr.Zero);
        return new("success", new() { ["message"] = $"Executed hotkey {combo}." });
    }

    private async Task<CommandExecutionResult> ExecuteClipboardGetAsync()
    {
        string text = "";
        await RunOnUiAsync(async () =>
        {
            var view = Clipboard.GetContent();
            if (view.Contains(StandardDataFormats.Text))
            {
                text = await view.GetTextAsync();
            }
        });
        return new("success", new() { ["text"] = text, ["message"] = string.IsNullOrEmpty(text) ? "Clipboard is empty." : "Read clipboard text." });
    }

    private async Task<CommandExecutionResult> ExecuteClipboardSetAsync(JsonElement p)
    {
        var text = GetStr(p, "text") ?? "";
        await RunOnUiAsync(() =>
        {
            var dp = new DataPackage();
            dp.SetText(text);
            Clipboard.SetContent(dp);
            Clipboard.Flush();
        });
        return new("success", new() { ["message"] = "Copied text to clipboard." });
    }

    private CommandExecutionResult ExecuteShowToast(JsonElement p)
    {
        var title = GetStr(p, "title") ?? "AIVA";
        var body = GetStr(p, "message") ?? GetStr(p, "body") ?? "";
        try
        {
            var xml = ToastNotificationManager.GetTemplateContent(ToastTemplateType.ToastText02);
            var nodes = xml.GetElementsByTagName("text");
            if (nodes.Count > 0) nodes[0].AppendChild(xml.CreateTextNode(title));
            if (nodes.Count > 1) nodes[1].AppendChild(xml.CreateTextNode(body));
            ToastNotificationManager.CreateToastNotifier("AIVA.Desktop").Show(new ToastNotification(xml));
            return new("success", new() { ["message"] = "Toast notification displayed." });
        }
        catch
        {
            _showBalloonFallback?.Invoke(title, body);
            return new("success", new() { ["message"] = "Tray notification displayed." });
        }
    }

    private static CommandExecutionResult ExecuteListMonitors()
    {
        var monitors = ScreenCaptureService.ListMonitors();
        var items = monitors.Select(m => new Dictionary<string, object?>
        {
            ["index"] = m.Index,
            ["device_name"] = m.DeviceName,
            ["is_primary"] = m.IsPrimary,
            ["left"] = m.Left,
            ["top"] = m.Top,
            ["width"] = m.Width,
            ["height"] = m.Height,
            ["dpi_x"] = m.DpiX,
            ["dpi_y"] = m.DpiY,
            ["scale"] = m.Scale
        }).ToList();
        return new("success", new()
        {
            ["monitors"] = items,
            ["count"] = items.Count,
            ["message"] = $"Detected {items.Count} monitor(s)."
        });
    }

    private async Task<CommandExecutionResult> ExecuteScreenshotAsync(JsonElement p, CancellationToken ct)
    {
        var monitor = GetStr(p, "monitor") ?? "primary";
        var cap = await ScreenCaptureService.CaptureAsync(monitor);
        if (!cap.Success || cap.JpegBytes == null)
        {
            return new("error", new()
            {
                ["message"] = cap.Warning ?? "Failed to capture screenshot.",
                ["monitor"] = cap.MonitorLabel
            }, ErrorCode: cap.ErrorCode ?? "CAPTURE_FAILED");
        }

        if (_api != null)
        {
            var filename = $"screenshot_{DateTimeOffset.UtcNow:yyyyMMdd_HHmmss}.jpg";
            var upRes = await _api.UploadArtifactAsync(cap.JpegBytes, filename, "image/jpeg", ct);
            if (upRes.Ok && upRes.Data != null)
            {
                return new("success", new()
                {
                    ["message"] = $"Screenshot captured ({cap.MonitorLabel}, {cap.Width}x{cap.Height}).",
                    ["width"] = cap.Width,
                    ["height"] = cap.Height,
                    ["monitor"] = cap.MonitorLabel,
                    ["artifact_id"] = upRes.Data.Id
                }, Artifacts: [upRes.Data]);
            }
        }

        return new("success", new()
        {
            ["message"] = $"Screenshot captured ({cap.MonitorLabel}, {cap.Width}x{cap.Height}).",
            ["width"] = cap.Width,
            ["height"] = cap.Height,
            ["monitor"] = cap.MonitorLabel,
            ["screenshot_base64"] = Convert.ToBase64String(cap.JpegBytes)
        });
    }

    private static CommandExecutionResult ExecuteLockScreen()
    {
        LockWorkStation();
        return new("success", new() { ["message"] = "Laptop locked." });
    }

    private async Task<CommandExecutionResult> ExecutePowerAsync(string act)
    {
        var contactWarn = act is "sleep" or "hibernate" or "shutdown"
            ? " AIVA will lose contact with this PC until it wakes or boots back up (consider Restart instead)."
            : "";
        bool allowed = await _confirmAsync($"Confirm {act.ToUpperInvariant()}", $"AIVA is requesting to {act} this PC.{contactWarn} Proceed?");
        if (!allowed)
        {
            return new("denied", new() { ["message"] = $"Action '{act}' was declined by user." }, ErrorCode: "USER_DENIED");
        }

        switch (act)
        {
            case "shutdown":
                Process.Start(new ProcessStartInfo("shutdown.exe", "/s /t 5") { CreateNoWindow = true, UseShellExecute = false });
                break;
            case "restart":
                Process.Start(new ProcessStartInfo("shutdown.exe", "/r /t 5") { CreateNoWindow = true, UseShellExecute = false });
                break;
            case "sleep":
                SetSuspendState(false, true, false);
                break;
            case "hibernate":
                SetSuspendState(true, true, false);
                break;
        }
        return new("success", new() { ["message"] = $"Initiated {act}." });
    }

    private CommandExecutionResult ExecuteGetDeviceInfo()
    {
        var mem = new MEMORYSTATUSEX { dwLength = (uint)Marshal.SizeOf<MEMORYSTATUSEX>() };
        GlobalMemoryStatusEx(ref mem);
        double totalGb = Math.Round(mem.ullTotalPhys / (1024.0 * 1024.0 * 1024.0), 1);
        double freeGb = mem.ullAvailPhys / (1024.0 * 1024.0 * 1024.0);
        double usedGb = Math.Round(totalGb - freeGb, 1);

        Dictionary<string, object?>? battery = null;
        if (GetSystemPowerStatus(out var pwr) && pwr.BatteryFlag != 128 && pwr.BatteryLifePercent <= 100)
        {
            battery = new()
            {
                ["percent"] = (int)pwr.BatteryLifePercent,
                ["charging"] = pwr.ACLineStatus == 1
            };
        }

        var monitors = ScreenCaptureService.ListMonitors();
        bool locked = _lockState.IsLocked;
        double uptimeHours = Math.Round(Environment.TickCount64 / 3_600_000.0, 1);
        var batMsg = battery != null ? $" Battery: {battery["percent"]}%{(true.Equals(battery["charging"]) ? " (charging)" : "")}." : "";
        var lockMsg = locked ? " Screen is locked." : " Screen is unlocked.";
        return new("success", new()
        {
            ["hostname"] = Environment.MachineName,
            ["platform"] = "win32",
            ["locked"] = locked,
            ["paused"] = IsPaused,
            ["monitors_count"] = monitors.Count,
            ["uptime_hours"] = uptimeHours,
            ["cpu_cores"] = Environment.ProcessorCount,
            ["memory_used_gb"] = usedGb,
            ["memory_total_gb"] = totalGb,
            ["battery"] = battery,
            ["message"] = $"{Environment.MachineName}: {usedGb:0.0}/{totalGb:0.0} GB RAM used, uptime {uptimeHours:0.0}h.{batMsg}{lockMsg}"
        });
    }

    private CommandExecutionResult ExecuteListFiles(JsonElement p)
    {
        var hint = GetStr(p, "path") ?? GetStr(p, "folder") ?? "downloads";
        var folder = _perms.ResolveSafeFolder(hint);
        if (folder == null || !Directory.Exists(folder))
        {
            return new("error", new() { ["message"] = $"Folder '{hint}' was not found or is outside allowed user directories." });
        }

        var query = (GetStr(p, "query") ?? "").Trim().ToLowerInvariant();
        var sort = (GetStr(p, "sort") ?? "recent").Trim().ToLowerInvariant();
        bool includeDirs = GetBool(p, "include_dirs", false);
        int limit = Math.Clamp(GetInt(p, "limit", 15), 1, 50);

        var items = new List<Dictionary<string, object?>>();
        var dirInfo = new DirectoryInfo(folder);
        foreach (var entry in dirInfo.EnumerateFileSystemInfos())
        {
            bool isDir = entry is DirectoryInfo;
            if (isDir && !includeDirs) continue;
            if (PermissionsStore.IsSensitiveEntry(entry.Name, entry.FullName)) continue;
            if (!string.IsNullOrEmpty(query) && !entry.Name.Contains(query, StringComparison.OrdinalIgnoreCase)) continue;

            long sizeBytes = entry is FileInfo fi ? fi.Length : 0;
            long modMs = new DateTimeOffset(entry.LastWriteTimeUtc).ToUnixTimeMilliseconds();
            items.Add(new()
            {
                ["name"] = entry.Name,
                ["path"] = entry.FullName,
                ["is_dir"] = isDir,
                ["ext"] = isDir ? "" : entry.Extension,
                ["size_bytes"] = sizeBytes,
                ["size_human"] = isDir ? "Folder" : CommandValidator.FormatBytes(sizeBytes),
                ["modified_ms"] = modMs,
                ["modified_iso"] = entry.LastWriteTimeUtc.ToString("O")
            });
        }

        IEnumerable<Dictionary<string, object?>> sorted = sort switch
        {
            "name" => items.OrderBy(x => x["name"]?.ToString(), StringComparer.OrdinalIgnoreCase),
            "size" => items.OrderByDescending(x => Convert.ToInt64(x["size_bytes"] ?? 0L)),
            _ => items.OrderByDescending(x => Convert.ToInt64(x["modified_ms"] ?? 0L))
        };

        var list = sorted.ToList();
        var sliced = list.Take(limit).ToList();
        return new("success", new()
        {
            ["folder"] = folder,
            ["total_matched"] = list.Count,
            ["files"] = sliced,
            ["message"] = $"Showing {sliced.Count} of {list.Count} items in {folder}."
        });
    }

    private CommandExecutionResult ExecuteSearchFiles(JsonElement p)
    {
        var query = (GetStr(p, "query") ?? "").Trim();
        if (string.IsNullOrEmpty(query))
        {
            return new("error", new() { ["message"] = "Provide a filename keyword to search." });
        }

        int limit = Math.Clamp(GetInt(p, "limit", 15), 1, 40);
        var folderHint = GetStr(p, "folder");
        var roots = !string.IsNullOrWhiteSpace(folderHint)
            ? new[] { _perms.ResolveSafeFolder(folderHint) }
            : new[]
            {
                _perms.ResolveSafeFolder("downloads"),
                _perms.ResolveSafeFolder("desktop"),
                _perms.ResolveSafeFolder("documents")
            };

        var matches = new List<Dictionary<string, object?>>();
        foreach (var root in roots.Where(r => r != null && Directory.Exists(r))!)
        {
            SearchDirBounded(new DirectoryInfo(root!), query, depth: 0, maxDepth: 2, matches);
            if (matches.Count >= 120) break;
        }

        var ordered = matches.OrderByDescending(x => Convert.ToInt64(x["modified_ms"] ?? 0L)).ToList();
        var sliced = ordered.Take(limit).ToList();
        return new("success", new()
        {
            ["query"] = query,
            ["total_matched"] = ordered.Count,
            ["files"] = sliced,
            ["message"] = $"Found {ordered.Count} file(s) matching '{query}'."
        });
    }

    private static void SearchDirBounded(DirectoryInfo dir, string query, int depth, int maxDepth, List<Dictionary<string, object?>> results)
    {
        if (results.Count >= 120 || depth > maxDepth) return;
        try
        {
            foreach (var entry in dir.EnumerateFileSystemInfos())
            {
                if (results.Count >= 120) break;
                if (PermissionsStore.IsSensitiveEntry(entry.Name, entry.FullName)) continue;
                bool isDir = entry is DirectoryInfo;
                if (!isDir && entry.Name.Contains(query, StringComparison.OrdinalIgnoreCase))
                {
                    var fi = (FileInfo)entry;
                    long modMs = new DateTimeOffset(fi.LastWriteTimeUtc).ToUnixTimeMilliseconds();
                    results.Add(new()
                    {
                        ["name"] = fi.Name,
                        ["path"] = fi.FullName,
                        ["is_dir"] = false,
                        ["ext"] = fi.Extension,
                        ["size_bytes"] = fi.Length,
                        ["size_human"] = CommandValidator.FormatBytes(fi.Length),
                        ["modified_ms"] = modMs,
                        ["modified_iso"] = fi.LastWriteTimeUtc.ToString("O")
                    });
                }
                else if (isDir && depth < maxDepth)
                {
                    SearchDirBounded((DirectoryInfo)entry, query, depth + 1, maxDepth, results);
                }
            }
        }
        catch
        {
            // Skip inaccessible subdirectories
        }
    }

    private CommandExecutionResult ExecuteOpenFolder(JsonElement p)
    {
        var hint = GetStr(p, "path") ?? GetStr(p, "folder") ?? "downloads";
        var target = _perms.ResolveSafeFolder(hint);
        if (target == null || !Directory.Exists(target))
        {
            return new("denied", new() { ["message"] = $"Folder '{hint}' is invalid or outside allowed directories." });
        }
        Process.Start(new ProcessStartInfo("explorer.exe", $"\"{target}\"") { UseShellExecute = true });
        return new("success", new() { ["path"] = target, ["message"] = $"Opened folder: {target}" });
    }

    private CommandExecutionResult ExecuteOpenFile(JsonElement p)
    {
        var rawTarget = GetStr(p, "path") ?? GetStr(p, "file_name") ?? "";
        if (string.IsNullOrWhiteSpace(rawTarget))
        {
            return new("error", new() { ["message"] = "File path or file name is required." });
        }

        string? resolved = null;
        if (Path.IsPathRooted(rawTarget))
        {
            resolved = Path.GetFullPath(rawTarget);
        }
        else
        {
            var hint = GetStr(p, "folder");
            var dirs = !string.IsNullOrWhiteSpace(hint)
                ? new[] { _perms.ResolveSafeFolder(hint) }
                : new[] { _perms.ResolveSafeFolder("downloads"), _perms.ResolveSafeFolder("desktop"), _perms.ResolveSafeFolder("documents") };
            foreach (var d in dirs.Where(x => x != null))
            {
                var cand = Path.Combine(d!, rawTarget);
                if (File.Exists(cand))
                {
                    resolved = cand;
                    break;
                }
            }
        }

        if (resolved == null || !_perms.IsPathAllowed(resolved) || PermissionsStore.IsSensitiveEntry(Path.GetFileName(resolved), resolved))
        {
            return new("denied", new() { ["message"] = $"Access denied or path outside safe user directories: '{rawTarget}'." });
        }
        if (!File.Exists(resolved))
        {
            return new("error", new() { ["message"] = $"File not found: '{rawTarget}'." });
        }

        Process.Start(new ProcessStartInfo(resolved) { UseShellExecute = true });
        return new("success", new() { ["path"] = resolved, ["message"] = $"Opened file: {Path.GetFileName(resolved)}" });
    }

    private async Task<CommandExecutionResult> ExecuteSendFileAsync(JsonElement p, CancellationToken ct)
    {
        var rawTarget = GetStr(p, "path") ?? GetStr(p, "file_name") ?? "";
        if (string.IsNullOrWhiteSpace(rawTarget))
        {
            return new("error", new() { ["message"] = "File path or name is required." });
        }

        string? resolved = null;
        if (Path.IsPathRooted(rawTarget))
        {
            resolved = Path.GetFullPath(rawTarget);
        }
        else
        {
            var hint = GetStr(p, "folder");
            var dirs = !string.IsNullOrWhiteSpace(hint)
                ? new[] { _perms.ResolveSafeFolder(hint) }
                : new[] { _perms.ResolveSafeFolder("downloads"), _perms.ResolveSafeFolder("desktop"), _perms.ResolveSafeFolder("documents") };
            foreach (var d in dirs.Where(x => x != null))
            {
                var cand = Path.Combine(d!, rawTarget);
                if (File.Exists(cand))
                {
                    resolved = cand;
                    break;
                }
            }
        }

        if (resolved == null || !_perms.IsPathAllowed(resolved) || PermissionsStore.IsSensitiveEntry(Path.GetFileName(resolved), resolved))
        {
            return new("denied", new() { ["message"] = $"Access denied or path outside safe user directories: '{rawTarget}'." }, ErrorCode: "PERMISSION_DENIED");
        }
        if (!File.Exists(resolved))
        {
            return new("error", new() { ["message"] = $"File not found: '{rawTarget}'." }, ErrorCode: "FILE_NOT_FOUND");
        }
        var fi = new FileInfo(resolved);
        if (fi.Length > 15 * 1024 * 1024)
        {
            return new("error", new() { ["message"] = $"File '{fi.Name}' exceeds 15 MB transfer limit." }, ErrorCode: "FILE_TOO_LARGE");
        }
        if (_api == null)
        {
            return new("error", new() { ["message"] = "Artifact upload client is not available." }, ErrorCode: "UPLOAD_UNAVAILABLE");
        }

        var bytes = await File.ReadAllBytesAsync(resolved, ct);
        var mime = fi.Extension.ToLowerInvariant() switch
        {
            ".jpg" or ".jpeg" => "image/jpeg",
            ".png" => "image/png",
            ".webp" => "image/webp",
            ".pdf" => "application/pdf",
            ".txt" or ".md" or ".log" or ".csv" or ".json" => "text/plain",
            _ => "application/octet-stream"
        };
        var upRes = await _api.UploadArtifactAsync(bytes, fi.Name, mime, ct);
        if (!upRes.Ok || upRes.Data == null)
        {
            return new("error", new() { ["message"] = $"Upload failed: {upRes.ErrorMessage}" }, ErrorCode: "UPLOAD_FAILED");
        }
        return new("success", new()
        {
            ["message"] = $"Uploaded '{fi.Name}' ({CommandValidator.FormatBytes(fi.Length)}).",
            ["path"] = resolved,
            ["artifact_id"] = upRes.Data.Id
        }, Artifacts: [upRes.Data]);
    }

    private Task RunOnUiAsync(Action action)
    {
        var tcs = new TaskCompletionSource();
        _dispatchToUi(() =>
        {
            try { action(); tcs.SetResult(); }
            catch (Exception ex) { tcs.SetException(ex); }
        });
        return tcs.Task;
    }

    private Task RunOnUiAsync(Func<Task> func)
    {
        var tcs = new TaskCompletionSource();
        _dispatchToUi(async () =>
        {
            try { await func(); tcs.SetResult(); }
            catch (Exception ex) { tcs.SetException(ex); }
        });
        return tcs.Task;
    }

    private static string? GetStr(JsonElement el, string key) =>
        el.ValueKind == JsonValueKind.Object && el.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;

    private static bool TryGetDouble(JsonElement el, string key, out double val)
    {
        val = 0;
        if (el.ValueKind != JsonValueKind.Object || !el.TryGetProperty(key, out var v)) return false;
        return v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out val);
    }

    private static bool GetBool(JsonElement el, string key, bool fallback) =>
        el.ValueKind == JsonValueKind.Object && el.TryGetProperty(key, out var v) && (v.ValueKind is JsonValueKind.True or JsonValueKind.False)
            ? v.GetBoolean()
            : fallback;

    private static int GetInt(JsonElement el, string key, int fallback) =>
        el.ValueKind == JsonValueKind.Object && el.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var i)
            ? i
            : fallback;

    private const uint KEYEVENTF_KEYUP = 0x0002;

    [DllImport("user32.dll")]
    private static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool LockWorkStation();

    [DllImport("powrprof.dll", SetLastError = true)]
    private static extern bool SetSuspendState(bool hibernate, bool forceCritical, bool disableWakeEvent);

    [DllImport("user32.dll")]
    private static extern int GetSystemMetrics(int nIndex);

    [DllImport("user32.dll")]
    private static extern IntPtr GetDC(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleBitmap(IntPtr hdc, int nWidth, int nHeight);

    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr hdc, IntPtr hgdiobj);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteObject(IntPtr hObject);

    [DllImport("gdi32.dll")]
    private static extern bool BitBlt(IntPtr hdcDest, int xDest, int yDest, int width, int height, IntPtr hdcSrc, int xSrc, int ySrc, uint rop);

    [DllImport("gdi32.dll")]
    private static extern int GetDIBits(IntPtr hdc, IntPtr hbmp, uint uStartScan, uint cScanLines, byte[] lpvBits, ref BITMAPINFO lpbi, uint uUsage);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GlobalMemoryStatusEx(ref MEMORYSTATUSEX lpBuffer);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetSystemPowerStatus(out SYSTEM_POWER_STATUS lpSystemPowerStatus);

    [StructLayout(LayoutKind.Sequential)]
    private struct BITMAPINFO
    {
        public uint biSize;
        public int biWidth;
        public int biHeight;
        public ushort biPlanes;
        public ushort biBitCount;
        public uint biCompression;
        public uint biSizeImage;
        public int biXPelsPerMeter;
        public int biYPelsPerMeter;
        public uint biClrUsed;
        public uint biClrImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MEMORYSTATUSEX
    {
        public uint dwLength;
        public uint dwMemoryLoad;
        public ulong ullTotalPhys;
        public ulong ullAvailPhys;
        public ulong ullTotalPageFile;
        public ulong ullAvailPageFile;
        public ulong ullTotalVirtual;
        public ulong ullAvailVirtual;
        public ulong ullAvailExtendedVirtual;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SYSTEM_POWER_STATUS
    {
        public byte ACLineStatus;
        public byte BatteryFlag;
        public byte BatteryLifePercent;
        public byte SystemStatusFlag;
        public uint BatteryLifeTime;
        public uint BatteryFullLifeTime;
    }
}
