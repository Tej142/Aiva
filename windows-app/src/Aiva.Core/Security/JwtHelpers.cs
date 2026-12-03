using System.Text;
using System.Text.Json;

namespace Aiva.Core.Security;

public static class JwtHelpers
{
    /// <summary>Decode unverified JWT payload expiration without throwing on malformed tokens.</summary>
    public static bool IsTokenExpiringSoon(string? jwt, TimeSpan leeway)
    {
        if (string.IsNullOrWhiteSpace(jwt)) return true;
        var parts = jwt.Split('.');
        if (parts.Length < 2) return true;

        try
        {
            var payloadB64 = parts[1].Replace('-', '+').Replace('_', '/');
            switch (payloadB64.Length % 4)
            {
                case 2: payloadB64 += "=="; break;
                case 3: payloadB64 += "="; break;
            }
            var json = Encoding.UTF8.GetString(Convert.FromBase64String(payloadB64));
            using var doc = JsonDocument.Parse(json);
            if (!doc.RootElement.TryGetProperty("exp", out var expProp)) return false;

            long expSeconds = expProp.GetInt64();
            var expUtc = DateTimeOffset.FromUnixTimeSeconds(expSeconds);
            return expUtc <= DateTimeOffset.UtcNow.Add(leeway);
        }
        catch
        {
            return true;
        }
    }
}
