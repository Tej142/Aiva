using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

/// <summary>
/// Parity verification against Electron windows-agent capabilities and permission defaults.
/// </summary>
public sealed class ParityTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_parity_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Theory]
    [InlineData("open_url")]
    [InlineData("open_app")]
    [InlineData("close_app")]
    [InlineData("list_running_apps")]
    [InlineData("media_play_pause")]
    [InlineData("media_next")]
    [InlineData("media_prev")]
    [InlineData("volume_mute")]
    [InlineData("volume_set")]
    [InlineData("type_text")]
    [InlineData("press_key")]
    [InlineData("hotkey")]
    [InlineData("screenshot")]
    [InlineData("lock_screen")]
    [InlineData("get_device_info")]
    [InlineData("list_files")]
    [InlineData("search_files")]
    [InlineData("open_folder")]
    [InlineData("open_file")]
    [InlineData("brightness_set")]
    [InlineData("clipboard_get")]
    [InlineData("clipboard_set")]
    [InlineData("show_toast")]
    public void PermissionsStore_PermitsAllParityAndNativeActionsByDefault(string action)
    {
        var perms = new PermissionsStore(_tempDir);
        Assert.True(perms.IsActionPermitted(action));
    }

    [Theory]
    [InlineData("shutdown")]
    [InlineData("restart")]
    [InlineData("sleep")]
    [InlineData("hibernate")]
    public void PermissionsStore_BlocksDestructivePowerActionsByDefaultUntilEnabled(string action)
    {
        var perms = new PermissionsStore(_tempDir);
        Assert.False(perms.IsActionPermitted(action));
        Assert.True(CommandValidator.RequiresExplicitConfirmation(action));

        perms.Update(p => p.SystemPower = true);
        Assert.True(perms.IsActionPermitted(action));
    }
}
