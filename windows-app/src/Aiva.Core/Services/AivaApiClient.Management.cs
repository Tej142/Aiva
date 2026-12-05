using System.Text.Json;
using Aiva.Core.Models;

namespace Aiva.Core.Services;

public sealed class WhatsAppLinkStartResult
{
    public string PhoneMasked { get; set; } = "";
    public string LinkCode { get; set; } = "";
    public string VerifyMode { get; set; } = "inbound";
    public string WaMeUrl { get; set; } = "";
    public string Instructions { get; set; } = "";
}

public sealed class WhatsAppOverviewDto
{
    public bool Enabled { get; set; }
    public string VerifyMode { get; set; } = "inbound";
    public string GateState { get; set; } = "";
    public string PendingCode { get; set; } = "";
    public string SessionState { get; set; } = "UNLINKED";
    public string LinkedPhoneMasked { get; set; } = "";
}

public sealed partial class AivaApiClient
{
    public Task<ApiCallResult<MemoryOverviewResponse>> GetMemoryOverviewAsync(string? type = null, string? query = null, CancellationToken ct = default)
    {
        var qs = new List<string>();
        if (!string.IsNullOrWhiteSpace(type)) qs.Add("type=" + Uri.EscapeDataString(type));
        if (!string.IsNullOrWhiteSpace(query)) qs.Add("q=" + Uri.EscapeDataString(query));
        var suffix = qs.Count > 0 ? "?" + string.Join("&", qs) : "";
        return SendJsonAsync<MemoryOverviewResponse>(HttpMethod.Get, "/api/memory" + suffix, null, authorize: true, ct);
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteMemoryAsync(string memoryId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/api/memory/{Uri.EscapeDataString(memoryId)}", null, authorize: true, ct);

    public Task<ApiCallResult<ApiStatusMessage>> ForgetAllMemoriesAsync(CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/memory/forget-all", new { confirm = true }, authorize: true, ct);

    public async Task<ApiCallResult<MemorySettingsDto>> UpdateMemorySettingsAsync(MemorySettingsDto settings, CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Patch, "/api/memory/settings", settings, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dto = raw.Data.TryGetProperty("settings", out var s)
            ? JsonSerializer.Deserialize<MemorySettingsDto>(s.GetRawText(), JsonOpts)
            : settings;
        return new(true, raw.StatusCode, dto, "", "");
    }

    public async Task<ApiCallResult<string>> ExportMemoriesRawJsonAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/memory/export", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        return new(true, raw.StatusCode, JsonSerializer.Serialize(raw.Data, new JsonSerializerOptions { WriteIndented = true }), "", "");
    }

    public async Task<ApiCallResult<List<ReminderDto>>> GetRemindersAsync(string? status = null, CancellationToken ct = default)
    {
        var suffix = string.IsNullOrWhiteSpace(status) ? "" : "?status=" + Uri.EscapeDataString(status.Trim());
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/reminders" + suffix, null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("reminders", out var arr)
            ? JsonSerializer.Deserialize<List<ReminderDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public async Task<ApiCallResult<ReminderDto>> CreateReminderAsync(string text, double dueAtEpochSeconds, string? recurrence = null, CancellationToken ct = default)
    {
        var body = new Dictionary<string, object?>
        {
            ["text"] = text.Trim(),
            ["due_at"] = dueAtEpochSeconds,
            ["channel"] = "hud"
        };
        if (!string.IsNullOrWhiteSpace(recurrence))
        {
            body["recurrence"] = recurrence.Trim();
        }
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Post, "/api/reminders", body, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dto = raw.Data.TryGetProperty("reminder", out var rem)
            ? JsonSerializer.Deserialize<ReminderDto>(rem.GetRawText(), JsonOpts)
            : null;
        return new(true, raw.StatusCode, dto, "", "");
    }

    public async Task<ApiCallResult<ReminderDto>> UpdateReminderAsync(string reminderId, string? status = null, string? text = null, double? dueAt = null, CancellationToken ct = default)
    {
        var body = new Dictionary<string, object?>();
        if (!string.IsNullOrWhiteSpace(status)) body["status"] = status.Trim();
        if (!string.IsNullOrWhiteSpace(text)) body["text"] = text.Trim();
        if (dueAt.HasValue) body["due_at"] = dueAt.Value;
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Patch, $"/api/reminders/{Uri.EscapeDataString(reminderId)}", body, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var dto = raw.Data.TryGetProperty("reminder", out var rem)
            ? JsonSerializer.Deserialize<ReminderDto>(rem.GetRawText(), JsonOpts)
            : null;
        return new(true, raw.StatusCode, dto, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteReminderAsync(string reminderId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/api/reminders/{Uri.EscapeDataString(reminderId)}", null, authorize: true, ct);

    public async Task<ApiCallResult<WhatsAppOverviewDto>> GetWhatsAppStatusAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/whatsapp/status", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);

        var dto = new WhatsAppOverviewDto();
        if (raw.Data.TryGetProperty("data", out var data))
        {
            dto.Enabled = data.TryGetProperty("whatsapp_enabled", out var we) && we.ValueKind == JsonValueKind.True;
            dto.VerifyMode = data.TryGetProperty("verify_mode", out var vm) ? (vm.GetString() ?? "inbound") : "inbound";
            dto.GateState = data.TryGetProperty("gate_state", out var gs) ? (gs.GetString() ?? "") : "";
            dto.PendingCode = data.TryGetProperty("pending_code", out var pc) && pc.ValueKind == JsonValueKind.String ? (pc.GetString() ?? "") : "";
            if (data.TryGetProperty("session", out var ses) && ses.TryGetProperty("session_state", out var ss))
            {
                dto.SessionState = ss.GetString() ?? "UNLINKED";
            }
            if (data.TryGetProperty("links", out var links) && links.ValueKind == JsonValueKind.Array)
            {
                foreach (var ln in links.EnumerateArray())
                {
                    if (ln.TryGetProperty("phone_masked", out var pm) && pm.ValueKind == JsonValueKind.String)
                    {
                        dto.LinkedPhoneMasked = pm.GetString() ?? "";
                        break;
                    }
                }
            }
        }
        return new(true, raw.StatusCode, dto, "", "");
    }

    public async Task<ApiCallResult<WhatsAppLinkStartResult>> StartWhatsAppLinkAsync(string phone, CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Post, "/api/whatsapp/link/start", new { phone = phone.Trim() }, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);

        var res = new WhatsAppLinkStartResult();
        if (raw.Data.TryGetProperty("data", out var data))
        {
            res.PhoneMasked = data.TryGetProperty("phone_masked", out var pm) ? (pm.GetString() ?? "") : "";
            res.LinkCode = data.TryGetProperty("link_code", out var lc) ? (lc.GetString() ?? "") : "";
            res.VerifyMode = data.TryGetProperty("verify_mode", out var vm) ? (vm.GetString() ?? "inbound") : "inbound";
            res.WaMeUrl = data.TryGetProperty("wa_me_url", out var wm) ? (wm.GetString() ?? "") : "";
            res.Instructions = data.TryGetProperty("instructions", out var ins) ? (ins.GetString() ?? "") : "";
        }
        return new(true, raw.StatusCode, res, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> VerifyOutboundWhatsAppAsync(string code, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/whatsapp/link/verify-outbound", new { code = code.Trim() }, authorize: true, ct);

    public Task<ApiCallResult<ApiStatusMessage>> UnlinkWhatsAppAsync(CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/whatsapp/link/unlink", new { }, authorize: true, ct);

    public Task<ApiCallResult<ApiStatusMessage>> SendWhatsAppTestAsync(CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Post, "/api/whatsapp/test", new { }, authorize: true, ct);

    public async Task<ApiCallResult<List<WhatsAppContactDto>>> GetWhatsAppContactsAsync(CancellationToken ct = default)
    {
        var raw = await SendJsonAsync<JsonElement>(HttpMethod.Get, "/api/whatsapp/contacts", null, authorize: true, ct);
        if (!raw.Ok) return new(false, raw.StatusCode, null, raw.ErrorCode, raw.ErrorMessage, raw.GateState);
        var list = raw.Data.TryGetProperty("contacts", out var arr)
            ? JsonSerializer.Deserialize<List<WhatsAppContactDto>>(arr.GetRawText(), JsonOpts) ?? []
            : [];
        return new(true, raw.StatusCode, list, "", "");
    }

    public Task<ApiCallResult<ApiStatusMessage>> AddWhatsAppContactAsync(string displayName, string phone, string aliasesCsv, CancellationToken ct = default)
    {
        var aliases = aliasesCsv.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        return SendJsonAsync<ApiStatusMessage>(
            HttpMethod.Post,
            "/api/whatsapp/contacts",
            new { display_name = displayName.Trim(), phone = phone.Trim(), aliases, trusted = true },
            authorize: true,
            ct);
    }

    public Task<ApiCallResult<ApiStatusMessage>> DeleteWhatsAppContactAsync(string contactId, CancellationToken ct = default) =>
        SendJsonAsync<ApiStatusMessage>(HttpMethod.Delete, $"/api/whatsapp/contacts/{Uri.EscapeDataString(contactId)}", null, authorize: true, ct);
}
