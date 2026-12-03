using System.Collections.Concurrent;
using NAudio.Wave;

namespace Aiva.Core.Services;

/// <summary>
/// Captures 16 kHz mono PCM WAV microphone audio with real-time 7-band spectrum levels
/// and optional silence VAD, plus sequential MP3 playback for Edge TTS audio chunks.
/// </summary>
public sealed class VoiceAudioService : IDisposable
{
    private readonly object _recLock = new();
    private WaveInEvent? _waveIn;
    private MemoryStream? _wavBuffer;
    private WaveFileWriter? _wavWriter;
    private DateTimeOffset _recordingStarted;
    private DateTimeOffset _lastVoiceActive;
    private bool _hasDetectedSpeech;
    private bool _isRecording;

    private readonly ConcurrentQueue<byte[]> _ttsQueue = new();
    private CancellationTokenSource? _ttsCts;
    private Task? _ttsWorker;
    private WaveOutEvent? _activeWaveOut;

    public bool IsRecording => _isRecording;

    public event EventHandler<double[]>? FrequencyBandsUpdated;
    public event EventHandler? AutoSilenceTriggered;
    public event EventHandler<bool>? SpeakingStateChanged;

    public void StartRecording()
    {
        lock (_recLock)
        {
            if (_isRecording) return;
            StopSpeaking();

            _wavBuffer = new MemoryStream();
            var fmt = new WaveFormat(16000, 16, 1);
            _wavWriter = new WaveFileWriter(_wavBuffer, fmt);
            _recordingStarted = DateTimeOffset.UtcNow;
            _lastVoiceActive = _recordingStarted;
            _hasDetectedSpeech = false;

            _waveIn = new WaveInEvent
            {
                WaveFormat = fmt,
                BufferMilliseconds = 60
            };
            _waveIn.DataAvailable += OnAudioDataAvailable;
            _waveIn.StartRecording();
            _isRecording = true;
        }
    }

    public byte[] StopRecording()
    {
        lock (_recLock)
        {
            if (!_isRecording) return [];
            _isRecording = false;
            try
            {
                _waveIn?.StopRecording();
            }
            catch { }
            finally
            {
                if (_waveIn != null)
                {
                    _waveIn.DataAvailable -= OnAudioDataAvailable;
                    _waveIn.Dispose();
                    _waveIn = null;
                }
            }

            try
            {
                _wavWriter?.Flush();
                _wavWriter?.Dispose();
                _wavWriter = null;
                return _wavBuffer?.ToArray() ?? [];
            }
            finally
            {
                _wavBuffer?.Dispose();
                _wavBuffer = null;
            }
        }
    }

    public void EnqueueMp3Base64(string? base64Mp3)
    {
        if (string.IsNullOrWhiteSpace(base64Mp3)) return;
        byte[] bytes;
        try { bytes = Convert.FromBase64String(base64Mp3); }
        catch { return; }

        _ttsQueue.Enqueue(bytes);
        EnsureTtsWorkerRunning();
    }

    public void StopSpeaking()
    {
        while (_ttsQueue.TryDequeue(out _)) { }
        try { _ttsCts?.Cancel(); } catch { }
        try { _activeWaveOut?.Stop(); } catch { }
        SpeakingStateChanged?.Invoke(this, false);
    }

    private void EnsureTtsWorkerRunning()
    {
        if (_ttsWorker != null && !_ttsWorker.IsCompleted) return;
        _ttsCts = new CancellationTokenSource();
        var ct = _ttsCts.Token;
        _ttsWorker = Task.Run(() => PlayQueueLoopAsync(ct), ct);
    }

    private async Task PlayQueueLoopAsync(CancellationToken ct)
    {
        bool announced = false;
        while (!ct.IsCancellationRequested && _ttsQueue.TryDequeue(out var mp3Bytes))
        {
            if (!announced)
            {
                announced = true;
                SpeakingStateChanged?.Invoke(this, true);
            }

            try
            {
                using var ms = new MemoryStream(mp3Bytes);
                using var reader = new StreamMediaFoundationReader(ms);
                using var waveOut = new WaveOutEvent();
                _activeWaveOut = waveOut;
                var done = new TaskCompletionSource();
                waveOut.PlaybackStopped += (_, _) => done.TrySetResult();
                waveOut.Init(reader);
                waveOut.Play();

                using (ct.Register(() => { try { waveOut.Stop(); } catch { } done.TrySetResult(); }))
                {
                    await done.Task;
                }
            }
            catch
            {
                // Skip malformed audio chunk cleanly
            }
            finally
            {
                _activeWaveOut = null;
            }
        }
        if (announced)
        {
            SpeakingStateChanged?.Invoke(this, false);
        }
    }

    private void OnAudioDataAvailable(object? sender, WaveInEventArgs e)
    {
        lock (_recLock)
        {
            if (!_isRecording || _wavWriter == null) return;
            _wavWriter.Write(e.Buffer, 0, e.BytesRecorded);
        }

        // Compute 7 frequency-style energy bars across sub-windows for crisp live listening feedback
        int sampleCount = e.BytesRecorded / 2;
        if (sampleCount == 0) return;

        var bands = new double[7];
        int chunkSize = Math.Max(1, sampleCount / 7);
        double totalSumSq = 0;

        for (int b = 0; b < 7; b++)
        {
            int start = b * chunkSize;
            int end = Math.Min(sampleCount, start + chunkSize);
            double sumSq = 0;
            int count = 0;
            for (int i = start; i < end; i++)
            {
                short sample = BitConverter.ToInt16(e.Buffer, i * 2);
                double norm = sample / 32768.0;
                sumSq += norm * norm;
                count++;
            }
            double rms = count > 0 ? Math.Sqrt(sumSq / count) : 0;
            totalSumSq += sumSq;
            bands[b] = Math.Clamp(rms * 5.2, 0.08, 1.0);
        }

        FrequencyBandsUpdated?.Invoke(this, bands);

        double overallRms = Math.Sqrt(totalSumSq / sampleCount);
        var now = DateTimeOffset.UtcNow;
        if (overallRms > 0.022)
        {
            _hasDetectedSpeech = true;
            _lastVoiceActive = now;
        }
        else if (_hasDetectedSpeech &&
                 (now - _recordingStarted).TotalSeconds > 1.2 &&
                 (now - _lastVoiceActive).TotalSeconds > 1.7)
        {
            AutoSilenceTriggered?.Invoke(this, EventArgs.Empty);
        }
    }

    public void Dispose()
    {
        StopRecording();
        StopSpeaking();
        _ttsCts?.Dispose();
    }
}
