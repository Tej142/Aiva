namespace Aiva.Core.Services;

public sealed record MonitorBounds(
    int Index,
    string DeviceName,
    bool IsPrimary,
    int Left,
    int Top,
    int Width,
    int Height,
    uint DpiX,
    uint DpiY)
{
    public double Scale => Math.Round(DpiX / 96.0, 2);
}

public readonly record struct ScreenPoint(int X, int Y);

/// <summary>
/// Pure geometry, DPI coordinate mapping, resizing, and blank/DRM frame detection helpers.
/// </summary>
public static class ScreenMath
{
    public static (int Width, int Height) ComputeScaledSize(int width, int height, int maxWidth = 1920)
    {
        if (width <= 0 || height <= 0) return (0, 0);
        if (width <= maxWidth) return (width, height);
        double ratio = (double)maxWidth / width;
        int scaledH = Math.Max(1, (int)Math.Round(height * ratio));
        return (maxWidth, scaledH);
    }

    public static MonitorBounds ComputeVirtualScreenBounds(IReadOnlyList<MonitorBounds> monitors)
    {
        if (monitors == null || monitors.Count == 0)
        {
            return new MonitorBounds(0, "VIRTUAL", true, 0, 0, 0, 0, 96, 96);
        }
        int minX = monitors.Min(m => m.Left);
        int minY = monitors.Min(m => m.Top);
        int maxX = monitors.Max(m => m.Left + m.Width);
        int maxY = monitors.Max(m => m.Top + m.Height);
        return new MonitorBounds(0, "ALL_MONITORS", true, minX, minY, maxX - minX, maxY - minY, 96, 96);
    }

    /// <summary>
    /// Map normalized [0..1] coordinates within a monitor into absolute physical virtual-desktop coordinates.
    /// </summary>
    public static ScreenPoint MapNormalizedToPhysicalPoint(double normX, double normY, MonitorBounds monitor)
    {
        var cx = Math.Clamp(normX, 0.0, 1.0);
        var cy = Math.Clamp(normY, 0.0, 1.0);
        int px = monitor.Left + (int)Math.Round(cx * Math.Max(0, monitor.Width - 1));
        int py = monitor.Top + (int)Math.Round(cy * Math.Max(0, monitor.Height - 1));
        return new ScreenPoint(px, py);
    }

    /// <summary>
    /// Map logical DIP coordinates (at 96 DPI) relative to a Per-Monitor V2 monitor into physical pixels.
    /// </summary>
    public static ScreenPoint MapDipToPhysicalPoint(double dipX, double dipY, MonitorBounds monitor)
    {
        double scaleX = monitor.DpiX / 96.0;
        double scaleY = monitor.DpiY / 96.0;
        int px = monitor.Left + (int)Math.Round(dipX * scaleX);
        int py = monitor.Top + (int)Math.Round(dipY * scaleY);
        int maxX = monitor.Left + Math.Max(0, monitor.Width - 1);
        int maxY = monitor.Top + Math.Max(0, monitor.Height - 1);
        return new ScreenPoint(Math.Clamp(px, monitor.Left, maxX), Math.Clamp(py, monitor.Top, maxY));
    }

    /// <summary>
    /// Map absolute physical pixels to normalized 0..65535 SendInput MOUSEEVENTF_ABSOLUTE virtual-screen coordinates.
    /// </summary>
    public static (int AbsX, int AbsY) MapPhysicalToSendInputAbsolute(int physicalX, int physicalY, MonitorBounds virtualBounds)
    {
        if (virtualBounds.Width <= 1 || virtualBounds.Height <= 1) return (0, 0);
        double normX = (double)(physicalX - virtualBounds.Left) / (virtualBounds.Width - 1);
        double normY = (double)(physicalY - virtualBounds.Top) / (virtualBounds.Height - 1);
        int ax = Math.Clamp((int)Math.Round(normX * 65535.0), 0, 65535);
        int ay = Math.Clamp((int)Math.Round(normY * 65535.0), 0, 65535);
        return (ax, ay);
    }

    /// <summary>
    /// Sample a BGRA buffer to detect blank, all-black, or near-uniform DRM/protected captures.
    /// </summary>
    public static bool DetectBlankOrUniformBgra(byte[] bgra, int width, int height, out string reason)
    {
        reason = "";
        if (bgra == null || width <= 0 || height <= 0 || bgra.Length < width * height * 4)
        {
            reason = "Invalid or empty pixel buffer.";
            return true;
        }

        const int grid = 32;
        int stepX = Math.Max(1, width / grid);
        int stepY = Math.Max(1, height / grid);

        var luminances = new List<double>(grid * grid);
        var uniqueColors = new HashSet<int>();
        double sum = 0;

        for (int y = 0; y < height; y += stepY)
        {
            int rowOffset = y * width * 4;
            for (int x = 0; x < width; x += stepX)
            {
                int idx = rowOffset + (x * 4);
                byte b = bgra[idx];
                byte g = bgra[idx + 1];
                byte r = bgra[idx + 2];
                double lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
                luminances.Add(lum);
                sum += lum;
                // Quantize slightly so sub-pixel dithering doesn't hide solid screens
                int q = ((r >> 3) << 10) | ((g >> 3) << 5) | (b >> 3);
                uniqueColors.Add(q);
            }
        }

        if (luminances.Count == 0)
        {
            reason = "No pixels sampled.";
            return true;
        }

        double mean = sum / luminances.Count;
        double varSum = 0;
        foreach (var l in luminances)
        {
            var d = l - mean;
            varSum += d * d;
        }
        double stdDev = Math.Sqrt(varSum / luminances.Count);

        if (stdDev < 1.5 || uniqueColors.Count <= 2)
        {
            reason = mean < 8.0
                ? "Captured screen is solid black (possible DRM/protected content, locked session, or display off)."
                : "Captured screen appears blank or near-uniform (possible protected window or empty desktop).";
            return true;
        }
        return false;
    }
}
