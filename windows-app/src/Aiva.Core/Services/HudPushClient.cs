using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Security;

namespace Aiva.Core.Services;

/// <summary>
/// Connects to /ws/hud?token=&lt;access_token&gt; to receive live reminders,
/// verification_unlocked notifications, workflow updates, and session_revoked notices.
/// </summary>
public sealed class HudPushClient : IDisposable
{
    private readonly IConfigStore _configStore;
    private readonly ISecureTokenStore _tokenStore;
    private CancellationTokenSource? _cts;
    private bool _stopped;

    public event EventHandler<DeviceNotificationEventArgs>? MessageReceived;
    public event EventHandler<string>? SessionRevoked;

    public HudPushClient(IConfigStore configStore, ISecureTokenStore tokenStore)
    {
        _configStore = configStore;
        _tokenStore = tokenStore;
    }

    public void Start()
    {
        Stop();
        _stopped = false;
        _cts = new CancellationTokenSource();
        _ = Task.Run(() => LoopAsync(_cts.Token));
    }

    public void Stop()
    {
        _stopped = true;
        try { _cts?.Cancel(); } catch { }
    }

    private async Task LoopAsync(CancellationToken ct)
    {
        int backoffMs = 2000;
        while (!ct.IsCancellationRequested && !_stopped)
        {
            var token = _tokenStore.Load().AccessToken;
            if (string.IsNullOrWhiteSpace(token)) return;

            var wsUrl = AppConfig.ToWebSocketUrl(
                _configStore.Load().ServerUrl,
                $"/ws/hud?token={Uri.EscapeDataString(token)}");

            using var ws = new ClientWebSocket();
            try
            {
                await ws.ConnectAsync(new Uri(wsUrl), ct);
                backoffMs = 2000;

                var buffer = new byte[32 * 1024];
                using var ms = new MemoryStream();
                while (!ct.IsCancellationRequested && ws.State == WebSocketState.Open)
                {
                    ms.SetLength(0);
                    WebSocketReceiveResult res;
                    do
                    {
                        res = await ws.ReceiveAsync(new ArraySegment<byte>(buffer), ct);
                        if (res.MessageType == WebSocketMessageType.Close) break;
                        ms.Write(buffer, 0, res.Count);
                    } while (!res.EndOfMessage);

                    if (res.MessageType == WebSocketMessageType.Close) break;
                    if (res.MessageType != WebSocketMessageType.Text || ms.Length == 0) continue;

                    using var doc = JsonDocument.Parse(Encoding.UTF8.GetString(ms.ToArray()));
                    var root = doc.RootElement.Clone();
                    var type = root.TryGetProperty("type", out var tp) ? (tp.GetString() ?? "") : "";
                    if (type == "session_revoked")
                    {
                        var reason = root.TryGetProperty("reason", out var rp) ? (rp.GetString() ?? "revoked") : "revoked";
                        SessionRevoked?.Invoke(this, reason);
                        return;
                    }
                    if (!string.IsNullOrEmpty(type))
                    {
                        MessageReceived?.Invoke(this, new DeviceNotificationEventArgs { Type = type, Payload = root });
                    }
                }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                break;
            }
            catch
            {
                // Retry with backoff
            }

            if (_stopped || ct.IsCancellationRequested) break;
            try { await Task.Delay(backoffMs, ct); } catch { break; }
            backoffMs = Math.Min(backoffMs * 2, 30000);
        }
    }

    public void Dispose() => Stop();
}
