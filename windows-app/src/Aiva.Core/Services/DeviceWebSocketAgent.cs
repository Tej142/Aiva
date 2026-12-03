using System.Collections.ObjectModel;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Security;

namespace Aiva.Core.Services;

public sealed record CommandExecutionResult(string Status, Dictionary<string, object?> Output);

public interface IDeviceCommandExecutor
{
    bool IsPaused { get; set; }
    Task<CommandExecutionResult> ExecuteAsync(string action, JsonElement paramsElement, CancellationToken ct = default);
}

public sealed class LocalActivityEntry
{
    public DateTimeOffset Timestamp { get; init; } = DateTimeOffset.Now;
    public string CommandId { get; init; } = "";
    public string Action { get; init; } = "";
    public string ParamsSummary { get; init; } = "";
    public string Status { get; init; } = "";
    public string Message { get; init; } = "";
    public long LatencyMs { get; init; }
}

public sealed class DeviceStatusEventArgs : EventArgs
{
    public DeviceConnectionState State { get; init; }
    public string Message { get; init; } = "";
}

public sealed class DeviceNotificationEventArgs : EventArgs
{
    public string Type { get; init; } = "";
    public JsonElement Payload { get; init; }
}

/// <summary>
/// Background WebSocket agent speaking /ws/device protocol:
/// query-param device token auth, 20s heartbeat, exponential backoff (1s..30s),
/// command ack + execution + result, and clean stop on 4003/1008 revocation.
/// </summary>
public sealed class DeviceWebSocketAgent : IDisposable
{
    private const int HeartbeatIntervalMs = 20_000;
    private const int InitialBackoffMs = 1_000;
    private const int MaxBackoffMs = 30_000;

    private readonly IConfigStore _configStore;
    private readonly ISecureTokenStore _tokenStore;
    private readonly IDeviceCommandExecutor _executor;
    private readonly string _localAuditFile;
    private readonly SemaphoreSlim _sendLock = new(1, 1);

    private CancellationTokenSource? _runCts;
    private Task? _loopTask;
    private ClientWebSocket? _ws;
    private bool _manualDisconnect;

    public DeviceConnectionState State { get; private set; } = DeviceConnectionState.Disconnected;
    public ObservableCollection<LocalActivityEntry> RecentActivity { get; } = [];

    public event EventHandler<DeviceStatusEventArgs>? StatusChanged;
    public event EventHandler<DeviceNotificationEventArgs>? ServerPushReceived;
    public event EventHandler<LocalActivityEntry>? ActivityRecorded;

    public DeviceWebSocketAgent(
        IConfigStore configStore,
        ISecureTokenStore tokenStore,
        IDeviceCommandExecutor executor,
        string? auditDirectory = null)
    {
        _configStore = configStore;
        _tokenStore = tokenStore;
        _executor = executor;
        var dir = auditDirectory ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aiva");
        Directory.CreateDirectory(dir);
        _localAuditFile = Path.Combine(dir, "local_audit.jsonl");
    }

    public void Start()
    {
        Stop();
        _manualDisconnect = false;
        _runCts = new CancellationTokenSource();
        _loopTask = Task.Run(() => RunLoopAsync(_runCts.Token));
    }

    public void Stop()
    {
        _manualDisconnect = true;
        try { _runCts?.Cancel(); } catch { }
        try { _ws?.Abort(); } catch { }
        SetState(DeviceConnectionState.Disconnected, "Disconnected.");
    }

    private async Task RunLoopAsync(CancellationToken ct)
    {
        int backoffMs = InitialBackoffMs;
        while (!ct.IsCancellationRequested && !_manualDisconnect)
        {
            var secrets = _tokenStore.Load();
            if (string.IsNullOrWhiteSpace(secrets.DeviceToken))
            {
                SetState(DeviceConnectionState.Unregistered, "No device token registered. Sign in first.");
                return;
            }

            var serverUrl = AppConfig.NormalizeServerUrl(_configStore.Load().ServerUrl);
            var wsUrl = AppConfig.ToWebSocketUrl(serverUrl, $"/ws/device?token={Uri.EscapeDataString(secrets.DeviceToken)}");

            SetState(backoffMs > InitialBackoffMs ? DeviceConnectionState.Reconnecting : DeviceConnectionState.Connecting,
                "Connecting to AIVA cloud...");

            bool shouldStopPermanently = false;
            using var ws = new ClientWebSocket();
            _ws = ws;

            try
            {
                await ws.ConnectAsync(new Uri(wsUrl), ct);
                backoffMs = InitialBackoffMs;
                SetState(DeviceConnectionState.Connected, "Connected to AIVA cloud.");

                using var hbCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
                var hbTask = HeartbeatLoopAsync(ws, hbCts.Token);

                shouldStopPermanently = await ReceiveLoopAsync(ws, ct);
                hbCts.Cancel();
                try { await hbTask; } catch { }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                SetState(DeviceConnectionState.Error, $"WebSocket error: {ex.Message}");
            }
            finally
            {
                _ws = null;
            }

            if (shouldStopPermanently || _manualDisconnect || ct.IsCancellationRequested)
            {
                break;
            }

            SetState(DeviceConnectionState.Reconnecting, $"Reconnecting in {backoffMs / 1000}s...");
            try
            {
                await Task.Delay(backoffMs, ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            backoffMs = Math.Min(backoffMs * 2, MaxBackoffMs);
        }
    }

    private async Task HeartbeatLoopAsync(ClientWebSocket ws, CancellationToken ct)
    {
        while (!ct.IsCancellationRequested && ws.State == WebSocketState.Open)
        {
            try
            {
                await Task.Delay(HeartbeatIntervalMs, ct);
                if (ws.State != WebSocketState.Open) break;

                await SendJsonAsync(ws, new
                {
                    v = 1,
                    type = "heartbeat",
                    timestamp = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()
                }, ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch
            {
                break;
            }
        }
    }

    private async Task<bool> ReceiveLoopAsync(ClientWebSocket ws, CancellationToken ct)
    {
        var buffer = new byte[64 * 1024];
        using var ms = new MemoryStream();

        while (!ct.IsCancellationRequested && ws.State == WebSocketState.Open)
        {
            ms.SetLength(0);
            WebSocketReceiveResult result;
            do
            {
                result = await ws.ReceiveAsync(new ArraySegment<byte>(buffer), ct);
                if (result.MessageType == WebSocketMessageType.Close)
                {
                    var closeCode = (int?)result.CloseStatus ?? 0;
                    var reason = result.CloseStatusDescription ?? "";
                    try
                    {
                        await ws.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", CancellationToken.None);
                    }
                    catch
                    {
                        // Best-effort close handshake
                    }
                    if (closeCode == 4003 || reason.Contains("verification_required", StringComparison.OrdinalIgnoreCase) ||
                        reason.Contains("approval_required", StringComparison.OrdinalIgnoreCase))
                    {
                        SetState(DeviceConnectionState.VerificationRequired, string.IsNullOrWhiteSpace(reason) ? "Verification required." : reason);
                        return true;
                    }
                    if (closeCode == 1008 || reason.Contains("revoked", StringComparison.OrdinalIgnoreCase) ||
                        reason.Contains("unauthorized", StringComparison.OrdinalIgnoreCase))
                    {
                        SetState(DeviceConnectionState.Revoked, string.IsNullOrWhiteSpace(reason) ? "Device session revoked." : reason);
                        return true;
                    }
                    return false;
                }
                ms.Write(buffer, 0, result.Count);
            }
            while (!result.EndOfMessage);

            if (result.MessageType != WebSocketMessageType.Text || ms.Length == 0) continue;

            var text = Encoding.UTF8.GetString(ms.ToArray());
            if (HandleIncomingFrame(ws, text, ct))
            {
                return true;
            }
        }
        return false;
    }

    private bool HandleIncomingFrame(ClientWebSocket ws, string rawJson, CancellationToken ct)
    {
        try
        {
            using var doc = JsonDocument.Parse(rawJson);
            var root = doc.RootElement.Clone();
            var type = root.TryGetProperty("type", out var tProp) ? (tProp.GetString() ?? "").ToLowerInvariant() : "";

            switch (type)
            {
                case "connected":
                    SetState(DeviceConnectionState.Connected, "Device online and ready.");
                    return false;

                case "heartbeat_ack":
                    return false;

                case "error":
                {
                    var code = root.TryGetProperty("code", out var cProp) ? (cProp.GetString() ?? "").ToLowerInvariant() : "";
                    var msg = root.TryGetProperty("message", out var mProp) ? (mProp.GetString() ?? "") : "";
                    if (code is "verification_required" or "approval_required")
                    {
                        SetState(DeviceConnectionState.VerificationRequired, msg);
                        return true;
                    }
                    if (code is "revoked" or "unauthorized")
                    {
                        SetState(DeviceConnectionState.Revoked, string.IsNullOrWhiteSpace(msg) ? "Session revoked." : msg);
                        return true;
                    }
                    return false;
                }

                case "revoked":
                {
                    var msg = root.TryGetProperty("message", out var mProp) ? (mProp.GetString() ?? "Device token revoked.") : "Device token revoked.";
                    SetState(DeviceConnectionState.Revoked, msg);
                    return true;
                }

                case "command":
                    _ = Task.Run(() => ExecuteCommandFrameAsync(ws, root, ct), ct);
                    return false;

                default:
                    if (!string.IsNullOrEmpty(type))
                    {
                        ServerPushReceived?.Invoke(this, new DeviceNotificationEventArgs { Type = type, Payload = root });
                    }
                    return false;
            }
        }
        catch
        {
            return false;
        }
    }

    private async Task ExecuteCommandFrameAsync(ClientWebSocket ws, JsonElement root, CancellationToken ct)
    {
        var id = root.TryGetProperty("id", out var idProp) ? (idProp.GetString() ?? "") : "";
        var action = root.TryGetProperty("action", out var actProp) ? (actProp.GetString() ?? "") : "";
        var hasParams = root.TryGetProperty("params", out var paramsEl);
        if (!hasParams)
        {
            using var emptyDoc = JsonDocument.Parse("{}");
            paramsEl = emptyDoc.RootElement.Clone();
        }

        var sw = System.Diagnostics.Stopwatch.StartNew();
        try
        {
            await SendJsonAsync(ws, new { v = 1, type = "ack", id }, ct);
        }
        catch
        {
            // Continue executing even if ack send failed
        }

        CommandExecutionResult execResult;
        try
        {
            execResult = await _executor.ExecuteAsync(action, paramsEl, ct);
        }
        catch (Exception ex)
        {
            execResult = new CommandExecutionResult("error", new Dictionary<string, object?> { ["message"] = ex.Message });
        }
        sw.Stop();

        try
        {
            await SendJsonAsync(ws, new
            {
                v = 1,
                type = "result",
                id,
                status = execResult.Status,
                output = execResult.Output
            }, ct);
        }
        catch
        {
            // Ignore send failure after disconnect
        }

        var summaryMsg = execResult.Output.TryGetValue("message", out var msgObj) ? msgObj?.ToString() ?? "" : "";
        var entry = new LocalActivityEntry
        {
            CommandId = id,
            Action = action,
            ParamsSummary = paramsEl.ToString(),
            Status = execResult.Status,
            Message = summaryMsg,
            LatencyMs = sw.ElapsedMilliseconds
        };
        RecordActivity(entry);
    }

    private void RecordActivity(LocalActivityEntry entry)
    {
        try
        {
            File.AppendAllText(_localAuditFile, JsonSerializer.Serialize(entry) + Environment.NewLine);
        }
        catch
        {
            // Ignore local log write failures
        }
        ActivityRecorded?.Invoke(this, entry);
    }

    private async Task SendJsonAsync(ClientWebSocket ws, object payload, CancellationToken ct)
    {
        var json = JsonSerializer.Serialize(payload);
        var bytes = Encoding.UTF8.GetBytes(json);
        await _sendLock.WaitAsync(ct);
        try
        {
            if (ws.State == WebSocketState.Open)
            {
                await ws.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, ct);
            }
        }
        finally
        {
            _sendLock.Release();
        }
    }

    private void SetState(DeviceConnectionState next, string msg)
    {
        State = next;
        StatusChanged?.Invoke(this, new DeviceStatusEventArgs { State = next, Message = msg });
    }

    public void Dispose()
    {
        Stop();
        _runCts?.Dispose();
        _sendLock.Dispose();
    }
}
