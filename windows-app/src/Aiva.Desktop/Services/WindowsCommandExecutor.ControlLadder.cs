using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using Aiva.Core.Services;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Conditions;
using FlaUI.Core.Definitions;
using FlaUI.UIA3;

namespace Aiva.Desktop.Services;

public sealed partial class WindowsCommandExecutor
{
    private readonly AppIndexService _appIndex = new();
    private readonly DedicatedBrowserService _browserService = new();

    private async Task<CommandExecutionResult> ExecuteOpenAppDynamicAsync(JsonElement p, CancellationToken ct)
    {
        var appName = (GetStr(p, "app_name") ?? "").Trim();
        if (string.IsNullOrEmpty(appName))
        {
            return new("error", new() { ["message"] = "Application name is required." });
        }

        if (CommandValidator.TryResolveAllowedApp(appName, out var allowTarget))
        {
            try
            {
                Process.Start(new ProcessStartInfo(allowTarget) { UseShellExecute = true });
                return new("success", new() { ["message"] = $"{appName} opened successfully.", ["target"] = allowTarget });
            }
            catch
            {
                // Fall through to dynamic Start Menu / AUMID lookup (e.g. Store Spotify!)
            }
        }

        var indexed = await _appIndex.ResolveAsync(appName, ct);
        if (indexed != null)
        {
            Process.Start(new ProcessStartInfo(indexed.LaunchTarget) { UseShellExecute = true });
            return new("success", new()
            {
                ["message"] = $"{indexed.Name} opened successfully.",
                ["target"] = indexed.LaunchTarget,
                ["source"] = indexed.Source
            });
        }

        return new("error", new()
        {
            ["message"] = $"Application '{appName}' was not found in the Start Menu or installed Store apps."
        }, ErrorCode: "APP_NOT_FOUND");
    }

    private static List<(IntPtr Hwnd, string Title, string ProcessName, int Left, int Top, int Width, int Height, bool Minimized)> EnumerateDesktopWindows()
    {
        var list = new List<(IntPtr, string, string, int, int, int, int, bool)>();
        EnumWindows((hwnd, _) =>
        {
            if (!IsWindowVisible(hwnd)) return true;
            int len = GetWindowTextLength(hwnd);
            if (len <= 0) return true;

            var sb = new StringBuilder(len + 1);
            GetWindowText(hwnd, sb, sb.Capacity);
            var title = sb.ToString().Trim();
            if (string.IsNullOrEmpty(title)) return true;

            GetWindowThreadProcessId(hwnd, out uint pid);
            string procName = "";
            try
            {
                using var pr = Process.GetProcessById((int)pid);
                procName = pr.ProcessName;
            }
            catch { }

            GetWindowRect(hwnd, out var rect);
            int w = rect.Right - rect.Left;
            int h = rect.Bottom - rect.Top;
            if (w <= 0 || h <= 0) return true;

            list.Add((hwnd, title, procName, rect.Left, rect.Top, w, h, IsIconic(hwnd)));
            return true;
        }, IntPtr.Zero);
        return list;
    }

    private static CommandExecutionResult ExecuteListWindows()
    {
        var wins = EnumerateDesktopWindows().Take(50).Select(w => new Dictionary<string, object?>
        {
            ["hwnd"] = w.Hwnd.ToInt64(),
            ["title"] = w.Title,
            ["process"] = w.ProcessName,
            ["left"] = w.Left,
            ["top"] = w.Top,
            ["width"] = w.Width,
            ["height"] = w.Height,
            ["minimized"] = w.Minimized
        }).ToList();

        return new("success", new()
        {
            ["windows"] = wins,
            ["count"] = wins.Count,
            ["message"] = $"Found {wins.Count} open window(s)."
        });
    }

    private static CommandExecutionResult ExecuteFocusWindow(JsonElement p)
    {
        var titleQuery = (GetStr(p, "title") ?? "").Trim();
        long hwndVal = 0;
        if (p.ValueKind == JsonValueKind.Object && p.TryGetProperty("hwnd", out var hProp) && hProp.TryGetInt64(out var parsedHwnd))
        {
            hwndVal = parsedHwnd;
        }

        var wins = EnumerateDesktopWindows();
        var target = hwndVal > 0
            ? wins.FirstOrDefault(w => w.Hwnd.ToInt64() == hwndVal)
            : wins.FirstOrDefault(w =>
                (!string.IsNullOrEmpty(titleQuery) &&
                 (w.Title.Contains(titleQuery, StringComparison.OrdinalIgnoreCase) ||
                  w.ProcessName.Contains(titleQuery, StringComparison.OrdinalIgnoreCase))));

        if (target.Hwnd == IntPtr.Zero)
        {
            return new("error", new() { ["message"] = $"No visible window matching '{titleQuery}'." }, ErrorCode: "WINDOW_NOT_FOUND");
        }

        if (target.Minimized)
        {
            ShowWindow(target.Hwnd, 9 /* SW_RESTORE */);
        }
        SetForegroundWindow(target.Hwnd);
        return new("success", new()
        {
            ["hwnd"] = target.Hwnd.ToInt64(),
            ["title"] = target.Title,
            ["process"] = target.ProcessName,
            ["message"] = $"Focused '{target.Title}'."
        });
    }

    private static AutomationElement? ResolveUiaRoot(UIA3Automation automation, string? windowTitle)
    {
        if (!string.IsNullOrWhiteSpace(windowTitle))
        {
            var win = EnumerateDesktopWindows().FirstOrDefault(w =>
                w.Title.Contains(windowTitle, StringComparison.OrdinalIgnoreCase) ||
                w.ProcessName.Contains(windowTitle, StringComparison.OrdinalIgnoreCase));
            if (win.Hwnd != IntPtr.Zero)
            {
                return automation.FromHandle(win.Hwnd);
            }
        }
        IntPtr fg = GetForegroundWindow();
        return fg != IntPtr.Zero ? automation.FromHandle(fg) : automation.GetDesktop();
    }

    private static CommandExecutionResult ExecuteUiaFind(JsonElement p)
    {
        var winTitle = GetStr(p, "window_title");
        var nameFilter = (GetStr(p, "name") ?? "").Trim();
        var autoIdFilter = (GetStr(p, "automation_id") ?? "").Trim();

        using var automation = new UIA3Automation();
        var root = ResolveUiaRoot(automation, winTitle);
        if (root == null)
        {
            return new("error", new() { ["message"] = "No active window available for UI Automation." }, ErrorCode: "UIA_NO_ROOT");
        }

        var cf = automation.ConditionFactory;
        ConditionBase cond = TrueCondition.Default;
        if (!string.IsNullOrEmpty(autoIdFilter))
        {
            cond = cf.ByAutomationId(autoIdFilter);
        }

        var raw = root.FindAllDescendants(cond);
        var matches = new List<Dictionary<string, object?>>();
        foreach (var el in raw)
        {
            if (matches.Count >= 40) break;
            try
            {
                var elName = el.Name ?? "";
                var elAuto = el.AutomationId ?? "";
                if (!string.IsNullOrEmpty(nameFilter) && !elName.Contains(nameFilter, StringComparison.OrdinalIgnoreCase))
                    continue;
                if (string.IsNullOrEmpty(nameFilter) && string.IsNullOrEmpty(autoIdFilter) && string.IsNullOrEmpty(elName) && string.IsNullOrEmpty(elAuto))
                    continue;

                var rect = el.BoundingRectangle;
                matches.Add(new()
                {
                    ["name"] = elName,
                    ["automation_id"] = elAuto,
                    ["control_type"] = el.ControlType.ToString(),
                    ["is_enabled"] = el.IsEnabled,
                    ["bounds"] = new Dictionary<string, int>
                    {
                        ["left"] = (int)rect.Left,
                        ["top"] = (int)rect.Top,
                        ["width"] = (int)rect.Width,
                        ["height"] = (int)rect.Height
                    }
                });
            }
            catch
            {
                // Skip transient UIA elements
            }
        }

        return new("success", new()
        {
            ["controls"] = matches,
            ["count"] = matches.Count,
            ["message"] = $"Found {matches.Count} matching UI control(s)."
        });
    }

    private async Task<CommandExecutionResult> ExecuteUiaInvokeAsync(JsonElement p)
    {
        var winTitle = GetStr(p, "window_title");
        var nameFilter = (GetStr(p, "name") ?? "").Trim();
        var autoIdFilter = (GetStr(p, "automation_id") ?? "").Trim();
        var textToSet = GetStr(p, "text");

        if (string.IsNullOrEmpty(nameFilter) && string.IsNullOrEmpty(autoIdFilter))
        {
            return new("error", new() { ["message"] = "Provide 'name' or 'automation_id' for uia_invoke." });
        }

        if (!string.IsNullOrWhiteSpace(winTitle))
        {
            ExecuteFocusWindow(p);
        }

        using var automation = new UIA3Automation();
        var root = ResolveUiaRoot(automation, winTitle);
        if (root == null)
        {
            return new("error", new() { ["message"] = "No target window found for UI Automation." }, ErrorCode: "UIA_NO_ROOT");
        }

        var cf = automation.ConditionFactory;
        AutomationElement? target = null;
        if (!string.IsNullOrEmpty(autoIdFilter))
        {
            target = root.FindFirstDescendant(cf.ByAutomationId(autoIdFilter));
        }
        if (target == null && !string.IsNullOrEmpty(nameFilter))
        {
            target = root.FindFirstDescendant(cf.ByName(nameFilter))
                ?? root.FindAllDescendants().FirstOrDefault(e =>
                {
                    try { return (e.Name ?? "").Contains(nameFilter, StringComparison.OrdinalIgnoreCase); }
                    catch { return false; }
                });
        }

        if (target == null)
        {
            var label = string.IsNullOrEmpty(nameFilter) ? autoIdFilter : nameFilter;
            return new("error", new() { ["message"] = $"Control '{label}' was not found via UI Automation." }, ErrorCode: "UIA_NOT_FOUND");
        }

        if (!string.IsNullOrEmpty(textToSet))
        {
            if (target.Patterns.Value.IsSupported)
            {
                target.Patterns.Value.Pattern.SetValue(textToSet);
                return new("success", new() { ["message"] = $"Set value on '{target.Name}' via UIA." });
            }
            target.Focus();
            await ExecuteTypeTextAsync(p);
            return new("success", new() { ["message"] = $"Focused and typed into '{target.Name}' via UIA." });
        }

        if (target.Patterns.Invoke.IsSupported)
        {
            target.Patterns.Invoke.Pattern.Invoke();
            return new("success", new() { ["message"] = $"Invoked '{target.Name}' via UIA." });
        }
        if (target.Patterns.Toggle.IsSupported)
        {
            target.Patterns.Toggle.Pattern.Toggle();
            return new("success", new() { ["message"] = $"Toggled '{target.Name}' via UIA." });
        }
        if (target.Patterns.SelectionItem.IsSupported)
        {
            target.Patterns.SelectionItem.Pattern.Select();
            return new("success", new() { ["message"] = $"Selected '{target.Name}' via UIA." });
        }

        // Fallback: click element bounding center via SendInput
        var b = target.BoundingRectangle;
        if (!b.IsEmpty && b.Width > 0 && b.Height > 0)
        {
            SendMouseClick((int)(b.Left + b.Width / 2), (int)(b.Top + b.Height / 2), doubleClick: false, rightClick: false);
            return new("success", new() { ["message"] = $"Clicked '{target.Name}' center via SendInput." });
        }

        return new("error", new() { ["message"] = $"Control '{target.Name}' has no invokable UIA pattern or bounds." }, ErrorCode: "UIA_NOT_INVOKABLE");
    }

    private static CommandExecutionResult ExecuteVisionClick(JsonElement p)
    {
        if (!TryGetDouble(p, "x", out double x) || !TryGetDouble(p, "y", out double y))
        {
            return new("error", new() { ["message"] = "Numeric coordinates 'x' and 'y' are required." });
        }

        bool normalized = GetBool(p, "normalized", false);
        int monitorIdx = GetInt(p, "monitor", 0);
        bool doubleClick = GetBool(p, "double_click", false);
        bool rightClick = GetBool(p, "right_click", false);

        var monitors = ScreenCaptureService.ListMonitors();
        var mon = (monitorIdx >= 0 && monitorIdx < monitors.Count)
            ? monitors[monitorIdx]
            : (monitors.FirstOrDefault(m => m.IsPrimary) ?? new MonitorBounds(0, "PRIMARY", true, 0, 0, 1920, 1080, 96, 96));

        var pt = normalized
            ? ScreenMath.MapNormalizedToPhysicalPoint(x, y, mon)
            : ScreenMath.MapDipToPhysicalPoint(x, y, mon);

        SendMouseClick(pt.X, pt.Y, doubleClick, rightClick);
        return new("success", new()
        {
            ["physical_x"] = pt.X,
            ["physical_y"] = pt.Y,
            ["message"] = $"Clicked at ({pt.X}, {pt.Y}) on {mon.DeviceName}."
        });
    }

    private async Task<CommandExecutionResult> ExecuteVisionTypeAsync(JsonElement p)
    {
        var clickRes = ExecuteVisionClick(p);
        if (clickRes.Status != "success") return clickRes;
        await Task.Delay(120);
        var typeRes = await ExecuteTypeTextAsync(p);
        return typeRes;
    }

    private Task<CommandExecutionResult> ExecuteBrowserTaskAsync(JsonElement p, CancellationToken ct) =>
        _browserService.ExecuteAsync(p, _api, ct);

    private static void SendMouseClick(int physicalX, int physicalY, bool doubleClick, bool rightClick)
    {
        var monitors = ScreenCaptureService.ListMonitors();
        var virt = ScreenMath.ComputeVirtualScreenBounds(monitors);
        var (ax, ay) = ScreenMath.MapPhysicalToSendInputAbsolute(physicalX, physicalY, virt);

        uint downFlag = rightClick ? 0x0008u : 0x0002u; // RIGHTDOWN : LEFTDOWN
        uint upFlag = rightClick ? 0x0010u : 0x0004u;   // RIGHTUP : LEFTUP

        var move = MakeMouseInput(ax, ay, 0x0001u | 0x8000u | 0x4000u); // MOVE | ABSOLUTE | VIRTUALDESK
        var down = MakeMouseInput(ax, ay, downFlag | 0x8000u | 0x4000u);
        var up = MakeMouseInput(ax, ay, upFlag | 0x8000u | 0x4000u);

        var seq = doubleClick ? new[] { move, down, up, down, up } : [move, down, up];
        SendInput((uint)seq.Length, seq, Marshal.SizeOf<INPUT>());
    }

    private static INPUT MakeMouseInput(int absX, int absY, uint flags) => new()
    {
        type = 0, // INPUT_MOUSE
        mi = new MOUSEINPUT { dx = absX, dy = absY, dwFlags = flags }
    };

    private delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hwnd);

    [DllImport("user32.dll")]
    private static extern bool IsIconic(IntPtr hwnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hwnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    private static extern int GetWindowTextLength(IntPtr hwnd);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint lpdwProcessId);

    [DllImport("user32.dll")]
    private static extern bool GetWindowRect(IntPtr hwnd, out WRECT lpRect);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hwnd, int nCmdShow);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hwnd);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

    [StructLayout(LayoutKind.Sequential)]
    private struct WRECT { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Explicit)]
    private struct INPUT
    {
        [FieldOffset(0)] public uint type;
        [FieldOffset(8)] public MOUSEINPUT mi;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MOUSEINPUT
    {
        public int dx;
        public int dy;
        public uint mouseData;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }
}
