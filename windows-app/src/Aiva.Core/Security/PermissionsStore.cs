using System.Text.Json;

namespace Aiva.Core.Security;

public sealed class PermissionsConfig
{
    public bool OpenApps { get; set; } = true;
    public bool MediaVolume { get; set; } = true;
    public bool KeyboardInput { get; set; } = true;
    public bool Files { get; set; } = true;
    public bool Screenshot { get; set; } = true;
    public bool LockScreen { get; set; } = true;
    public bool SystemInfo { get; set; } = true;
    public bool SystemPower { get; set; } = false;
}

/// <summary>
/// Persists capability group toggles and enforces strict folder allowlists and sensitive-file exclusions.
/// </summary>
public sealed class PermissionsStore
{
    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };
    private static readonly HashSet<string> SensitiveFileNames = new(StringComparer.OrdinalIgnoreCase)
    {
        "desktop.ini", "thumbs.db", "ntuser.dat", ".env", ".ds_store"
    };
    private static readonly string[] SensitiveExtensions = [".key", ".pem", ".pfx", ".p12"];

    private readonly string _filePath;
    private readonly List<string> _allowedRoots;
    private readonly object _gate = new();
    private PermissionsConfig _current;

    public PermissionsStore(string? directoryPath = null, IEnumerable<string>? customAllowedRoots = null)
    {
        var dir = directoryPath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aiva");
        Directory.CreateDirectory(dir);
        _filePath = Path.Combine(dir, "permissions.json");

        _allowedRoots = customAllowedRoots != null
            ? customAllowedRoots.Select(r => Path.GetFullPath(r).TrimEnd(Path.DirectorySeparatorChar)).ToList()
            : BuildDefaultAllowedRoots();

        _current = LoadInternal();
    }

    private static List<string> BuildDefaultAllowedRoots()
    {
        var roots = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        void AddIfNonEmpty(string p)
        {
            if (!string.IsNullOrWhiteSpace(p))
            {
                roots.Add(Path.GetFullPath(p).TrimEnd(Path.DirectorySeparatorChar));
            }
        }
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        AddIfNonEmpty(home);
        AddIfNonEmpty(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
        AddIfNonEmpty(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments));
        if (!string.IsNullOrWhiteSpace(home))
        {
            AddIfNonEmpty(Path.Combine(home, "Downloads"));
        }
        return [.. roots];
    }

    public PermissionsConfig GetSnapshot()
    {
        lock (_gate)
        {
            return new PermissionsConfig
            {
                OpenApps = _current.OpenApps,
                MediaVolume = _current.MediaVolume,
                KeyboardInput = _current.KeyboardInput,
                Files = _current.Files,
                Screenshot = _current.Screenshot,
                LockScreen = _current.LockScreen,
                SystemInfo = _current.SystemInfo,
                SystemPower = _current.SystemPower,
            };
        }
    }

    public void Update(Action<PermissionsConfig> mutate)
    {
        lock (_gate)
        {
            mutate(_current);
            SaveInternal(_current);
        }
    }

    public bool IsActionPermitted(string action)
    {
        var act = (action ?? "").Trim().ToLowerInvariant();
        var cfg = GetSnapshot();
        return act switch
        {
            "open_app" or "close_app" or "open_url" or "list_running_apps" or "show_toast" or "show_notification"
                or "list_windows" or "focus_window" or "browser_task" => cfg.OpenApps,
            "media_play_pause" or "media_next" or "media_prev" or "volume_mute" or "volume_set" or "set_volume"
                or "brightness_set" or "set_brightness" => cfg.MediaVolume,
            "type_text" or "press_key" or "hotkey" or "clipboard_get" or "get_clipboard" or "clipboard_set" or "set_clipboard"
                or "uia_find" or "uia_invoke" or "vision_click" or "vision_type" => cfg.KeyboardInput,
            "list_files" or "search_files" or "open_file" or "open_folder" or "send_file" => cfg.Files,
            "screenshot" or "take_screenshot" or "list_monitors" => cfg.Screenshot,
            "lock_screen" => cfg.LockScreen || cfg.SystemPower,
            "get_device_info" or "system_info" or "get_system_status" => cfg.SystemInfo,
            "shutdown" or "restart" or "sleep" or "hibernate" => cfg.SystemPower,
            _ => false
        };
    }

    public bool IsPathAllowed(string candidatePath)
    {
        if (string.IsNullOrWhiteSpace(candidatePath)) return false;
        try
        {
            var full = Path.GetFullPath(candidatePath).TrimEnd(Path.DirectorySeparatorChar);
            return _allowedRoots.Any(root =>
                full.Equals(root, StringComparison.OrdinalIgnoreCase) ||
                full.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase));
        }
        catch
        {
            return false;
        }
    }

    public string? ResolveSafeFolder(string? hint)
    {
        var home = _allowedRoots.FirstOrDefault() ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var clean = (hint ?? "downloads").Trim().ToLowerInvariant();
        string target = clean switch
        {
            "" or "downloads" or "download" => Path.Combine(home, "Downloads"),
            "desktop" => Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            "documents" or "docs" => Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
            "pictures" or "photos" => Environment.GetFolderPath(Environment.SpecialFolder.MyPictures),
            "videos" => Environment.GetFolderPath(Environment.SpecialFolder.MyVideos),
            "music" => Environment.GetFolderPath(Environment.SpecialFolder.MyMusic),
            "home" or "user" => home,
            _ => Path.IsPathRooted(hint!.Trim()) ? hint.Trim() : Path.Combine(home, hint.Trim())
        };

        return IsPathAllowed(target) ? Path.GetFullPath(target) : null;
    }

    public static bool IsSensitiveEntry(string entryName, string fullPath)
    {
        if (string.IsNullOrWhiteSpace(entryName)) return true;
        if (entryName.StartsWith('.')) return true;
        if (SensitiveFileNames.Contains(entryName)) return true;

        var ext = Path.GetExtension(entryName);
        if (!string.IsNullOrEmpty(ext) && SensitiveExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase))
        {
            return true;
        }

        var normalized = fullPath.Replace('/', Path.DirectorySeparatorChar);
        if (normalized.Contains($"{Path.DirectorySeparatorChar}.ssh", StringComparison.OrdinalIgnoreCase) ||
            normalized.Contains($"{Path.DirectorySeparatorChar}appdata{Path.DirectorySeparatorChar}", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }
        return false;
    }

    private PermissionsConfig LoadInternal()
    {
        if (!File.Exists(_filePath))
        {
            var def = new PermissionsConfig();
            SaveInternal(def);
            return def;
        }
        try
        {
            var json = File.ReadAllText(_filePath);
            return JsonSerializer.Deserialize<PermissionsConfig>(json, JsonOpts) ?? new PermissionsConfig();
        }
        catch
        {
            return new PermissionsConfig();
        }
    }

    private void SaveInternal(PermissionsConfig cfg)
    {
        var tmp = _filePath + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(cfg, JsonOpts));
        File.Move(tmp, _filePath, overwrite: true);
    }
}
