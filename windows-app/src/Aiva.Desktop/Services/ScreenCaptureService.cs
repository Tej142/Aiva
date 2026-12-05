using System.Runtime.InteropServices;
using Aiva.Core.Services;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;

namespace Aiva.Desktop.Services;

public sealed record ScreenCaptureOutput(
    bool Success,
    byte[]? JpegBytes,
    int Width,
    int Height,
    string MonitorLabel,
    string? Warning = null,
    string? ErrorCode = null);

/// <summary>
/// Captures Windows displays via DXGI Desktop Duplication with Per-Monitor V2 GDI BitBlt fallback,
/// checks for blank/DRM frames, resizes to <=1920px wide, and compresses to JPEG.
/// </summary>
public static class ScreenCaptureService
{
    public static List<MonitorBounds> ListMonitors()
    {
        var list = new List<MonitorBounds>();
        int idx = 0;

        bool Callback(IntPtr hMonitor, IntPtr hdcMonitor, ref RECT lprcMonitor, IntPtr dwData)
        {
            var mi = new MONITORINFOEX { cbSize = Marshal.SizeOf<MONITORINFOEX>() };
            if (GetMonitorInfo(hMonitor, ref mi))
            {
                uint dpiX = 96, dpiY = 96;
                try
                {
                    GetDpiForMonitor(hMonitor, 0 /* MDT_EFFECTIVE_DPI */, out dpiX, out dpiY);
                }
                catch
                {
                    dpiX = 96;
                    dpiY = 96;
                }

                int w = mi.rcMonitor.Right - mi.rcMonitor.Left;
                int h = mi.rcMonitor.Bottom - mi.rcMonitor.Top;
                bool primary = (mi.dwFlags & 1 /* MONITORINFOF_PRIMARY */) != 0;
                list.Add(new MonitorBounds(idx++, mi.szDevice, primary, mi.rcMonitor.Left, mi.rcMonitor.Top, w, h, dpiX, dpiY));
            }
            return true;
        }

        EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, Callback, IntPtr.Zero);
        if (list.Count == 0)
        {
            int w = GetSystemMetrics(0);
            int h = GetSystemMetrics(1);
            if (w > 0 && h > 0)
            {
                list.Add(new MonitorBounds(0, "PRIMARY", true, 0, 0, w, h, 96, 96));
            }
        }
        return list;
    }

    public static async Task<ScreenCaptureOutput> CaptureAsync(string? monitorSelector = "primary")
    {
        var monitors = ListMonitors();
        if (monitors.Count == 0)
        {
            return new(false, null, 0, 0, "none", "No active monitors detected.", "NO_MONITORS");
        }

        var sel = (monitorSelector ?? "primary").Trim().ToLowerInvariant();
        MonitorBounds targetBounds;
        string monitorLabel;
        bool tryDxgi = true;

        if (sel == "all")
        {
            targetBounds = ScreenMath.ComputeVirtualScreenBounds(monitors);
            monitorLabel = $"all ({monitors.Count} monitors)";
            tryDxgi = monitors.Count == 1;
        }
        else if (int.TryParse(sel, out int mIdx) && mIdx >= 0 && mIdx < monitors.Count)
        {
            targetBounds = monitors[mIdx];
            monitorLabel = $"monitor {mIdx} ({targetBounds.DeviceName})";
        }
        else
        {
            targetBounds = monitors.FirstOrDefault(m => m.IsPrimary) ?? monitors[0];
            monitorLabel = $"primary ({targetBounds.DeviceName})";
        }

        if (targetBounds.Width <= 0 || targetBounds.Height <= 0)
        {
            return new(false, null, 0, 0, monitorLabel, "Invalid monitor bounds.", "CAPTURE_FAILED");
        }

        byte[]? bgra = null;
        if (tryDxgi)
        {
            bgra = TryCaptureDxgi(targetBounds);
        }
        bgra ??= CaptureGdiRegion(targetBounds.Left, targetBounds.Top, targetBounds.Width, targetBounds.Height);

        if (bgra == null || bgra.Length == 0)
        {
            return new(false, null, 0, 0, monitorLabel, "Failed to capture desktop pixels.", "CAPTURE_FAILED");
        }

        if (ScreenMath.DetectBlankOrUniformBgra(bgra, targetBounds.Width, targetBounds.Height, out var blankReason))
        {
            return new(false, null, targetBounds.Width, targetBounds.Height, monitorLabel, blankReason, "BLANK_SCREEN");
        }

        var (scaledW, scaledH) = ScreenMath.ComputeScaledSize(targetBounds.Width, targetBounds.Height, maxWidth: 1920);
        var jpegBytes = await EncodeJpegAsync(bgra, targetBounds.Width, targetBounds.Height, scaledW, scaledH, targetBounds.DpiX, targetBounds.DpiY);
        return new(true, jpegBytes, scaledW, scaledH, monitorLabel);
    }

    private static async Task<byte[]> EncodeJpegAsync(
        byte[] bgra,
        int srcW,
        int srcH,
        int dstW,
        int dstH,
        uint dpiX,
        uint dpiY)
    {
        using var ras = new InMemoryRandomAccessStream();
        var props = new BitmapPropertySet
        {
            ["ImageQuality"] = new BitmapTypedValue(0.82f, Windows.Foundation.PropertyType.Single)
        };
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.JpegEncoderId, ras, props);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore, (uint)srcW, (uint)srcH, dpiX, dpiY, bgra);
        if (dstW != srcW || dstH != srcH)
        {
            encoder.BitmapTransform.ScaledWidth = (uint)dstW;
            encoder.BitmapTransform.ScaledHeight = (uint)dstH;
            encoder.BitmapTransform.InterpolationMode = BitmapInterpolationMode.Fant;
        }
        await encoder.FlushAsync();

        var bytes = new byte[ras.Size];
        ras.Seek(0);
        using var reader = new DataReader(ras.GetInputStreamAt(0));
        await reader.LoadAsync((uint)bytes.Length);
        reader.ReadBytes(bytes);
        return bytes;
    }

    private static byte[]? CaptureGdiRegion(int left, int top, int width, int height)
    {
        IntPtr screenDc = GetDC(IntPtr.Zero);
        if (screenDc == IntPtr.Zero) return null;
        IntPtr memDc = CreateCompatibleDC(screenDc);
        IntPtr hBitmap = CreateCompatibleBitmap(screenDc, width, height);
        IntPtr oldBitmap = SelectObject(memDc, hBitmap);
        try
        {
            // SRCCOPY | CAPTUREBLT
            if (!BitBlt(memDc, 0, 0, width, height, screenDc, left, top, 0x00CC0020 | 0x40000000))
            {
                return null;
            }
            var bmi = new BITMAPINFO
            {
                biSize = (uint)Marshal.SizeOf<BITMAPINFO>(),
                biWidth = width,
                biHeight = -height,
                biPlanes = 1,
                biBitCount = 32,
                biCompression = 0
            };
            var bgra = new byte[width * height * 4];
            int scanlines = GetDIBits(memDc, hBitmap, 0, (uint)height, bgra, ref bmi, 0);
            return scanlines > 0 ? bgra : null;
        }
        finally
        {
            SelectObject(memDc, oldBitmap);
            DeleteObject(hBitmap);
            DeleteDC(memDc);
            ReleaseDC(IntPtr.Zero, screenDc);
        }
    }

    /// <summary>
    /// Best-effort DXGI Desktop Duplication capture using D3D11 + IDXGIOutputDuplication COM vtables.
    /// Falls back cleanly to GDI BitBlt when unavailable (RDP, headless, timeout, or UAC desktop).
    /// </summary>
    private static byte[]? TryCaptureDxgi(MonitorBounds monitor)
    {
        IntPtr d3dDevice = IntPtr.Zero;
        IntPtr d3dContext = IntPtr.Zero;
        IntPtr dxgiDevice = IntPtr.Zero;
        IntPtr dxgiAdapter = IntPtr.Zero;
        IntPtr dxgiOutput = IntPtr.Zero;
        IntPtr dxgiOutput1 = IntPtr.Zero;
        IntPtr duplication = IntPtr.Zero;
        IntPtr desktopResource = IntPtr.Zero;
        IntPtr desktopTexture = IntPtr.Zero;
        IntPtr stagingTexture = IntPtr.Zero;

        try
        {
            int hr = D3D11CreateDevice(
                IntPtr.Zero,
                1 /* D3D_DRIVER_TYPE_HARDWARE */,
                IntPtr.Zero,
                0,
                IntPtr.Zero,
                0,
                7 /* D3D11_SDK_VERSION */,
                out d3dDevice,
                out _,
                out d3dContext);
            if (hr < 0 || d3dDevice == IntPtr.Zero || d3dContext == IntPtr.Zero)
                return null;

            Guid iidDxgiDevice = new("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
            if (Marshal.QueryInterface(d3dDevice, ref iidDxgiDevice, out dxgiDevice) < 0)
                return null;

            // IDXGIDevice::GetParent (vtable slot 6) -> IDXGIAdapter
            Guid iidAdapter = new("2411e7e1-12ac-4ccf-bd14-9798e8534dc0");
            var getParent = Marshal.GetDelegateForFunctionPointer<GetParentDelegate>(GetVtblMethod(dxgiDevice, 6));
            if (getParent(dxgiDevice, ref iidAdapter, out dxgiAdapter) < 0 || dxgiAdapter == IntPtr.Zero)
                return null;

            // IDXGIAdapter::EnumOutputs (vtable slot 7)
            var enumOutputs = Marshal.GetDelegateForFunctionPointer<EnumOutputsDelegate>(GetVtblMethod(dxgiAdapter, 7));
            if (enumOutputs(dxgiAdapter, (uint)Math.Max(0, monitor.Index), out dxgiOutput) < 0 || dxgiOutput == IntPtr.Zero)
                return null;

            Guid iidOutput1 = new("00cddea8-939b-4b83-a340-a685226666cc");
            if (Marshal.QueryInterface(dxgiOutput, ref iidOutput1, out dxgiOutput1) < 0 || dxgiOutput1 == IntPtr.Zero)
                return null;

            // IDXGIOutput1::DuplicateOutput (vtable slot 22)
            var dupOutput = Marshal.GetDelegateForFunctionPointer<DuplicateOutputDelegate>(GetVtblMethod(dxgiOutput1, 22));
            if (dupOutput(dxgiOutput1, d3dDevice, out duplication) < 0 || duplication == IntPtr.Zero)
                return null;

            // IDXGIOutputDuplication::AcquireNextFrame (vtable slot 8)
            var acquireNextFrame = Marshal.GetDelegateForFunctionPointer<AcquireNextFrameDelegate>(GetVtblMethod(duplication, 8));
            int acquireHr = acquireNextFrame(duplication, 250, out var frameInfo, out desktopResource);
            if (acquireHr < 0 || desktopResource == IntPtr.Zero)
                return null;

            // If desktop hasn't updated yet, release and retry once to capture a populated frame
            if (frameInfo.LastPresentTime == 0)
            {
                Marshal.Release(desktopResource);
                desktopResource = IntPtr.Zero;
                var releaseFrame0 = Marshal.GetDelegateForFunctionPointer<ReleaseFrameDelegate>(GetVtblMethod(duplication, 14));
                releaseFrame0(duplication);
                acquireHr = acquireNextFrame(duplication, 250, out frameInfo, out desktopResource);
                if (acquireHr < 0 || desktopResource == IntPtr.Zero)
                    return null;
            }

            Guid iidTex2D = new("6f15aaf2-d208-4e89-9ab4-489535d34f9c");
            if (Marshal.QueryInterface(desktopResource, ref iidTex2D, out desktopTexture) < 0 || desktopTexture == IntPtr.Zero)
                return null;

            var getDesc = Marshal.GetDelegateForFunctionPointer<GetTexDescDelegate>(GetVtblMethod(desktopTexture, 10));
            getDesc(desktopTexture, out var desc);

            desc.Usage = 3; // D3D11_USAGE_STAGING
            desc.BindFlags = 0;
            desc.CPUAccessFlags = 0x20000; // D3D11_CPU_ACCESS_READ
            desc.MiscFlags = 0;

            // ID3D11Device::CreateTexture2D (vtable slot 5)
            var createTex = Marshal.GetDelegateForFunctionPointer<CreateTexture2DDelegate>(GetVtblMethod(d3dDevice, 5));
            if (createTex(d3dDevice, ref desc, IntPtr.Zero, out stagingTexture) < 0 || stagingTexture == IntPtr.Zero)
                return null;

            // ID3D11DeviceContext::CopyResource (vtable slot 47)
            var copyResource = Marshal.GetDelegateForFunctionPointer<CopyResourceDelegate>(GetVtblMethod(d3dContext, 47));
            copyResource(d3dContext, stagingTexture, desktopTexture);

            // ID3D11DeviceContext::Map (vtable slot 14)
            var map = Marshal.GetDelegateForFunctionPointer<MapDelegate>(GetVtblMethod(d3dContext, 14));
            if (map(d3dContext, stagingTexture, 0, 1 /* D3D11_MAP_READ */, 0, out var mapped) < 0 || mapped.pData == IntPtr.Zero)
                return null;

            try
            {
                int w = (int)desc.Width;
                int h = (int)desc.Height;
                if (w != monitor.Width || h != monitor.Height)
                    return null;
                var bgra = new byte[w * h * 4];
                int rowBytes = w * 4;
                for (int y = 0; y < h; y++)
                {
                    Marshal.Copy(IntPtr.Add(mapped.pData, y * (int)mapped.RowPitch), bgra, y * rowBytes, rowBytes);
                }
                return bgra;
            }
            finally
            {
                var unmap = Marshal.GetDelegateForFunctionPointer<UnmapDelegate>(GetVtblMethod(d3dContext, 15));
                unmap(d3dContext, stagingTexture, 0);
                var releaseFrame = Marshal.GetDelegateForFunctionPointer<ReleaseFrameDelegate>(GetVtblMethod(duplication, 14));
                releaseFrame(duplication);
            }
        }
        catch
        {
            return null;
        }
        finally
        {
            if (stagingTexture != IntPtr.Zero) Marshal.Release(stagingTexture);
            if (desktopTexture != IntPtr.Zero) Marshal.Release(desktopTexture);
            if (desktopResource != IntPtr.Zero) Marshal.Release(desktopResource);
            if (duplication != IntPtr.Zero) Marshal.Release(duplication);
            if (dxgiOutput1 != IntPtr.Zero) Marshal.Release(dxgiOutput1);
            if (dxgiOutput != IntPtr.Zero) Marshal.Release(dxgiOutput);
            if (dxgiAdapter != IntPtr.Zero) Marshal.Release(dxgiAdapter);
            if (dxgiDevice != IntPtr.Zero) Marshal.Release(dxgiDevice);
            if (d3dContext != IntPtr.Zero) Marshal.Release(d3dContext);
            if (d3dDevice != IntPtr.Zero) Marshal.Release(d3dDevice);
        }
    }

    private static IntPtr GetVtblMethod(IntPtr comPtr, int slotIndex)
    {
        IntPtr vtbl = Marshal.ReadIntPtr(comPtr);
        return Marshal.ReadIntPtr(vtbl, slotIndex * IntPtr.Size);
    }

    private delegate bool MonitorEnumProc(IntPtr hMonitor, IntPtr hdcMonitor, ref RECT lprcMonitor, IntPtr dwData);
    private delegate int GetParentDelegate(IntPtr self, ref Guid riid, out IntPtr parent);
    private delegate int EnumOutputsDelegate(IntPtr self, uint output, out IntPtr dxgiOutput);
    private delegate int DuplicateOutputDelegate(IntPtr self, IntPtr device, out IntPtr duplication);
    private delegate int AcquireNextFrameDelegate(IntPtr self, uint timeoutMs, out DXGI_OUTDUPL_FRAME_INFO frameInfo, out IntPtr desktopResource);
    private delegate int ReleaseFrameDelegate(IntPtr self);
    private delegate void GetTexDescDelegate(IntPtr self, out D3D11_TEXTURE2D_DESC desc);
    private delegate int CreateTexture2DDelegate(IntPtr self, ref D3D11_TEXTURE2D_DESC desc, IntPtr initData, out IntPtr tex);
    private delegate void CopyResourceDelegate(IntPtr self, IntPtr dst, IntPtr src);
    private delegate int MapDelegate(IntPtr self, IntPtr resource, uint subresource, uint mapType, uint mapFlags, out D3D11_MAPPED_SUBRESOURCE mapped);
    private delegate void UnmapDelegate(IntPtr self, IntPtr resource, uint subresource);

    [DllImport("user32.dll")]
    private static extern bool EnumDisplayMonitors(IntPtr hdc, IntPtr lprcClip, MonitorEnumProc lpfnEnum, IntPtr dwData);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool GetMonitorInfo(IntPtr hMonitor, ref MONITORINFOEX lpmi);

    [DllImport("shcore.dll")]
    private static extern int GetDpiForMonitor(IntPtr hmonitor, int dpiType, out uint dpiX, out uint dpiY);

    [DllImport("user32.dll")]
    private static extern int GetSystemMetrics(int nIndex);

    [DllImport("user32.dll")]
    private static extern IntPtr GetDC(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleBitmap(IntPtr hdc, int nWidth, int nHeight);

    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr hdc, IntPtr hgdiobj);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteObject(IntPtr hObject);

    [DllImport("gdi32.dll")]
    private static extern bool BitBlt(IntPtr hdcDest, int xDest, int yDest, int width, int height, IntPtr hdcSrc, int xSrc, int ySrc, uint rop);

    [DllImport("gdi32.dll")]
    private static extern int GetDIBits(IntPtr hdc, IntPtr hbmp, uint uStartScan, uint cScanLines, byte[] lpvBits, ref BITMAPINFO lpbi, uint uUsage);

    [DllImport("d3d11.dll")]
    private static extern int D3D11CreateDevice(
        IntPtr pAdapter,
        int driverType,
        IntPtr software,
        uint flags,
        IntPtr pFeatureLevels,
        uint featureLevels,
        uint sdkVersion,
        out IntPtr ppDevice,
        out int pFeatureLevel,
        out IntPtr ppImmediateContext);

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct MONITORINFOEX
    {
        public int cbSize;
        public RECT rcMonitor;
        public RECT rcWork;
        public uint dwFlags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
        public string szDevice;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BITMAPINFO
    {
        public uint biSize;
        public int biWidth;
        public int biHeight;
        public ushort biPlanes;
        public ushort biBitCount;
        public uint biCompression;
        public uint biSizeImage;
        public int biXPelsPerMeter;
        public int biYPelsPerMeter;
        public uint biClrUsed;
        public uint biClrImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct DXGI_OUTDUPL_FRAME_INFO
    {
        public long LastPresentTime;
        public long LastMouseUpdateTime;
        public uint AccumulatedFrames;
        public int RectsCoalesced;
        public int ProtectedContentMaskedOut;
        public long PointerPositionX;
        public long PointerPositionY;
        public int PointerVisible;
        public uint TotalMetadataBufferSize;
        public uint PointerShapeBufferSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct D3D11_TEXTURE2D_DESC
    {
        public uint Width;
        public uint Height;
        public uint MipLevels;
        public uint ArraySize;
        public uint Format;
        public uint SampleCount;
        public uint SampleQuality;
        public uint Usage;
        public uint BindFlags;
        public uint CPUAccessFlags;
        public uint MiscFlags;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct D3D11_MAPPED_SUBRESOURCE
    {
        public IntPtr pData;
        public uint RowPitch;
        public uint DepthPitch;
    }
}
