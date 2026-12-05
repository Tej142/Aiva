using System.Net;
using Aiva.Core.Models;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class DiscoveryProtocolTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_disc_client_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Fact]
    public async Task DiscoveryApiClient_RoundTripsStatusToggleItemsTopicsAndRuns()
    {
        var handler = new StubHttpHandler(req =>
        {
            var path = req.RequestUri!.AbsolutePath;
            var query = req.RequestUri.Query;

            if (path == "/discovery/status" && req.Method == HttpMethod.Get)
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    enabled = true,
                    items_saved_today = 3,
                    active_topics_count = 5,
                    worker_running = false,
                    circuit_open = false,
                    quotas = new
                    {
                        searches_used = 4,
                        searches_limit = 100,
                        pages_used = 9,
                        pages_limit = 200,
                        llm_calls_used = 6,
                        llm_calls_limit = 150,
                        storage_mb = 0.25,
                        storage_limit_mb = 100
                    },
                    counts = new { pending = 2, approved = 7, rejected = 1, expired = 0, archived = 0 },
                    last_run = new
                    {
                        id = "drun_1",
                        started_at = 1796390000.0,
                        ended_at = 1796390010.0,
                        searches = 2,
                        pages = 3,
                        llm_calls = 2,
                        items_saved = 1,
                        status = "completed",
                        error = ""
                    }
                }));
            }

            if (path == "/discovery/toggle" && req.Method == HttpMethod.Post)
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    enabled = false,
                    quotas = new { searches_used = 4, searches_limit = 100, pages_used = 9, pages_limit = 200, llm_calls_used = 6, llm_calls_limit = 150, storage_mb = 0.25, storage_limit_mb = 100 },
                    counts = new { pending = 2, approved = 7 }
                }));
            }

            if (path == "/discovery/items" && req.Method == HttpMethod.Get)
            {
                var status = query.Contains("approved") ? "approved" : "pending";
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    items = new[]
                    {
                        new
                        {
                            id = "kno_1",
                            kind = "response_guideline",
                            title = "Concise voice replies",
                            summary = "Keep replies crisp.",
                            rule = "Use one sentence for voice confirmations.",
                            source_url = "https://example.org/ux",
                            source_domain = "example.org",
                            confidence = 0.9,
                            status,
                            pinned = status == "approved",
                            use_count = 2
                        }
                    }
                }));
            }

            if (path == "/discovery/items/kno_1" && req.Method == HttpMethod.Patch)
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    item = new
                    {
                        id = "kno_1",
                        kind = "response_guideline",
                        title = "Concise voice replies",
                        summary = "Keep replies crisp.",
                        rule = "Use one sentence for voice confirmations.",
                        source_url = "https://example.org/ux",
                        source_domain = "example.org",
                        confidence = 0.9,
                        status = "approved",
                        pinned = true,
                        use_count = 2
                    }
                }));
            }

            if (path == "/discovery/topics" && req.Method == HttpMethod.Post)
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.Created, new
                {
                    status = "success",
                    topic = new { id = "dtop_1", topic = "WinUI accessibility", origin = "user", priority = 60, status = "active" }
                }));
            }

            if (path == "/discovery/runs" && req.Method == HttpMethod.Get)
            {
                return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new
                {
                    status = "success",
                    runs = new[]
                    {
                        new { id = "drun_1", started_at = 1796390000.0, searches = 2, pages = 3, llm_calls = 2, items_saved = 1, status = "completed", error = "" }
                    }
                }));
            }

            return Task.FromResult(StubHttpHandler.Json(HttpStatusCode.OK, new { status = "success" }));
        });

        var tokStore = new DpapiTokenStore(_tempDir);
        tokStore.Save(new AuthSecretsSnapshot { AccessToken = "test.jwt.tok", RefreshToken = "ref" });
        var api = new AivaApiClient(new HttpClient(handler), new ConfigStore(_tempDir), tokStore);

        var st = await api.GetDiscoveryStatusAsync();
        Assert.True(st.Ok);
        Assert.True(st.Data!.Enabled);
        Assert.Equal(3, st.Data.ItemsSavedToday);
        Assert.Equal(100, st.Data.Quotas.SearchesLimit);
        Assert.Equal(2, st.Data.Counts.Pending);

        var tg = await api.ToggleDiscoveryAsync(false);
        Assert.True(tg.Ok);
        Assert.False(tg.Data!.Enabled);

        var items = await api.GetDiscoveryItemsAsync(status: "pending");
        Assert.True(items.Ok);
        Assert.Single(items.Data!);
        Assert.Equal("https://example.org/ux", items.Data![0].SourceUrl);

        var pat = await api.PatchDiscoveryItemAsync("kno_1", action: "approve", pinned: true);
        Assert.True(pat.Ok);
        Assert.Equal("approved", pat.Data!.Status);
        Assert.True(pat.Data.Pinned);

        var addTop = await api.AddDiscoveryTopicAsync("WinUI accessibility");
        Assert.True(addTop.Ok);
        Assert.Equal("dtop_1", addTop.Data!.Id);

        var runs = await api.GetDiscoveryRunsAsync();
        Assert.True(runs.Ok);
        Assert.Single(runs.Data!);
    }
}
