using System.Runtime.InteropServices;
using Aiva.Desktop.Helpers;

namespace Aiva.Desktop.Services;

/// <summary>
/// Dependency-free native Win32 system tray icon + context menu + global PTT hotkey (Ctrl+Space)
/// attached cleanly to MainWindow's HWND via window subclassing.
/// </summary>
public sealed class NativeTrayService : IDisposable
{
    private const int WmUser = 0x0400;
    private const int WmTrayIcon = WmUser + 41;
    private const int WmHotKey = 0x0312;
    private const int WmLButtonDblClk = 0x0203;
    private const int WmRButtonUp = 0x0205;
    private const int HotKeyIdPtt = 1001;

    private const uint NimAdd = 0x00000000;
    private const uint NimModify = 0x00000001;
    private const uint NimDelete = 0x00000002;
    private const uint NifMessage = 0x00000001;
    private const uint NifIcon = 0x00000002;
    private const uint NifTip = 0x00000004;
    private const uint NifInfo = 0x00000010;

    private const uint CmdOpen = 2001;
    private const uint CmdVoice = 2002;
    private const uint CmdTogglePause = 2003;
    private const uint CmdSettings = 2004;
    private const uint CmdReconnect = 2005;
    private const uint CmdQuit = 2006;

    private IntPtr _hwnd;
    private IntPtr _hIcon;
    private IntPtr _prevWndProc;
    private WndProcDelegate? _wndProcDelegate;
    private bool _iconAdded;
    private bool _isPaused;
    private string _statusLine = "Offline";

    public event EventHandler? OpenRequested;
    public event EventHandler? VoicePttRequested;
    public event EventHandler? PauseToggled;
    public event EventHandler? SettingsRequested;
    public event EventHandler? ReconnectRequested;
    public event EventHandler? QuitRequested;

    public void Initialize(IntPtr hwnd, string iconPath)
    {
        _hwnd = hwnd;
        if (File.Exists(iconPath))
        {
            _hIcon = LoadImage(IntPtr.Zero, iconPath, 1 /* IMAGE_ICON */, 16, 16, 0x0010 /* LR_LOADFROMFILE */);
        }
        if (_hIcon == IntPtr.Zero)
        {
            _hIcon = LoadIcon(IntPtr.Zero, new IntPtr(32512)); // IDI_APPLICATION fallback
        }

        _wndProcDelegate = WindowProc;
        _prevWndProc = SetWindowLongPtr(_hwnd, -4 /* GWLP_WNDPROC */, Marshal.GetFunctionPointerForDelegate(_wndProcDelegate));

        var nid = CreateBaseNotifyData();
        nid.uFlags = NifMessage | NifIcon | NifTip;
        nid.uCallbackMessage = WmTrayIcon;
        nid.hIcon = _hIcon;
        nid.szTip = $"{AppVersionInfo.AppDisplayName} (Offline)";
        _iconAdded = Shell_NotifyIcon(NimAdd, ref nid);

        // Register global Ctrl+Space PTT hotkey
        RegisterHotKey(_hwnd, HotKeyIdPtt, 0x0002 /* MOD_CONTROL */, 0x20 /* VK_SPACE */);
    }

    public void UpdateStatus(string statusLine, bool isPaused)
    {
        _statusLine = statusLine;
        _isPaused = isPaused;
        if (!_iconAdded) return;
        var nid = CreateBaseNotifyData();
        nid.uFlags = NifTip;
        var tip = $"{AppVersionInfo.AppDisplayName} ({statusLine}{(isPaused ? " - Paused" : "")})";
        nid.szTip = tip.Length > 120 ? tip[..120] : tip;
        Shell_NotifyIcon(NimModify, ref nid);
    }

    public void ShowBalloon(string title, string message)
    {
        if (!_iconAdded) return;
        var nid = CreateBaseNotifyData();
        nid.uFlags = NifInfo;
        nid.szInfoTitle = title.Length > 60 ? title[..60] : title;
        nid.szInfo = message.Length > 250 ? message[..250] : message;
        nid.dwInfoFlags = 1; // NIIF_INFO
        Shell_NotifyIcon(NimModify, ref nid);
    }

    private NOTIFYICONDATA CreateBaseNotifyData() => new()
    {
        cbSize = (uint)Marshal.SizeOf<NOTIFYICONDATA>(),
        hWnd = _hwnd,
        uID = 1
    };

    private IntPtr WindowProc(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam)
    {
        if (msg == WmHotKey && wParam.ToInt32() == HotKeyIdPtt)
        {
            VoicePttRequested?.Invoke(this, EventArgs.Empty);
            return IntPtr.Zero;
        }

        if (msg == WmTrayIcon)
        {
            int ev = lParam.ToInt32() & 0xFFFF;
            if (ev == WmLButtonDblClk)
            {
                OpenRequested?.Invoke(this, EventArgs.Empty);
                return IntPtr.Zero;
            }
            if (ev == WmRButtonUp)
            {
                ShowContextMenu();
                return IntPtr.Zero;
            }
        }

        return CallWindowProc(_prevWndProc, hwnd, msg, wParam, lParam);
    }

    private void ShowContextMenu()
    {
        IntPtr menu = CreatePopupMenu();
        try
        {
            AppendMenu(menu, 0x00000001 /* MF_GRAYED */, 0, $"{AppVersionInfo.AppDisplayName} — {_statusLine}");
            AppendMenu(menu, 0x00000800 /* MF_SEPARATOR */, 0, null);
            AppendMenu(menu, 0, CmdVoice, "Voice Command (Ctrl+Space)");
            AppendMenu(menu, 0, CmdOpen, $"Open {AppVersionInfo.AppDisplayName}");
            AppendMenu(menu, _isPaused ? 0x00000008u : 0u, CmdTogglePause, _isPaused ? "Resume Device Control" : "Pause Device Control");
            AppendMenu(menu, 0, CmdSettings, "Permissions & Settings");
            AppendMenu(menu, 0, CmdReconnect, "Reconnect WebSocket");
            AppendMenu(menu, 0x00000800 /* MF_SEPARATOR */, 0, null);
            AppendMenu(menu, 0, CmdQuit, "Quit");

            GetCursorPos(out var pt);
            SetForegroundWindow(_hwnd);
            uint cmd = TrackPopupMenuEx(menu, 0x0100 /* TPM_RETURNCMD */ | 0x0002 /* TPM_RIGHTBUTTON */, pt.X, pt.Y, _hwnd, IntPtr.Zero);
            switch (cmd)
            {
                case CmdOpen: OpenRequested?.Invoke(this, EventArgs.Empty); break;
                case CmdVoice: VoicePttRequested?.Invoke(this, EventArgs.Empty); break;
                case CmdTogglePause: PauseToggled?.Invoke(this, EventArgs.Empty); break;
                case CmdSettings: SettingsRequested?.Invoke(this, EventArgs.Empty); break;
                case CmdReconnect: ReconnectRequested?.Invoke(this, EventArgs.Empty); break;
                case CmdQuit: QuitRequested?.Invoke(this, EventArgs.Empty); break;
            }
        }
        finally
        {
            DestroyMenu(menu);
        }
    }

    public void Dispose()
    {
        if (_hwnd != IntPtr.Zero)
        {
            UnregisterHotKey(_hwnd, HotKeyIdPtt);
            if (_prevWndProc != IntPtr.Zero)
            {
                SetWindowLongPtr(_hwnd, -4, _prevWndProc);
                _prevWndProc = IntPtr.Zero;
            }
        }
        if (_iconAdded)
        {
            var nid = CreateBaseNotifyData();
            Shell_NotifyIcon(NimDelete, ref nid);
            _iconAdded = false;
        }
        if (_hIcon != IntPtr.Zero)
        {
            DestroyIcon(_hIcon);
            _hIcon = IntPtr.Zero;
        }
    }

    private delegate IntPtr WndProcDelegate(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct NOTIFYICONDATA
    {
        public uint cbSize;
        public IntPtr hWnd;
        public uint uID;
        public uint uFlags;
        public uint uCallbackMessage;
        public IntPtr hIcon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)]
        public string szTip;
        public uint dwState;
        public uint dwStateMask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)]
        public string szInfo;
        public uint uTimeoutOrVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)]
        public string szInfoTitle;
        public uint dwInfoFlags;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int X; public int Y; }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern bool Shell_NotifyIcon(uint dwMessage, ref NOTIFYICONDATA lpData);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr LoadImage(IntPtr hInst, string lpszName, uint uType, int cxDesired, int cyDesired, uint fuLoad);

    [DllImport("user32.dll")]
    private static extern IntPtr LoadIcon(IntPtr hInstance, IntPtr lpIconName);

    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr hIcon);

    [DllImport("user32.dll")]
    private static extern IntPtr SetWindowLongPtr(IntPtr hWnd, int nIndex, IntPtr dwNewLong);

    [DllImport("user32.dll")]
    private static extern IntPtr CallWindowProc(IntPtr lpPrevWndFunc, IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern IntPtr CreatePopupMenu();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool AppendMenu(IntPtr hMenu, uint uFlags, uint uIDNewItem, string? lpNewItem);

    [DllImport("user32.dll")]
    private static extern bool DestroyMenu(IntPtr hMenu);

    [DllImport("user32.dll")]
    private static extern bool GetCursorPos(out POINT lpPoint);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern uint TrackPopupMenuEx(IntPtr hMenu, uint fuFlags, int x, int y, IntPtr hwnd, IntPtr lptpm);

    [DllImport("user32.dll")]
    private static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, uint vk);

    [DllImport("user32.dll")]
    private static extern bool UnregisterHotKey(IntPtr hWnd, int id);
}
