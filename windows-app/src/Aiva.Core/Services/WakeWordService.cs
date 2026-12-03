using System.Diagnostics;
using System.Text;

namespace Aiva.Core.Services;

/// <summary>
/// Optional background wake-word detector using Windows in-box SAPI recognizer,
/// matching the Electron wake-word engine's phrases and 1.5s debounce.
/// </summary>
public sealed class WakeWordService : IDisposable
{
    private const string PsWakeScript = """
        Add-Type -AssemblyName System.Speech
        try {
            $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
            $choices = New-Object System.Speech.Recognition.Choices
            $choices.Add(@('Hey AIVA', 'AIVA', 'Hi AIVA', 'Ok AIVA', 'Hey Jarvis', 'Jarvis'))
            $gb = New-Object System.Speech.Recognition.GrammarBuilder
            $gb.Append($choices)
            $grammar = New-Object System.Speech.Recognition.Grammar($gb)
            $rec.LoadGrammar($grammar)
            $rec.SetInputToDefaultAudioDevice()
            $rec.add_SpeechRecognized({
                param($s, $e)
                if ($e.Result.Confidence -ge 0.25) {
                    [Console]::Out.WriteLine("WAKE_DETECTED|" + $e.Result.Text + "|" + $e.Result.Confidence)
                    [Console]::Out.Flush()
                }
            })
            $rec.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
            [Console]::Out.WriteLine("WAKE_LISTENER_ACTIVE")
            [Console]::Out.Flush()
            while ($true) { Start-Sleep -Seconds 2 }
        } catch {
            [Console]::Out.WriteLine("WAKE_ERROR|" + $_.Exception.Message)
            [Console]::Out.Flush()
        }
        """;

    private Process? _proc;
    private bool _stopping;
    private DateTimeOffset _lastTrigger = DateTimeOffset.MinValue;

    public bool IsRunning => _proc != null && !_proc.HasExited;
    public event EventHandler<string>? WakeWordDetected;

    public void Start()
    {
        if (IsRunning) return;
        _stopping = false;

        var encoded = Convert.ToBase64String(Encoding.Unicode.GetBytes(PsWakeScript));
        var psi = new ProcessStartInfo
        {
            FileName = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), @"WindowsPowerShell\v1.0\powershell.exe"),
            Arguments = $"-NoProfile -NonInteractive -EncodedCommand {encoded}",
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true
        };

        try
        {
            _proc = Process.Start(psi);
            if (_proc == null) return;
            _proc.EnableRaisingEvents = true;
            _proc.OutputDataReceived += (_, e) =>
            {
                if (string.IsNullOrWhiteSpace(e.Data)) return;
                if (e.Data.StartsWith("WAKE_DETECTED|", StringComparison.Ordinal))
                {
                    var parts = e.Data.Split('|');
                    var now = DateTimeOffset.UtcNow;
                    if ((now - _lastTrigger).TotalMilliseconds > 1500)
                    {
                        _lastTrigger = now;
                        WakeWordDetected?.Invoke(this, parts.Length > 1 ? parts[1] : "Hey AIVA");
                    }
                }
            };
            _proc.Exited += (_, _) =>
            {
                if (!_stopping)
                {
                    _ = Task.Run(async () =>
                    {
                        await Task.Delay(3000);
                        if (!_stopping) Start();
                    });
                }
            };
            _proc.BeginOutputReadLine();
        }
        catch
        {
            // Ignore when audio device unavailable
        }
    }

    public void Stop()
    {
        _stopping = true;
        try
        {
            if (_proc != null && !_proc.HasExited) _proc.Kill(entireProcessTree: true);
        }
        catch { }
        finally
        {
            _proc?.Dispose();
            _proc = null;
        }
    }

    public void Dispose() => Stop();
}
