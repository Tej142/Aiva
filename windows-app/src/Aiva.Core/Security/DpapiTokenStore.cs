using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Aiva.Core.Security;

public sealed class AuthSecretsSnapshot
{
    public string AccessToken { get; set; } = "";
    public string RefreshToken { get; set; } = "";
    public string DeviceToken { get; set; } = "";
}

public interface ISecureTokenStore
{
    AuthSecretsSnapshot Load();
    void Save(AuthSecretsSnapshot secrets);
    void Clear();
}

/// <summary>
/// Persists user access, refresh, and device tokens encrypted at rest via Windows DPAPI
/// (<see cref="DataProtectionScope.CurrentUser"/>). Never stores plaintext tokens on disk.
/// </summary>
public sealed class DpapiTokenStore : ISecureTokenStore
{
    private static readonly byte[] Entropy = "AIVA.Native.Desktop.TokenStore.v1"u8.ToArray();
    private readonly string _filePath;
    private readonly object _gate = new();

    public DpapiTokenStore(string? directoryPath = null)
    {
        var dir = directoryPath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aiva");
        Directory.CreateDirectory(dir);
        _filePath = Path.Combine(dir, "tokens.dpapi");
    }

    public AuthSecretsSnapshot Load()
    {
        lock (_gate)
        {
            if (!File.Exists(_filePath))
            {
                return new AuthSecretsSnapshot();
            }

            try
            {
                var protectedBytes = File.ReadAllBytes(_filePath);
                if (protectedBytes.Length == 0)
                {
                    return new AuthSecretsSnapshot();
                }

                var plainBytes = ProtectedData.Unprotect(protectedBytes, Entropy, DataProtectionScope.CurrentUser);
                var json = Encoding.UTF8.GetString(plainBytes);
                return JsonSerializer.Deserialize<AuthSecretsSnapshot>(json) ?? new AuthSecretsSnapshot();
            }
            catch
            {
                return new AuthSecretsSnapshot();
            }
        }
    }

    public void Save(AuthSecretsSnapshot secrets)
    {
        ArgumentNullException.ThrowIfNull(secrets);
        lock (_gate)
        {
            var dir = Path.GetDirectoryName(_filePath);
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }

            var json = JsonSerializer.Serialize(secrets);
            var plainBytes = Encoding.UTF8.GetBytes(json);
            var protectedBytes = ProtectedData.Protect(plainBytes, Entropy, DataProtectionScope.CurrentUser);

            var tmp = _filePath + ".tmp";
            File.WriteAllBytes(tmp, protectedBytes);
            File.Move(tmp, _filePath, overwrite: true);
        }
    }

    public void Clear()
    {
        lock (_gate)
        {
            if (File.Exists(_filePath))
            {
                File.Delete(_filePath);
            }
        }
    }
}
