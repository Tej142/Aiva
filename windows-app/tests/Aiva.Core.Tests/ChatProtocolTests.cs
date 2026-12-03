using System.Net;
using System.Text;
using Aiva.Core.Security;
using Aiva.Core.Services;
using Xunit;

namespace Aiva.Core.Tests;

public sealed class ChatProtocolTests : IDisposable
{
    private readonly string _tempDir = Path.Combine(Path.GetTempPath(), "aiva_chat_test_" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, recursive: true);
    }

    [Fact]
    public async Task StreamChatAsync_ParsesSseEventsInOrder()
    {
        var ssePayload = string.Join("\n", [
            "event: status",
            "data: {\"status\":\"understanding\"}",
            "",
            "event: tool",
            "data: {\"name\":\"web_research\",\"status\":\"running\"}",
            "",
            "event: delta",
            "data: {\"delta\":\"Hello \"}",
            "",
            "event: delta",
            "data: {\"delta\":\"Charan.\"}",
            "",
            "event: audio_chunk",
            "data: {\"index\":0,\"text\":\"Hello Charan.\",\"audio_base64\":\"AA==\"}",
            "",
            "event: final",
            "data: {\"status\":\"success\",\"query\":\"hi\",\"response\":\"Hello Charan.\",\"tools\":[\"web_research\"]}",
            ""
        ]);

        var handler = new StubHttpHandler(_ => Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent(ssePayload, Encoding.UTF8, "text/event-stream")
        }));

        var cfgStore = new ConfigStore(_tempDir);
        var tokStore = new DpapiTokenStore(_tempDir);
        var api = new AivaApiClient(new HttpClient(handler), cfgStore, tokStore);

        var received = new List<ChatStreamEvent>();
        await api.StreamChatAsync("hi", "default", true, evt =>
        {
            received.Add(evt);
            return Task.CompletedTask;
        });

        Assert.Equal(6, received.Count);
        Assert.Equal("status", received[0].EventType);
        Assert.Equal("understanding", received[0].StatusText);
        Assert.Equal("tool", received[1].EventType);
        Assert.Equal("web_research", received[1].ToolName);
        Assert.Equal("Hello ", received[2].Delta);
        Assert.Equal("Charan.", received[3].Delta);
        Assert.Equal("audio_chunk", received[4].EventType);
        Assert.Equal("AA==", received[4].AudioBase64);
        Assert.Equal("final", received[5].EventType);
        Assert.Equal("Hello Charan.", received[5].Final!.Response);
    }

    [Fact]
    public async Task TranscribeAudioAsync_PostsWavAndParsesText()
    {
        var handler = new StubHttpHandler(_ => Task.FromResult(
            StubHttpHandler.Json(HttpStatusCode.OK, new { status = "success", text = "lock my laptop" })));

        var api = new AivaApiClient(new HttpClient(handler), new ConfigStore(_tempDir), new DpapiTokenStore(_tempDir));
        var res = await api.TranscribeAudioAsync([1, 2, 3, 4], "speech.wav");

        Assert.True(res.Ok);
        Assert.Equal("lock my laptop", res.Data);
    }
}
