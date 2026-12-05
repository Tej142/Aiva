using System.Text.Json.Serialization;

namespace Aiva.Core.Services;

public sealed class DeviceToolSchema
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("description")]
    public string Description { get; set; } = "";

    [JsonPropertyName("params")]
    public Dictionary<string, object?> Params { get; set; } = [];

    [JsonPropertyName("danger_level")]
    public string DangerLevel { get; set; } = "low";
}

/// <summary>
/// Authoritative catalog of remote-executable Windows tool schemas advertised on /ws/device connect.
/// </summary>
public static class WindowsToolCatalog
{
    private static Dictionary<string, object?> Schema(
        Dictionary<string, object?> properties,
        params string[] required)
    {
        var d = new Dictionary<string, object?>
        {
            ["type"] = "object",
            ["properties"] = properties
        };
        if (required.Length > 0)
        {
            d["required"] = required;
        }
        return d;
    }

    private static Dictionary<string, object?> Prop(string type, string description, object? extra = null)
    {
        var p = new Dictionary<string, object?>
        {
            ["type"] = type,
            ["description"] = description
        };
        if (extra is Dictionary<string, object?> dict)
        {
            foreach (var kv in dict)
            {
                p[kv.Key] = kv.Value;
            }
        }
        return p;
    }

    public static List<DeviceToolSchema> GetAllTools() =>
    [
        new()
        {
            Name = "lock_screen",
            Description = "Lock the Windows workstation immediately.",
            Params = Schema([]),
            DangerLevel = "low"
        },
        new()
        {
            Name = "take_screenshot",
            Description = "Capture screen(s), detect blank/DRM frames, resize to ~1920px JPEG, and upload as artifact.",
            Params = Schema(new() { ["monitor"] = Prop("string", "Monitor selector: 'primary' (default), 'all', or monitor index.") }),
            DangerLevel = "read"
        },
        new()
        {
            Name = "screenshot",
            Description = "Alias for take_screenshot.",
            Params = Schema(new() { ["monitor"] = Prop("string", "Monitor selector: 'primary', 'all', or monitor index.") }),
            DangerLevel = "read"
        },
        new()
        {
            Name = "list_monitors",
            Description = "List connected monitors with bounds, primary flag, DPI, and scale.",
            Params = Schema([]),
            DangerLevel = "read"
        },
        new()
        {
            Name = "sleep",
            Description = "Put the PC to sleep (AIVA will lose contact until woken; confirm required).",
            Params = Schema([]),
            DangerLevel = "high"
        },
        new()
        {
            Name = "hibernate",
            Description = "Hibernate the PC (AIVA will lose contact; confirm required).",
            Params = Schema([]),
            DangerLevel = "high"
        },
        new()
        {
            Name = "restart",
            Description = "Restart the PC (confirm required).",
            Params = Schema([]),
            DangerLevel = "high"
        },
        new()
        {
            Name = "shutdown",
            Description = "Shut down the PC (AIVA will lose contact; confirm required).",
            Params = Schema([]),
            DangerLevel = "high"
        },
        new()
        {
            Name = "set_volume",
            Description = "Set or adjust system speaker volume (0-100 or delta).",
            Params = Schema(new()
            {
                ["level"] = Prop("integer", "Target volume 0..100."),
                ["delta"] = Prop("integer", "Relative delta -100..100.")
            }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "volume_set",
            Description = "Alias for set_volume.",
            Params = Schema(new()
            {
                ["level"] = Prop("integer", "Target volume 0..100."),
                ["delta"] = Prop("integer", "Relative delta -100..100.")
            }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "volume_mute",
            Description = "Toggle audio mute.",
            Params = Schema([]),
            DangerLevel = "low"
        },
        new()
        {
            Name = "set_brightness",
            Description = "Set display brightness (0-100).",
            Params = Schema(new() { ["level"] = Prop("integer", "Brightness 0..100.") }, "level"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "brightness_set",
            Description = "Alias for set_brightness.",
            Params = Schema(new() { ["level"] = Prop("integer", "Brightness 0..100.") }, "level"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "open_app",
            Description = "Open an installed Windows or Store application dynamically by name.",
            Params = Schema(new() { ["app_name"] = Prop("string", "Application name (e.g. Spotify, Chrome, Notepad).") }, "app_name"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "close_app",
            Description = "Close a running application.",
            Params = Schema(new() { ["app_name"] = Prop("string", "Application name to close.") }, "app_name"),
            DangerLevel = "high"
        },
        new()
        {
            Name = "open_url",
            Description = "Open an HTTP/HTTPS URL in the browser.",
            Params = Schema(new() { ["url"] = Prop("string", "HTTP/HTTPS URL.") }, "url"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "get_system_status",
            Description = "Return PC hostname, lock state, battery, CPU, RAM, uptime, monitor count, and pause state.",
            Params = Schema([]),
            DangerLevel = "read"
        },
        new()
        {
            Name = "get_device_info",
            Description = "Alias for get_system_status.",
            Params = Schema([]),
            DangerLevel = "read"
        },
        new()
        {
            Name = "list_files",
            Description = "List files in safe user directories (Downloads, Desktop, Documents).",
            Params = Schema(new()
            {
                ["folder"] = Prop("string", "Folder name or safe path."),
                ["query"] = Prop("string", "Filename filter."),
                ["limit"] = Prop("integer", "Max items.")
            }),
            DangerLevel = "read"
        },
        new()
        {
            Name = "search_files",
            Description = "Search files across safe user directories.",
            Params = Schema(new()
            {
                ["query"] = Prop("string", "Search keyword."),
                ["folder"] = Prop("string", "Optional folder hint.")
            }, "query"),
            DangerLevel = "read"
        },
        new()
        {
            Name = "open_file",
            Description = "Open a safe user file with its default app.",
            Params = Schema(new() { ["path"] = Prop("string", "File path or name.") }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "open_folder",
            Description = "Open a safe user folder in File Explorer.",
            Params = Schema(new() { ["folder"] = Prop("string", "Folder name or safe path.") }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "send_file",
            Description = "Upload a safe user file as a short-lived artifact for delivery to the phone.",
            Params = Schema(new() { ["path"] = Prop("string", "Path or filename in Downloads/Desktop/Documents.") }, "path"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "get_clipboard",
            Description = "Read text from the Windows clipboard.",
            Params = Schema([]),
            DangerLevel = "read"
        },
        new()
        {
            Name = "set_clipboard",
            Description = "Write text to the Windows clipboard.",
            Params = Schema(new() { ["text"] = Prop("string", "Text to copy.") }, "text"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "show_notification",
            Description = "Show a Windows toast notification.",
            Params = Schema(new()
            {
                ["title"] = Prop("string", "Notification title."),
                ["message"] = Prop("string", "Notification body.")
            }, "message"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "media_play_pause",
            Description = "Toggle media play/pause.",
            Params = Schema([]),
            DangerLevel = "low"
        },
        new()
        {
            Name = "media_next",
            Description = "Skip to next media track.",
            Params = Schema([]),
            DangerLevel = "low"
        },
        new()
        {
            Name = "media_prev",
            Description = "Return to previous media track.",
            Params = Schema([]),
            DangerLevel = "low"
        },
        new()
        {
            Name = "type_text",
            Description = "Type text into the focused window.",
            Params = Schema(new() { ["text"] = Prop("string", "Text to type.") }, "text"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "press_key",
            Description = "Press a single virtual key (enter, tab, escape, space, backspace, up, down).",
            Params = Schema(new() { ["key"] = Prop("string", "Key name.") }, "key"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "hotkey",
            Description = "Send a safe modifier+key combination.",
            Params = Schema(new() { ["keys"] = Prop("array", "Key sequence e.g. ['ctrl','c'].") }, "keys"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "list_windows",
            Description = "List open visible desktop windows with handle, title, process, and bounds.",
            Params = Schema([]),
            DangerLevel = "read"
        },
        new()
        {
            Name = "focus_window",
            Description = "Bring a matching desktop window to the foreground.",
            Params = Schema(new()
            {
                ["title"] = Prop("string", "Substring of window title or process name."),
                ["hwnd"] = Prop("integer", "Optional window handle.")
            }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "uia_find",
            Description = "Find UI Automation controls inside the active or named window by name or AutomationId.",
            Params = Schema(new()
            {
                ["window_title"] = Prop("string", "Optional target window title."),
                ["name"] = Prop("string", "Control name substring."),
                ["automation_id"] = Prop("string", "Control AutomationId.")
            }),
            DangerLevel = "read"
        },
        new()
        {
            Name = "uia_invoke",
            Description = "Invoke or set text on a UI Automation control by name or AutomationId.",
            Params = Schema(new()
            {
                ["window_title"] = Prop("string", "Optional target window title."),
                ["name"] = Prop("string", "Control name."),
                ["automation_id"] = Prop("string", "Control AutomationId."),
                ["text"] = Prop("string", "Optional value to type/set.")
            }),
            DangerLevel = "low"
        },
        new()
        {
            Name = "vision_click",
            Description = "Click at normalized (0..1) or physical/DIP coordinates via SendInput with optional verification.",
            Params = Schema(new()
            {
                ["x"] = Prop("number", "X coordinate (normalized 0..1 when normalized=true, else pixels/DIP)."),
                ["y"] = Prop("number", "Y coordinate."),
                ["normalized"] = Prop("boolean", "True if x,y are normalized 0..1 on target monitor."),
                ["monitor"] = Prop("integer", "Monitor index (default 0 primary)."),
                ["double_click"] = Prop("boolean", "Double click if true."),
                ["right_click"] = Prop("boolean", "Right click if true.")
            }, "x", "y"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "vision_type",
            Description = "Click target coordinates via SendInput and type text.",
            Params = Schema(new()
            {
                ["x"] = Prop("number", "X coordinate."),
                ["y"] = Prop("number", "Y coordinate."),
                ["text"] = Prop("string", "Text to type."),
                ["normalized"] = Prop("boolean", "True if x,y are normalized 0..1.")
            }, "x", "y", "text"),
            DangerLevel = "low"
        },
        new()
        {
            Name = "browser_task",
            Description = "Run a Playwright browser automation action inside AIVA's dedicated isolated browser profile.",
            Params = Schema(new()
            {
                ["action"] = Prop("string", "Action: navigate | click | fill | extract_text | screenshot | close."),
                ["url"] = Prop("string", "URL to navigate to."),
                ["selector"] = Prop("string", "CSS/text selector."),
                ["text"] = Prop("string", "Text to fill.")
            }, "action"),
            DangerLevel = "low"
        }
    ];
}
