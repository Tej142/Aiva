using System.Net;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class DeviceProtocolTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_dev_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Fact]
    public void PermissionsStore_EnforcesPathAndSensitiveFilters()
    {
        var root = Path.Combine(_tempDir, "UserHome");
        Directory.CreateDirectory(root);
        var perms = new PermissionsStore(_tempDir, [root]);

        Assert.True(perms.IsActionPermitted("lock_screen"));
        Assert.True(perms.IsActionPermitted("list_files"));
        Assert.False(perms.IsActionPermitted("shutdown"));
        Assert.False(perms.IsActionPermitted("unknown_shell_exec"));

        Assert.True(perms.IsPathAllowed(Path.Combine(root, "Downloads", "report.pdf")));
        Assert.False(perms.IsPathAllowed(@"C:\Windows\System32\cmd.exe"));
        Assert.True(PermissionsStore.IsSensitiveEntry(".env", @"D:\TestHome\.env"));
        Assert.True(PermissionsStore.IsSensitiveEntry("id_rsa", @"D:\TestHome\.ssh\id_rsa"));
        Assert.False(PermissionsStore.IsSensitiveEntry("notes.txt", @"D:\TestHome\Downloads\notes.txt"));
    }

    [Fact]
    public void CommandValidator_EnforcesAppAndUrlAllowlists()
    {
        Assert.True(CommandValidator.TryResolveAllowedApp("notepad", out var exe));
        Assert.Equal("notepad.exe", exe);
        Assert.False(CommandValidator.TryResolveAllowedApp("format.com", out _));

        Assert.True(CommandValidator.TryValidateHttpUrl("https://aivaserve.duckdns.org", out _));
        Assert.False(CommandValidator.TryValidateHttpUrl("file:///C:/Windows/win.ini", out _));
        Assert.False(CommandValidator.TryValidateHttpUrl("javascript:alert(1)", out _));
        Assert.True(CommandValidator.RequiresExplicitConfirmation("shutdown"));
        Assert.False(CommandValidator.RequiresExplicitConfirmation("lock_screen"));
    }

    [Fact]
    public async Task WebSocketAgent_AuthenticatesHeartbeatsAndReturnsCommandResult()
    {
        using var listener = new HttpListener();
        int port = 49152 + Random.Shared.Next(1000, 10000);
        listener.Prefixes.Add($"http://127.0.0.1:{port}/");
        listener.Start();

        string? receivedQueryToken = null;
        string? ackId = null;
        string? resultStatus = null;
        string? resultMessage = null;
        var serverDone = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);

        _ = Task.Run(async () =>
        {
            try
            {
                var ctx = await listener.GetContextAsync();
                receivedQueryToken = ctx.Request.QueryString["token"];
                var wsCtx = await ctx.AcceptWebSocketAsync(null);
                var ws = wsCtx.WebSocket;

                // Send connected frame
                var connBytes = Encoding.UTF8.GetBytes("""{"v":1,"type":"connected","device_id":"d1","device_name":"TestPC","server_time":123}""");
                await ws.SendAsync(connBytes, WebSocketMessageType.Text, true, CancellationToken.None);

                // Send command frame
                var cmdBytes = Encoding.UTF8.GetBytes("""{"v":1,"type":"command","id":"cmd-42","device_id":"d1","action":"lock_screen","params":{}}""");
                await ws.SendAsync(cmdBytes, WebSocketMessageType.Text, true, CancellationToken.None);

                var buf = new byte[4096];
                for (int i = 0; i < 4; i++)
                {
                    var r = await ws.ReceiveAsync(buf, CancellationToken.None);
                    var msg = Encoding.UTF8.GetString(buf, 0, r.Count);
                    using var doc = JsonDocument.Parse(msg);
                    var tp = doc.RootElement.GetProperty("type").GetString();
                    if (tp == "ack") ackId = doc.RootElement.GetProperty("id").GetString();
                    if (tp == "result")
                    {
                        resultStatus = doc.RootElement.GetProperty("status").GetString();
                        resultMessage = doc.RootElement.GetProperty("output").GetProperty("message").GetString();
                        break;
                    }
                }
                await ws.CloseAsync(WebSocketCloseStatus.NormalClosure, "done", CancellationToken.None);
                serverDone.TrySetResult();
            }
            catch (Exception ex)
            {
                serverDone.TrySetException(ex);
            }
        });

        var cfgStore = new ConfigStore(_tempDir);
        cfgStore.Save(new Aiva.Core.Models.AppConfig { ServerUrl = $"http://127.0.0.1:{port}" });
        var tokStore = new DpapiTokenStore(_tempDir);
        tokStore.Save(new AuthSecretsSnapshot { DeviceToken = "aiva_dev_test99" });

        var fakeExec = new FakeExecutor();
        using var agent = new DeviceWebSocketAgent(cfgStore, tokStore, fakeExec, _tempDir);
        agent.Start();

        await Task.WhenAny(serverDone.Task, Task.Delay(5000));
        agent.Stop();
        listener.Stop();

        Assert.Null(serverDone.Task.Exception);
        Assert.True(serverDone.Task.IsCompletedSuccessfully, $"Agent state: {agent.State}");
        Assert.Equal("aiva_dev_test99", receivedQueryToken);
        Assert.Equal("cmd-42", ackId);
        Assert.Equal("success", resultStatus);
        Assert.Equal("Laptop locked.", resultMessage);
    }

    private sealed class FakeExecutor : IDeviceCommandExecutor
    {
        public bool IsPaused { get; set; }
        public Task<CommandExecutionResult> ExecuteAsync(string action, JsonElement paramsElement, CancellationToken ct = default) =>
            Task.FromResult(new CommandExecutionResult("success", new Dictionary<string, object?> { ["message"] = "Laptop locked." }));
    }
}
