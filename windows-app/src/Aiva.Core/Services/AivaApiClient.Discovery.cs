using System.Text.Json;
using Aiva.Core.Models;

namespace Aiva.Core.Services;

public sealed partial class AivaApiClient
{
    public Task<ApiCallResult<DiscoveryStatusDto>> GetDiscoveryStatusAsync(CancellationToken ct = default) =>
        SendJsonAsync<DiscoveryStatusDto>(HttpMethod.Get, "/discovery/status", null, authorize: true, ct);

    public Task<ApiCallResult<DiscoveryStatusDto>> ToggleDiscoveryAsync(bool enabled, CancellationToken ct = default) =>
        SendJsonAsync<DiscoveryStatusDto>(HttpMethod.Post, "/discovery/toggle", new { enabled }, authorize: true, ct);

    public async Task<ApiCallResult<DiscoveryRunDto>> RunDiscoveryNowAsync(string? topic = null, CancellationToken ct = default)
    {
        var body = string.IsNullOrWhiteSpace(topic) ? new object() : new { topic = topic.Trim() };
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Post, "/discovery/run-now", body, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);

        DiscoveryRunDto? run = null;
        if (raw.Data.TryGetProperty("run", out var rProp))
        {
            if (rProp.ValueKind == JsonValueKind.Object && rProp.TryGetProperty("run", out var nested) && nested.ValueKind == JsonValueKind.Object)
            {
                run = JsonSerializer.Deserialize<DiscoveryRunDto>(nested.GetRawText(), JsonOpts);
            }
            else if (rProp.ValueKind == JsonValueKind.Object)
            {
                run = JsonSerializer.Deserialize<DiscoveryRunDto>(rProp.GetRawText(), JsonOpts);
            }
        }
        return new(true, raw.StatusCode, run, "", "");
    }

    public async Task<ApiCallResult<List<DiscoveryItemDto>>> GetDiscoveryItemsAsync(
        string? status = null,
        string? kind = null,
        string? query = null,
        CancellationToken ct = default)
    {
        var qs = new List<string>();
        if (!string.IsNullOrWhiteSpace(status)) qs.Add("status=" + Uri.EscapeDataString(status.Trim()));
        if (!string.IsNullOrWhiteSpace(kind)) qs.Add("kind=" + Uri.EscapeDataString(kind.Trim()));
        if (!string.IsNullOrWhiteSpace(query)) qs.Add("q=" + Uri.EscapeDataString(query.Trim()));
        var suffix = qs.Count > 0 ? "?" + string.Join("&", qs) : "";

        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/discovery/items" + suffix, null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("items", out var arr)
            ? JsonSerializer.Deserialize<List<DiscoveryItemDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public async Task<ApiCallResult<DiscoveryItemDto>> PatchDiscoveryItemAsync(
        string itemId,
        string? action = null,
        string? status = null,
        bool? pinned = null,
        CancellationToken ct = default)
    {
        var body = new Dictionary<string, object?>();
        if (!string.IsNullOrWhiteSpace(action)) body["action"] = action.Trim();
        if (!string.IsNullOrWhiteSpace(status)) body["status"] = status.Trim();
        if (pinned.HasValue) body["pinned"] = pinned.Value;

        var raw = await SendJsonAsync<JsonElement>(
            HttpMethod.Patch,
            $"/discovery/items/{Uri.EscapeDataString(itemId)}",
            body,
            authorize: true,
            ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dto = raw.Data.TryGetProperty("item", out var itemProp)
            ? JsonSerializer.Deserialize<DiscoveryItemDto>(itemProp.GetRawText(), JsonOpts)
            : null;
        return new(true, raw.StatusCode, dto, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteDiscoveryItemAsync(string itemId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/discovery/items/{Uri.EscapeDataString(itemId)}", null, authorize: true, ct);

    public async Task<ApiCallResult<List<DiscoveryTopicDto>>> GetDiscoveryTopicsAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/discovery/topics", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("topics", out var arr)
            ? JsonSerializer.Deserialize<List<DiscoveryTopicDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public async Task<ApiCallResult<DiscoveryTopicDto>> AddDiscoveryTopicAsync(string topic, int priority = 60, CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(
            HttpMethod.Post,
            "/discovery/topics",
            new { topic = topic.Trim(), priority },
            authorize: true,
            ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dto = raw.Data.TryGetProperty("topic", out var tProp)
            ? JsonSerializer.Deserialize<DiscoveryTopicDto>(tProp.GetRawText(), JsonOpts)
            : null;
        return new(true, raw.StatusCode, dto, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteDiscoveryTopicAsync(string topicId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/discovery/topics?id={Uri.EscapeDataString(topicId)}", null, authorize: true, ct);

    public async Task<ApiCallResult<List<DiscoveryRunDto>>> GetDiscoveryRunsAsync(int limit = 30, CancellationToken ct = default)
    {
        var lim = Math.Clamp(limit, 1, 100);
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, $"/discovery/runs?limit={lim}", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("runs", out var arr)
            ? JsonSerializer.Deserialize<List<DiscoveryRunDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }
}
