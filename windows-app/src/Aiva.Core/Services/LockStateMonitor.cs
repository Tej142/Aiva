using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

namespace Aiva.Core.Services;

public interface ILockStateProvider
{
    bool IsLocked { get; }
    event EventHandler<bool>? LockStateChanged;
}

/// <summary>
/// Pure lock-state evaluator combining SessionSwitch transitions and OpenInputDesktop inspection.
/// </summary>
public sealed class WindowsLockStateMonitor : ILockStateProvider, IDisposable
{
    private const uint DesktopSwitchDesktop = 0x0100;
    private const int UoiName = 2;

    private volatile bool _sessionLocked;
    private bool _disposed;

    public event EventHandler<bool>? LockStateChanged;

    public WindowsLockStateMonitor(bool subscribeSystemEvents = true)
    {
        _sessionLocked = ProbeInputDesktopLocked();
        if (subscribeSystemEvents && OperatingSystem.IsWindows())
        {
            try
            {
                SystemEvents.SessionSwitch += OnSessionSwitch;
            }
            catch
            {
                // Ignore if running in headless test harness
            }
        }
    }

    public bool IsLocked => EvaluateLockState(_sessionLocked, ProbeInputDesktopLocked());

    /// <summary>Pure helper for deterministic unit testing.</summary>
    public static bool EvaluateLockState(bool sessionSwitchLocked, bool inputDesktopLocked) =>
        sessionSwitchLocked || inputDesktopLocked;

    private void OnSessionSwitch(object sender, SessionSwitchEventArgs e)
    {
        if (e.Reason == SessionSwitchReason.SessionLock)
        {
            _sessionLocked = true;
            LockStateChanged?.Invoke(this, true);
        }
        else if (e.Reason == SessionSwitchReason.SessionUnlock)
        {
            _sessionLocked = false;
            LockStateChanged?.Invoke(this, false);
        }
    }

    public static bool ProbeInputDesktopLocked()
    {
        if (!OperatingSystem.IsWindows()) return false;
        IntPtr hDesk = IntPtr.Zero;
        try
        {
            hDesk = OpenInputDesktop(0, false, DesktopSwitchDesktop);
            if (hDesk == IntPtr.Zero)
            {
                // If OpenInputDesktop fails with ERROR_ACCESS_DENIED (5), the secure/lock desktop is active
                int err = Marshal.GetLastWin32Error();
                return err == 5;
            }

            var buf = new byte[256];
            if (GetUserObjectInformation(hDesk, UoiName, buf, (uint)buf.Length, out uint needed))
            {
                var name = Encoding.Unicode.GetString(buf, 0, (int)Math.Min(needed, buf.Length)).TrimEnd('\0');
                if (!string.IsNullOrEmpty(name) && !name.Equals("Default", StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }
        catch
        {
            return false;
        }
        finally
        {
            if (hDesk != IntPtr.Zero)
            {
                CloseDesktop(hDesk);
            }
        }
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        if (OperatingSystem.IsWindows())
        {
            try
            {
                SystemEvents.SessionSwitch -= OnSessionSwitch;
            }
            catch
            {
                // Ignore
            }
        }
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr OpenInputDesktop(uint dwFlags, bool fInherit, uint dwDesiredAccess);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool CloseDesktop(IntPtr hDesktop);

    [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool GetUserObjectInformation(
        IntPtr hObj,
        int nIndex,
        [Out] byte[] pvInfo,
        uint nLength,
        out uint lpnLengthNeeded);
}
