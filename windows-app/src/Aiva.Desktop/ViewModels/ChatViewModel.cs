using System.Collections.ObjectModel;
using Aiva.Core.Models;
using Aiva.Core.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace Aiva.Desktop.ViewModels;

public sealed partial class ChatBubbleItem : ObservableObject
{
    public bool IsUser { get; init; }

    [ObservableProperty]
    private string _text = "";

    [ObservableProperty]
    private string _metaLine = "";

    public List<ChatSourceDto> Sources { get; set; } = [];
    public List<string> Tools { get; set; } = [];
}

public sealed partial class ChatViewModel : ObservableObject
{
    private readonly IAivaApiClient _api;
    private readonly VoiceAudioService _audio;
    private CancellationTokenSource? _streamCts;
    private readonly Action<Action> _dispatchToUi;

    [ObservableProperty]
    private string _inputText = "";

    [ObservableProperty]
    private bool _isStreaming;

    [ObservableProperty]
    private bool _speakReplies = true;

    [ObservableProperty]
    private VoiceInteractionState _voiceState = VoiceInteractionState.Idle;

    [ObservableProperty]
    private string _statusPillText = "Ready";

    [ObservableProperty]
    private double[] _frequencyLevels = [0.12, 0.16, 0.2, 0.24, 0.2, 0.16, 0.12];

    public ObservableCollection<ChatBubbleItem> Messages { get; } = [];

    public event EventHandler<string>? HistorySummaryUpdated;

    public ChatViewModel(IAivaApiClient api, VoiceAudioService audio, Action<Action>? dispatchToUi = null)
    {
        _api = api;
        _audio = audio;
        _dispatchToUi = dispatchToUi ?? (a => a());

        _audio.FrequencyBandsUpdated += (_, bands) => _dispatchToUi(() => FrequencyLevels = bands);
        _audio.AutoSilenceTriggered += (_, _) => _dispatchToUi(async () => await FinishVoiceRecordingAndSendAsync());
        _audio.SpeakingStateChanged += (_, speaking) => _dispatchToUi(() =>
        {
            if (speaking)
            {
                VoiceState = VoiceInteractionState.Speaking;
                StatusPillText = "Speaking...";
            }
            else if (!IsStreaming && VoiceState == VoiceInteractionState.Speaking)
            {
                VoiceState = VoiceInteractionState.Idle;
                StatusPillText = "Ready";
            }
        });
    }

    public async Task LoadHistoryAsync()
    {
        var res = await _api.GetHistoryAsync();
        if (!res.Ok || res.Data == null) return;

        Messages.Clear();
        foreach (var h in res.Data)
        {
            Messages.Add(new ChatBubbleItem
            {
                IsUser = h.Role.Equals("user", StringComparison.OrdinalIgnoreCase),
                Text = h.Message,
                MetaLine = h.Channel
            });
        }

        if (res.Data.Count > 0)
        {
            var last = res.Data[^1];
            var preview = last.Message.Length > 48 ? last.Message[..48] + "..." : last.Message;
            HistorySummaryUpdated?.Invoke(this, preview);
        }
        else
        {
            HistorySummaryUpdated?.Invoke(this, "No recent conversations");
        }
    }

    [RelayCommand]
    public async Task SendTextAsync(string? overrideText = null)
    {
        var prompt = (overrideText ?? InputText ?? "").Trim();
        if (string.IsNullOrEmpty(prompt) || IsStreaming) return;
        if (overrideText == null) InputText = "";

        _audio.StopSpeaking();
        Messages.Add(new ChatBubbleItem { IsUser = true, Text = prompt, MetaLine = "You" });

        var assistant = new ChatBubbleItem { IsUser = false, Text = "", MetaLine = "Thinking..." };
        Messages.Add(assistant);

        _streamCts?.Cancel();
        _streamCts = new CancellationTokenSource();
        var ct = _streamCts.Token;

        IsStreaming = true;
        VoiceState = VoiceInteractionState.Thinking;
        StatusPillText = "Thinking...";

        var accumulated = new System.Text.StringBuilder();
        try
        {
            await _api.StreamChatAsync(prompt, "default", SpeakReplies, evt =>
            {
                _dispatchToUi(() =>
                {
                    switch (evt.EventType)
                    {
                        case "status":
                            StatusPillText = string.IsNullOrWhiteSpace(evt.StatusText) ? "Thinking..." : evt.StatusText!;
                            assistant.MetaLine = StatusPillText;
                            break;
                        case "tool":
                            if (!string.IsNullOrWhiteSpace(evt.ToolName) && !assistant.Tools.Contains(evt.ToolName))
                            {
                                assistant.Tools.Add(evt.ToolName);
                            }
                            StatusPillText = $"Running {evt.ToolName}...";
                            break;
                        case "delta":
                            accumulated.Append(evt.Delta);
                            assistant.Text = accumulated.ToString();
                            break;
                        case "delta_reset":
                            accumulated.Clear();
                            assistant.Text = "";
                            break;
                        case "audio_chunk":
                            if (SpeakReplies && !string.IsNullOrWhiteSpace(evt.AudioBase64))
                            {
                                _audio.EnqueueMp3Base64(evt.AudioBase64);
                            }
                            break;
                        case "final":
                            if (evt.Final != null)
                            {
                                if (!string.IsNullOrWhiteSpace(evt.Final.Response))
                                {
                                    assistant.Text = evt.Final.Response;
                                }
                                assistant.Sources = evt.Final.Sources ?? [];
                                assistant.Tools = evt.Final.Tools ?? assistant.Tools;
                                assistant.MetaLine = assistant.Tools.Count > 0
                                    ? string.Join(" · ", assistant.Tools)
                                    : $"Tier {evt.Final.Tier}";
                            }
                            var snippet = assistant.Text.Length > 48 ? assistant.Text[..48] + "..." : assistant.Text;
                            HistorySummaryUpdated?.Invoke(this, string.IsNullOrEmpty(snippet) ? "Active chat" : snippet);
                            break;
                        case "error":
                            assistant.Text = string.IsNullOrWhiteSpace(evt.Error) ? "Failed to get response." : evt.Error!;
                            assistant.MetaLine = "Error";
                            break;
                    }
                });
                return Task.CompletedTask;
            }, ct);
        }
        catch (OperationCanceledException)
        {
            assistant.MetaLine = "Stopped";
        }
        finally
        {
            IsStreaming = false;
            if (VoiceState == VoiceInteractionState.Thinking)
            {
                VoiceState = VoiceInteractionState.Idle;
                StatusPillText = "Ready";
            }
        }
    }

    [RelayCommand]
    public async Task ToggleVoiceListeningAsync()
    {
        if (_audio.IsRecording)
        {
            await FinishVoiceRecordingAndSendAsync();
            return;
        }

        _audio.StopSpeaking();
        try
        {
            _audio.StartRecording();
            VoiceState = VoiceInteractionState.Listening;
            StatusPillText = "Listening...";
        }
        catch (Exception ex)
        {
            VoiceState = VoiceInteractionState.Idle;
            StatusPillText = $"Mic unavailable: {ex.Message}";
        }
    }

    public async Task FinishVoiceRecordingAndSendAsync()
    {
        if (!_audio.IsRecording) return;
        var wavBytes = _audio.StopRecording();
        FrequencyLevels = [0.12, 0.16, 0.2, 0.24, 0.2, 0.16, 0.12];

        if (wavBytes.Length < 1200)
        {
            VoiceState = VoiceInteractionState.Idle;
            StatusPillText = "Ready";
            return;
        }

        VoiceState = VoiceInteractionState.Thinking;
        StatusPillText = "Transcribing voice...";
        var tr = await _api.TranscribeAudioAsync(wavBytes, "speech.wav");
        if (!tr.Ok || string.IsNullOrWhiteSpace(tr.Data))
        {
            VoiceState = VoiceInteractionState.Idle;
            StatusPillText = tr.Ok ? "Didn't catch that" : (tr.ErrorMessage ?? "Transcription failed");
            return;
        }

        await SendTextAsync(tr.Data);
    }

    [RelayCommand]
    public void StopActiveOperation()
    {
        _streamCts?.Cancel();
        _audio.StopSpeaking();
        if (_audio.IsRecording) _audio.StopRecording();
        IsStreaming = false;
        VoiceState = VoiceInteractionState.Idle;
        StatusPillText = "Ready";
    }

    [RelayCommand]
    public async Task ClearConversationAsync()
    {
        StopActiveOperation();
        Messages.Clear();
        await _api.ClearHistoryAsync();
        HistorySummaryUpdated?.Invoke(this, "No recent conversations");
    }
}
