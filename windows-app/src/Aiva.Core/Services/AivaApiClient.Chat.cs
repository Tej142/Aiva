using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Aiva.Core.Models;

namespace Aiva.Core.Services;

public sealed record ChatStreamEvent(
    string EventType,
    string? StatusText = null,
    string? ToolName = null,
    string? ToolStatus = null,
    string? Delta = null,
    int? AudioIndex = null,
    string? AudioText = null,
    string? AudioBase64 = null,
    ChatResponseDto? Final = null,
    string? Error = null);

public sealed partial class AivaApiClient
{
    public async Task<ApiCallResult<List<HistoryItemDto>>> GetHistoryAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/history", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("history", out var arr)
            ? JsonSerializer.Deserialize<List<HistoryItemDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> ClearHistoryAsync(CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, "/api/history", null, authorize: true, ct);

    public async Task<ApiCallResult<string>> TranscribeAudioAsync(byte[] wavBytes, string fileName = "speech.wav", CancellationToken ct = default)
    {
        var token = await EnsureFreshAccessTokenAsync(ct);
        var url = BaseUrl + "/api/voice/transcribe";
        using var form = new MultipartFormDataContent();
        var fileContent = new ByteArrayContent(wavBytes);
        fileContent.Headers.ContentType = new MediaTypeHeaderValue("audio/wav");
        form.Add(fileContent, "audio", fileName);

        using var req = new HttpRequestMessage(HttpMethod.Post, url) { Content = form };
        if (!string.IsNullOrWhiteSpace(token))
        {
            req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        }

        try
        {
            using var resp = await _http.SendAsync(req, ct);
            var raw = await resp.Content.ReadAsStringAsync(ct);
            if (!resp.IsSuccessStatusCode)
            {
                var (code, msg, gate) = ParseErrorBody(raw, resp.StatusCode);
                return new(false, resp.StatusCode, null, code, msg, gate);
            }
            using var doc = JsonDocument.Parse(raw);
            var txt = doc.RootElement.TryGetProperty("text", out var t) ? (t.GetString() ?? "") : "";
            return new(true, resp.StatusCode, txt, "", "");
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            return new(false, HttpStatusCode.ServiceUnavailable, null, "network_error", ex.Message);
        }
    }

    public async Task StreamChatAsync(
        string message,
        string sessionId,
        bool includeAudio,
        Func<ChatStreamEvent, Task> onEvent,
        CancellationToken ct = default)
    {
        var token = await EnsureFreshAccessTokenAsync(ct);
        var url = BaseUrl + "/api/chat/stream";
        using var req = new HttpRequestMessage(HttpMethod.Post, url)
        {
            Content = new StringContent(
                JsonSerializer.Serialize(new { message, session_id = sessionId, include_audio = includeAudio }),
                Encoding.UTF8,
                "application/json")
        };
        if (!string.IsNullOrWhiteSpace(token))
        {
            req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        }

        using var resp = await _http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!resp.IsSuccessStatusCode)
        {
            var errRaw = await resp.Content.ReadAsStringAsync(ct);
            var (_, msg, _) = ParseErrorBody(errRaw, resp.StatusCode);
            await onEvent(new ChatStreamEvent("error", Error: msg));
            return;
        }

        await using var stream = await resp.Content.ReadAsStreamAsync(ct);
        using var reader = new StreamReader(stream, Encoding.UTF8);

        string currentEvent = "message";
        var dataLines = new List<string>();

        while (!ct.IsCancellationRequested)
        {
            var line = await reader.ReadLineAsync(ct);
            if (line == null) break;

            if (line.Length == 0)
            {
                if (dataLines.Count > 0)
                {
                    var evt = ParseSsePayload(currentEvent, string.Join("\n", dataLines));
                    if (evt != null) await onEvent(evt);
                    dataLines.Clear();
                }
                currentEvent = "message";
                continue;
            }

            if (line.StartsWith(':')) continue;
            if (line.StartsWith("event:", StringComparison.OrdinalIgnoreCase))
            {
                currentEvent = line[6..].Trim();
            }
            else if (line.StartsWith("data:", StringComparison.OrdinalIgnoreCase))
            {
                dataLines.Add(line[5..].TrimStart());
            }
        }

        if (dataLines.Count > 0)
        {
            var evt = ParseSsePayload(currentEvent, string.Join("\n", dataLines));
            if (evt != null) await onEvent(evt);
        }
    }

    public static ChatStreamEvent? ParseSsePayload(string eventName, string json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try
        {
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            return eventName switch
            {
                "status" => new ChatStreamEvent("status",
                    StatusText: root.TryGetProperty("status", out var s) ? s.GetString() : ""),
                "tool" => new ChatStreamEvent("tool",
                    ToolName: root.TryGetProperty("name", out var n) ? n.GetString() : "",
                    ToolStatus: root.TryGetProperty("status", out var st) ? st.GetString() : ""),
                "delta" => new ChatStreamEvent("delta",
                    Delta: root.TryGetProperty("delta", out var d) ? d.GetString() : ""),
                "delta_reset" => new ChatStreamEvent("delta_reset"),
                "audio_chunk" => new ChatStreamEvent("audio_chunk",
                    AudioIndex: root.TryGetProperty("index", out var ix) ? ix.GetInt32() : 0,
                    AudioText: root.TryGetProperty("text", out var tx) ? tx.GetString() : "",
                    AudioBase64: root.TryGetProperty("audio_base64", out var ab) ? ab.GetString() : ""),
                "final" => new ChatStreamEvent("final",
                    Final: JsonSerializer.Deserialize<ChatResponseDto>(json, JsonOpts)),
                "error" => new ChatStreamEvent("error",
                    Error: root.TryGetProperty("error", out var er) ? er.GetString() : "Chat error."),
                _ => null
            };
        }
        catch
        {
            return null;
        }
    }
}
