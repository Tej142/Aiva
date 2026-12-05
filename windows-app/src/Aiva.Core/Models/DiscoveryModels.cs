using System.Text.Json.Serialization;

namespace Aiva.Core.Models;

public sealed class DiscoveryRunDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("user_id")]
    public string UserId { get; set; } = "";

    [JsonPropertyName("started_at")]
    public double StartedAt { get; set; }

    [JsonPropertyName("ended_at")]
    public double? EndedAt { get; set; }

    [JsonPropertyName("searches")]
    public int Searches { get; set; }

    [JsonPropertyName("pages")]
    public int Pages { get; set; }

    [JsonPropertyName("llm_calls")]
    public int LlmCalls { get; set; }

    [JsonPropertyName("items_saved")]
    public int ItemsSaved { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("error")]
    public string Error { get; set; } = "";
}

public sealed class DiscoveryQuotasDto
{
    [JsonPropertyName("searches_used")]
    public int SearchesUsed { get; set; }

    [JsonPropertyName("searches_limit")]
    public int SearchesLimit { get; set; } = 100;

    [JsonPropertyName("pages_used")]
    public int PagesUsed { get; set; }

    [JsonPropertyName("pages_limit")]
    public int PagesLimit { get; set; } = 200;

    [JsonPropertyName("llm_calls_used")]
    public int LlmCallsUsed { get; set; }

    [JsonPropertyName("llm_calls_limit")]
    public int LlmCallsLimit { get; set; } = 150;

    [JsonPropertyName("items_saved_today")]
    public int ItemsSavedToday { get; set; }

    [JsonPropertyName("storage_bytes")]
    public long StorageBytes { get; set; }

    [JsonPropertyName("storage_mb")]
    public double StorageMb { get; set; }

    [JsonPropertyName("storage_limit_mb")]
    public int StorageLimitMb { get; set; } = 100;

    [JsonPropertyName("storage_limit_bytes")]
    public long StorageLimitBytes { get; set; }

    [JsonPropertyName("budget_exhausted")]
    public bool BudgetExhausted { get; set; }
}

public sealed class DiscoveryCountsDto
{
    [JsonPropertyName("pending")]
    public int Pending { get; set; }

    [JsonPropertyName("approved")]
    public int Approved { get; set; }

    [JsonPropertyName("rejected")]
    public int Rejected { get; set; }

    [JsonPropertyName("expired")]
    public int Expired { get; set; }

    [JsonPropertyName("archived")]
    public int Archived { get; set; }
}

public sealed class DiscoveryStatusDto
{
    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("enabled")]
    public bool Enabled { get; set; }

    [JsonPropertyName("updated_at")]
    public double UpdatedAt { get; set; }

    [JsonPropertyName("items_saved_today")]
    public int ItemsSavedToday { get; set; }

    [JsonPropertyName("active_topics_count")]
    public int ActiveTopicsCount { get; set; }

    [JsonPropertyName("worker_running")]
    public bool WorkerRunning { get; set; }

    [JsonPropertyName("circuit_open")]
    public bool CircuitOpen { get; set; }

    [JsonPropertyName("circuit_open_until")]
    public double? CircuitOpenUntil { get; set; }

    [JsonPropertyName("consecutive_failures")]
    public int ConsecutiveFailures { get; set; }

    [JsonPropertyName("is_idle")]
    public bool IsIdle { get; set; }

    [JsonPropertyName("last_run")]
    public DiscoveryRunDto? LastRun { get; set; }

    [JsonPropertyName("quotas")]
    public DiscoveryQuotasDto Quotas { get; set; } = new();

    [JsonPropertyName("counts")]
    public DiscoveryCountsDto Counts { get; set; } = new();
}

public sealed class DiscoveryItemDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("user_id")]
    public string UserId { get; set; } = "";

    [JsonPropertyName("scope")]
    public string Scope { get; set; } = "user";

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = "how_to";

    [JsonPropertyName("title")]
    public string Title { get; set; } = "";

    [JsonPropertyName("summary")]
    public string Summary { get; set; } = "";

    [JsonPropertyName("rule")]
    public string Rule { get; set; } = "";

    [JsonPropertyName("source_url")]
    public string SourceUrl { get; set; } = "";

    [JsonPropertyName("source_domain")]
    public string SourceDomain { get; set; } = "";

    [JsonPropertyName("confidence")]
    public double Confidence { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "pending";

    [JsonPropertyName("content_hash")]
    public string ContentHash { get; set; } = "";

    [JsonPropertyName("pinned")]
    public bool Pinned { get; set; }

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }

    [JsonPropertyName("expires_at")]
    public double? ExpiresAt { get; set; }

    [JsonPropertyName("last_used_at")]
    public double? LastUsedAt { get; set; }

    [JsonPropertyName("use_count")]
    public int UseCount { get; set; }
}

public sealed class DiscoveryTopicDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = "";

    [JsonPropertyName("user_id")]
    public string UserId { get; set; } = "";

    [JsonPropertyName("topic")]
    public string Topic { get; set; } = "";

    [JsonPropertyName("origin")]
    public string Origin { get; set; } = "user";

    [JsonPropertyName("priority")]
    public int Priority { get; set; } = 60;

    [JsonPropertyName("last_run_at")]
    public double? LastRunAt { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "active";

    [JsonPropertyName("created_at")]
    public double CreatedAt { get; set; }
}
