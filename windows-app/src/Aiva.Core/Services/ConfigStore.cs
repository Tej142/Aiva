using System.Text.Json;
using System.Text.Json.Serialization;
using Aiva.Core.Models;

namespace Aiva.Core.Services;

public interface IConfigStore
{
    AppConfig Load();
    void Save(AppConfig config);
}

/// <summary>Atomic persistence for non-secret desktop configuration in LocalApplicationData.</summary>
public sealed class ConfigStore : IConfigStore
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        Converters = { new JsonStringEnumConverter() }
    };

    private readonly string _filePath;
    private readonly bool _allowLocalHttp;
    private readonly object _gate = new();

    public ConfigStore(string? directoryPath = null, bool allowLocalHttp = true)
    {
        _allowLocalHttp = allowLocalHttp;
        var dir = directoryPath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aiva");
        Directory.CreateDirectory(dir);
        _filePath = Path.Combine(dir, "config.json");
    }

    public AppConfig Load()
    {
        lock (_gate)
        {
            if (!File.Exists(_filePath))
            {
                return new AppConfig();
            }

            try
            {
                var json = File.ReadAllText(_filePath);
                var cfg = JsonSerializer.Deserialize<AppConfig>(json, JsonOptions) ?? new AppConfig();
                cfg.ServerUrl = AppConfig.NormalizeServerUrl(cfg.ServerUrl, _allowLocalHttp);
                return cfg;
            }
            catch
            {
                return new AppConfig();
            }
        }
    }

    public void Save(AppConfig config)
    {
        ArgumentNullException.ThrowIfNull(config);
        config.ServerUrl = AppConfig.NormalizeServerUrl(config.ServerUrl, _allowLocalHttp);

        lock (_gate)
        {
            var dir = Path.GetDirectoryName(_filePath);
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }

            var json = JsonSerializer.Serialize(config, JsonOptions);
            var tmp = _filePath + ".tmp";
            File.WriteAllText(tmp, json);
            File.Move(tmp, _filePath, overwrite: true);
        }
    }
}
