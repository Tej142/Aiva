using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class WindowsPipelineTests
{
    [Fact]
    public void LockStateDetection_CombinesSessionSwitchAndInputDesktop()
    {
        Assert.False(WindowsLockStateMonitor.EvaluateLockState(false, false));
        Assert.True(WindowsLockStateMonitor.EvaluateLockState(true, false));
        Assert.True(WindowsLockStateMonitor.EvaluateLockState(false, true));
        Assert.True(WindowsLockStateMonitor.EvaluateLockState(true, true));
    }

    [Fact]
    public void BlankImageDetection_FlagsSolidBlackAndUniformBuffers()
    {
        const int w = 64, h = 64;
        var black = new byte[w * h * 4];
        Assert.True(ScreenMath.DetectBlankOrUniformBgra(black, w, h, out var reasonBlack));
        Assert.Contains("black", reasonBlack, StringComparison.OrdinalIgnoreCase);

        var solidBlue = new byte[w * h * 4];
        for (int i = 0; i < solidBlue.Length; i += 4)
        {
            solidBlue[i] = 220;
            solidBlue[i + 1] = 180;
            solidBlue[i + 2] = 140;
            solidBlue[i + 3] = 255;
        }
        Assert.True(ScreenMath.DetectBlankOrUniformBgra(solidBlue, w, h, out var reasonUniform));
        Assert.Contains("uniform", reasonUniform, StringComparison.OrdinalIgnoreCase);

        // Gradient / rich desktop content passes
        var rich = new byte[w * h * 4];
        for (int y = 0; y < h; y++)
        {
            for (int x = 0; x < w; x++)
            {
                int idx = (y * w + x) * 4;
                rich[idx] = (byte)((x * 4) % 255);
                rich[idx + 1] = (byte)((y * 4) % 255);
                rich[idx + 2] = (byte)(((x + y) * 3) % 255);
                rich[idx + 3] = 255;
            }
        }
        Assert.False(ScreenMath.DetectBlankOrUniformBgra(rich, w, h, out _));
    }

    [Fact]
    public void DpiCoordinateMapping_MapsNormalizedAndDipToPhysicalAndSendInput()
    {
        // Primary 4K monitor at 150% DPI (144 DPI), secondary 1080p monitor to the right
        var primary = new MonitorBounds(0, @"\\.\DISPLAY1", true, 0, 0, 3840, 2160, 144, 144);
        var secondary = new MonitorBounds(1, @"\\.\DISPLAY2", false, 3840, 0, 1920, 1080, 96, 96);

        Assert.Equal(1.5, primary.Scale);
        Assert.Equal(1.0, secondary.Scale);

        var centerPrimary = ScreenMath.MapNormalizedToPhysicalPoint(0.5, 0.5, primary);
        Assert.InRange(centerPrimary.X, 1919, 1920);
        Assert.InRange(centerPrimary.Y, 1079, 1080);

        // 1000x500 DIP at 150% DPI -> 1500x750 physical
        var dipMapped = ScreenMath.MapDipToPhysicalPoint(1000, 500, primary);
        Assert.Equal(1500, dipMapped.X);
        Assert.Equal(750, dipMapped.Y);

        var virt = ScreenMath.ComputeVirtualScreenBounds([primary, secondary]);
        Assert.Equal(5760, virt.Width);
        Assert.Equal(2160, virt.Height);

        var (ax, ay) = ScreenMath.MapPhysicalToSendInputAbsolute(3840, 0, virt);
        Assert.InRange(ax, 43680, 43700);
        Assert.Equal(0, ay);

        var scaled = ScreenMath.ComputeScaledSize(3840, 2160, maxWidth: 1920);
        Assert.Equal((1920, 1080), scaled);
    }

    [Fact]
    public void ToolSchemas_ContainCoreAndDangerLevelsAndPermissionsAlign()
    {
        var tools = WindowsToolCatalog.GetAllTools();
        Assert.Contains(tools, t => t.Name == "lock_screen" && t.DangerLevel == "low");
        Assert.Contains(tools, t => t.Name == "take_screenshot" && t.DangerLevel == "read");
        Assert.Contains(tools, t => t.Name == "list_monitors" && t.DangerLevel == "read");
        Assert.Contains(tools, t => t.Name == "shutdown" && t.DangerLevel == "high");
        Assert.Contains(tools, t => t.Name == "restart" && t.DangerLevel == "high");
        Assert.Contains(tools, t => t.Name == "sleep" && t.DangerLevel == "high");
        Assert.Contains(tools, t => t.Name == "send_file");
        Assert.Contains(tools, t => t.Name == "get_system_status");
        Assert.Contains(tools, t => t.Name == "list_windows");
        Assert.Contains(tools, t => t.Name == "focus_window");
        Assert.Contains(tools, t => t.Name == "uia_find");
        Assert.Contains(tools, t => t.Name == "uia_invoke");
        Assert.Contains(tools, t => t.Name == "vision_click");
        Assert.Contains(tools, t => t.Name == "vision_type");
        Assert.Contains(tools, t => t.Name == "browser_task");

        var tmpDir = Path.Combine(Path.GetTempPath(), "aiva_perm_test_" + Guid.NewGuid().ToString("N"));
        try
        {
            var perms = new PermissionsStore(tmpDir);
            Assert.True(perms.IsActionPermitted("lock_screen"));
            Assert.True(perms.IsActionPermitted("take_screenshot"));
            Assert.True(perms.IsActionPermitted("list_monitors"));
            Assert.True(perms.IsActionPermitted("set_volume"));
            Assert.True(perms.IsActionPermitted("set_brightness"));
            Assert.True(perms.IsActionPermitted("get_clipboard"));
            Assert.True(perms.IsActionPermitted("set_clipboard"));
            Assert.True(perms.IsActionPermitted("show_notification"));
            Assert.True(perms.IsActionPermitted("send_file"));
            Assert.True(perms.IsActionPermitted("get_system_status"));
            Assert.True(perms.IsActionPermitted("list_windows"));
            Assert.True(perms.IsActionPermitted("focus_window"));
            Assert.True(perms.IsActionPermitted("uia_find"));
            Assert.True(perms.IsActionPermitted("uia_invoke"));
            Assert.True(perms.IsActionPermitted("vision_click"));
            Assert.True(perms.IsActionPermitted("browser_task"));
            Assert.False(perms.IsActionPermitted("shutdown")); // SystemPower defaults false
        }
        finally
        {
            if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
        }
    }
}
