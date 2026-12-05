using System.Text.Json.Serialization;

namespace Aiva.Core.Models;

public sealed class TokenPair
{
    [JsonPropertyName("access_token")]
    public string AccessToken { get; set; } = "";

    [JsonPropertyName("refresh_token")]
    public string RefreshToken { get; set; } = "";

    [JsonPropertyName("token_type")]
    public string TokenType { get; set; } = "Bearer";

    [JsonPropertyName("expires_in")]
    public long ExpiresIn { get; set; }
}

public sealed class UserProfile
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("email")]
    public string Email { get; set; } = "";

    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("onboarded")]
    public int Onboarded { get; set; }

    [JsonPropertyName("gate_state")]
    public string GateState { get; set; } = "active";

    [JsonPropertyName("auth_source")]
    public string AuthSource { get; set; } = "email_otp";

    [JsonPropertyName("is_admin")]
    public bool IsAdmin { get; set; }

    [JsonPropertyName("whatsapp_linked")]
    public bool WhatsAppLinked { get; set; }

    [JsonPropertyName("verified_phone_masked")]
    public string VerifiedPhoneMasked { get; set; } = "";

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}

public sealed class ApiStatusMessage
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("error")]
    public string Error { get; set; } = "";

    [JsonPropertyName("code")]
    public string Code { get; set; } = "";

    [JsonPropertyName("gate_state")]
    public string GateState { get; set; } = "";
}

public sealed class VerifyOtpResponse
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("user")]
    public UserProfile? User { get; set; }

    [JsonPropertyName("tokens")]
    public TokenPair? Tokens { get; set; }
}

public sealed class RefreshResponse
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("tokens")]
    public TokenPair? Tokens { get; set; }
}

public sealed class DeviceStateDto
{
    [JsonPropertyName("locked")]
    public bool Locked { get; set; }

    [JsonPropertyName("paused")]
    public bool Paused { get; set; }

    [JsonPropertyName("battery")]
    public Dictionary<string, object?>? Battery { get; set; }
}

public sealed class DeviceDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("user_id")]
    public string UserId { get; set; } = "";

    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "windows";

    [JsonPropertyName("app_version")]
    public string AppVersion { get; set; } = "1.0.0";

    [JsonPropertyName("status")]
    public string Status { get; set; } = "offline";

    [JsonPropertyName("is_online")]
    public bool IsOnline { get; set; }

    [JsonPropertyName("approved")]
    public bool Approved { get; set; } = true;

    [JsonPropertyName("capabilities")]
    public List<Aiva.Core.Services.DeviceToolSchema> Capabilities { get; set; } = [];

    [JsonPropertyName("state")]
    public DeviceStateDto? State { get; set; }

    [JsonPropertyName("last_seen")]
    public double LastSeen { get; set; }

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}

public sealed class AuthMeResponse
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("user")]
    public UserProfile? User { get; set; }

    [JsonPropertyName("devices")]
    public List<DeviceDto> Devices { get; set; } = [];
}

public sealed class RegisterDeviceResponse
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("code")]
    public string Code { get; set; } = "";

    [JsonPropertyName("gate_state")]
    public string GateState { get; set; } = "";

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("device")]
    public DeviceDto? Device { get; set; }

    [JsonPropertyName("device_token")]
    public string DeviceToken { get; set; } = "";

    [JsonPropertyName("tokens")]
    public TokenPair? Tokens { get; set; }

    [JsonPropertyName("requires_approval")]
    public bool RequiresApproval { get; set; }
}

public sealed class ArtifactDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("filename")]
    public string Filename { get; set; } = "";

    [JsonPropertyName("mime_type")]
    public string MimeType { get; set; } = "";

    [JsonPropertyName("size_bytes")]
    public long SizeBytes { get; set; }

    [JsonPropertyName("sha256")]
    public string Sha256 { get; set; } = "";

    [JsonPropertyName("url")]
    public string Url { get; set; } = "";

    [JsonPropertyName("signed_url")]
    public string SignedUrl { get; set; } = "";

    [JsonPropertyName("expires_at")]
    public double ExpiresAt { get; set; }
}

public sealed class ArtifactUploadTicketDto
{
    [JsonPropertyName("artifact_id")]
    public string ArtifactId { get; set; } = "";

    [JsonPropertyName("upload_path")]
    public string UploadPath { get; set; } = "";

    [JsonPropertyName("mime_type")]
    public string MimeType { get; set; } = "";

    [JsonPropertyName("expires_at")]
    public double ExpiresAt { get; set; }
}

public sealed class DeviceApprovalDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = "";

    [JsonPropertyName("device_name")]
    public string DeviceName { get; set; } = "";

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("status")]
    public string Status { get; set; } = "pending";

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}

public sealed class AuditLogEntry
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("device_id")]
    public string? DeviceId { get; set; }

    [JsonPropertyName("action")]
    public string Action { get; set; } = "";

    [JsonPropertyName("params_json")]
    public string ParamsJson { get; set; } = "";

    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("result_json")]
    public string ResultJson { get; set; } = "";

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }

    [JsonPropertyName("completed_at")]
    public double? CompletedAt { get; set; }
}

public sealed class HistoryItemDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("role")]
    public string Role { get; set; } = "";

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("channel")]
    public string Channel { get; set; } = "hud";

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}

public sealed class ChatSourceDto
{
    [JsonPropertyName("title")]
    public string Title { get; set; } = "";

    [JsonPropertyName("url")]
    public string Url { get; set; } = "";

    [JsonPropertyName("retrieved_at")]
    public string RetrievedAt { get; set; } = "";
}

public sealed class ChatResponseDto
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("query")]
    public string Query { get; set; } = "";

    [JsonPropertyName("response")]
    public string Response { get; set; } = "";

    [JsonPropertyName("speech_text")]
    public string SpeechText { get; set; } = "";

    [JsonPropertyName("sources")]
    public List<ChatSourceDto> Sources { get; set; } = [];

    [JsonPropertyName("route")]
    public string Route { get; set; } = "";

    [JsonPropertyName("tag")]
    public string Tag { get; set; } = "";

    [JsonPropertyName("tier")]
    public int Tier { get; set; }

    [JsonPropertyName("tools")]
    public List<string> Tools { get; set; } = [];

    [JsonPropertyName("audio_base64")]
    public string? AudioBase64 { get; set; }

    [JsonPropertyName("error")]
    public string? Error { get; set; }
}

public sealed class MemoryItemDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("type")]
    public string Type { get; set; } = "semantic";

    [JsonPropertyName("content")]
    public string Content { get; set; } = "";

    [JsonPropertyName("summary")]
    public string Summary { get; set; } = "";

    [JsonPropertyName("importance")]
    public double Importance { get; set; }

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}

public sealed class ReminderDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("text")]
    public string Text { get; set; } = "";

    [JsonPropertyName("due_at")]
    public double DueAt { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "pending";

    [JsonPropertyName("channel")]
    public string Channel { get; set; } = "hud";

    [JsonPropertyName("recurrence")]
    public string? Recurrence { get; set; }
}

public sealed class MemorySettingsDto
{
    [JsonPropertyName("memory_enabled")]
    public bool MemoryEnabled { get; set; } = true;

    [JsonPropertyName("learning_paused")]
    public bool LearningPaused { get; set; }

    [JsonPropertyName("proactive_suggestions_enabled")]
    public bool ProactiveSuggestionsEnabled { get; set; } = true;

    [JsonPropertyName("quiet_hours_start")]
    public string QuietHoursStart { get; set; } = "23:00";

    [JsonPropertyName("quiet_hours_end")]
    public string QuietHoursEnd { get; set; } = "07:00";

    [JsonPropertyName("morning_briefing_enabled")]
    public bool MorningBriefingEnabled { get; set; }

    [JsonPropertyName("morning_briefing_time")]
    public string MorningBriefingTime { get; set; } = "08:00";

    [JsonPropertyName("preferred_reminder_channel")]
    public string PreferredReminderChannel { get; set; } = "hud";
}

public sealed class MemoryOverviewResponse
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("memories")]
    public List<MemoryItemDto> Memories { get; set; } = [];

    [JsonPropertyName("reminders")]
    public List<ReminderDto> Reminders { get; set; } = [];

    [JsonPropertyName("settings")]
    public MemorySettingsDto? Settings { get; set; }

    [JsonPropertyName("preferred_name")]
    public string? PreferredName { get; set; }
}

public sealed class WhatsAppLinkDto
{
    [JsonPropertyName("phone_masked")]
    public string PhoneMasked { get; set; } = "";

    [JsonPropertyName("verified")]
    public bool Verified { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "";
}

public sealed class WhatsAppContactDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("display_name")]
    public string DisplayName { get; set; } = "";

    [JsonPropertyName("phone_e164")]
    public string PhoneE164 { get; set; } = "";

    [JsonPropertyName("aliases")]
    public List<string> Aliases { get; set; } = [];

    [JsonPropertyName("trusted")]
    public bool Trusted { get; set; } = true;

    [JsonPropertyName("notify_inbound")]
    public bool NotifyInbound { get; set; } = true;

    [JsonPropertyName("priority")]
    public bool Priority { get; set; }
}

public sealed class ReleasePlatformInfo
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("version")]
    public string? Version { get; set; }

    [JsonPropertyName("filename")]
    public string? Filename { get; set; }

    [JsonPropertyName("url")]
    public string? Url { get; set; }

    [JsonPropertyName("size_bytes")]
    public long? SizeBytes { get; set; }

    [JsonPropertyName("size_human")]
    public string? SizeHuman { get; set; }

    [JsonPropertyName("sha256")]
    public string? Sha256 { get; set; }

    [JsonPropertyName("release_date")]
    public string? ReleaseDate { get; set; }

    [JsonPropertyName("requirements")]
    public string? Requirements { get; set; }

    [JsonPropertyName("notes")]
    public string? Notes { get; set; }
}

public sealed class ReleaseManifest
{
    [JsonPropertyName("updated_at")]
    public string UpdatedAt { get; set; } = "";

    [JsonPropertyName("platforms")]
    public Dictionary<string, ReleasePlatformInfo> Platforms { get; set; } = [];
}

public sealed class NotificationBannerItem
{
    public string Id { get; init; } = Guid.NewGuid().ToString("N");
    public string Title { get; init; } = "";
    public string Body { get; init; } = "";
    public DateTimeOffset Timestamp { get; init; } = DateTimeOffset.Now;
    public bool IsUnread { get; set; } = true;
}
