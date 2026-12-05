using System.Text.Json;
using Aiva.Core.Models;
using Aiva.Core.Services;
using Microsoft.Playwright;

namespace Aiva.Desktop.Services;

/// <summary>
/// Manages a Playwright browser session pinned strictly to AIVA's dedicated profile directory
/// (%LOCALAPPDATA%\Aiva\browser-profile) with remote debugging enabled.
/// Never reads or modifies the user's default Chrome or Edge profile.
/// </summary>
public sealed class DedicatedBrowserService : IAsyncDisposable
{
    private readonly string _profileDir;
    private readonly SemaphoreSlim _gate = new(1, 1);
    private IPlaywright? _playwright;
    private IBrowserContext? _context;
    private IPage? _page;

    public DedicatedBrowserService(string? profileDir = null)
    {
        _profileDir = profileDir ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aiva",
            "browser-profile");
        Directory.CreateDirectory(_profileDir);
    }

    private async Task<IPage> EnsurePageAsync(CancellationToken ct)
    {
        if (_page != null && !_page.IsClosed)
        {
            return _page;
        }

        _playwright ??= await Playwright.CreateAsync();
        if (_context == null)
        {
            var opts = new BrowserTypeLaunchPersistentContextOptions
            {
                Headless = false,
                Args = ["--remote-debugging-port=9224", "--no-first-run", "--no-default-browser-check"],
                ViewportSize = new ViewportSize { Width = 1280, Height = 800 }
            };

            // Try dedicated Edge/Chrome channel first so users don't need separate Chromium download,
            // then fall back to Playwright's bundled Chromium.
            Exception? lastEx = null;
            foreach (var ch in new[] { "msedge", "chrome", null })
            {
                try
                {
                    opts.Channel = ch;
                    _context = await _playwright.Chromium.LaunchPersistentContextAsync(_profileDir, opts);
                    break;
                }
                catch (Exception ex)
                {
                    lastEx = ex;
                }
            }
            if (_context == null)
            {
                throw new InvalidOperationException($"Failed launching dedicated AIVA Playwright browser: {lastEx?.Message}");
            }
        }

        _page = _context.Pages.FirstOrDefault(p => !p.IsClosed) ?? await _context.NewPageAsync();
        return _page;
    }

    public async Task<CommandExecutionResult> ExecuteAsync(JsonElement p, IAivaApiClient? api, CancellationToken ct)
    {
        var action = (GetStr(p, "action") ?? "navigate").Trim().ToLowerInvariant();
        await _gate.WaitAsync(ct);
        try
        {
            if (action == "close")
            {
                await DisposeAsync();
                return new("success", new() { ["message"] = "Closed dedicated AIVA browser session." });
            }

            var page = await EnsurePageAsync(ct);

            switch (action)
            {
                case "navigate":
                {
                    var url = GetStr(p, "url") ?? "";
                    if (!CommandValidator.TryValidateHttpUrl(url, out var uri) || uri == null)
                    {
                        return new("error", new() { ["message"] = "Valid HTTP/HTTPS URL is required." }, ErrorCode: "INVALID_URL");
                    }
                    await page.GotoAsync(uri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded, Timeout = 20000 });
                    var title = await page.TitleAsync();
                    return new("success", new()
                    {
                        ["url"] = page.Url,
                        ["title"] = title,
                        ["message"] = $"Navigated AIVA browser to '{title}' ({page.Url})."
                    });
                }

                case "click":
                {
                    var selector = GetStr(p, "selector") ?? "";
                    if (string.IsNullOrWhiteSpace(selector))
                        return new("error", new() { ["message"] = "Selector is required for click." });
                    await page.Locator(selector).First.ClickAsync(new LocatorClickOptions { Timeout = 10000 });
                    return new("success", new() { ["url"] = page.Url, ["message"] = $"Clicked '{selector}' in AIVA browser." });
                }

                case "fill":
                {
                    var selector = GetStr(p, "selector") ?? "";
                    var text = GetStr(p, "text") ?? "";
                    if (string.IsNullOrWhiteSpace(selector))
                        return new("error", new() { ["message"] = "Selector is required for fill." });
                    await page.Locator(selector).First.FillAsync(text, new LocatorFillOptions { Timeout = 10000 });
                    return new("success", new() { ["url"] = page.Url, ["message"] = $"Filled '{selector}'." });
                }

                case "extract_text":
                {
                    var selector = GetStr(p, "selector");
                    string text = string.IsNullOrWhiteSpace(selector)
                        ? await page.InnerTextAsync("body")
                        : await page.Locator(selector).First.InnerTextAsync();
                    if (text.Length > 4000) text = text[..4000] + "...";
                    return new("success", new()
                    {
                        ["url"] = page.Url,
                        ["title"] = await page.TitleAsync(),
                        ["text"] = text,
                        ["message"] = $"Extracted {text.Length} chars from {page.Url}."
                    });
                }

                case "screenshot":
                {
                    var bytes = await page.ScreenshotAsync(new PageScreenshotOptions
                    {
                        Type = ScreenshotType.Jpeg,
                        Quality = 82,
                        FullPage = false
                    });
                    if (api != null)
                    {
                        var up = await api.UploadArtifactAsync(bytes, $"browser_{DateTimeOffset.UtcNow:yyyyMMdd_HHmmss}.jpg", "image/jpeg", ct);
                        if (up.Ok && up.Data != null)
                        {
                            return new("success", new()
                            {
                                ["url"] = page.Url,
                                ["message"] = $"Captured AIVA browser screenshot ({page.Url})."
                            }, Artifacts: [up.Data]);
                        }
                    }
                    return new("success", new()
                    {
                        ["url"] = page.Url,
                        ["screenshot_base64"] = Convert.ToBase64String(bytes),
                        ["message"] = $"Captured AIVA browser screenshot ({page.Url})."
                    });
                }

                default:
                    return new("error", new() { ["message"] = $"Unknown browser_task action '{action}'." });
            }
        }
        finally
        {
            _gate.Release();
        }
    }

    private static string? GetStr(JsonElement el, string key) =>
        el.ValueKind == JsonValueKind.Object && el.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;

    public async ValueTask DisposeAsync()
    {
        try { if (_context != null) await _context.CloseAsync(); } catch { }
        _context = null;
        _page = null;
        _playwright?.Dispose();
        _playwright = null;
    }
}
