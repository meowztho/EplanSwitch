using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace EPlanTaskbarWidget;

// Native Win32 shell integration for the ePlan WPF overlay. Uses only Windows
// APIs from user32, kernel32, dwmapi and powrprof; no third-party components.
internal static class WindowsShell
{
    const int GwlExStyle = -20;
    const long ToolWindow = 0x80;
    const long NoActivate = 0x08000000;
    const uint NoActivatePosition = 0x10;
    static readonly IntPtr Topmost = new(-1);

    internal static IntPtr FindTaskbar() => FindWindow("Shell_TrayWnd", null);

    internal static void ConfigureOverlay(IntPtr hwnd)
    {
        long original = GetWindowLongPtr(hwnd, GwlExStyle).ToInt64();
        SetWindowLongPtr(hwnd, GwlExStyle, new IntPtr(original | ToolWindow | NoActivate));
        // No GWLP_HWNDPARENT: owning/parenting a WPF window to Explorer's
        // taskbar can cause the window to vanish when Widgets/Explorer changes.
    }

    internal static bool PositionAtWidgetArea(IntPtr hwnd, double w, double h)
    {
        var bar = FindTaskbar();
        if (bar == IntPtr.Zero || !GetWindowRect(bar, out var rect)) return false;
        // Position relative to Explorer, never change the WPF HWND owner.
        uint dpi = GetDpiForWindow(bar);
        double scale = dpi > 0 ? dpi / 96.0 : 1.0;
        int width = (int)Math.Round(w * scale);
        int height = (int)Math.Round(h * scale);
        int barWidth = rect.Right - rect.Left;
        int barHeight = rect.Bottom - rect.Top;
        bool horizontal = barWidth > barHeight;
        int left = rect.Left + (int)(10 * scale);
        if (horizontal && IsTaskbarLeftAligned())
        {
            // Windows 11 moves the weather/widgets area toward the right
            // when Start/taskbar buttons are left-aligned. Never cover Start/Search.
            var tray = FindWindowEx(bar, IntPtr.Zero, "TrayNotifyWnd", null);
            if (tray != IntPtr.Zero && GetWindowRect(tray, out var trayRect))
                left = trayRect.Left - width - (int)(8 * scale);
            else
                left = rect.Right - width - (int)(240 * scale);
        }
        if (!horizontal) left = rect.Left + Math.Max(0, (barWidth-width)/2);
        int top = horizontal ? rect.Top + Math.Max(0, (barHeight-height)/2) : rect.Top + (int)(10 * scale);
        // Avoid a full position/z-order transition when geometry is unchanged.
        // Fast recovery of Explorer flyouts is handled by RestoreTaskbarZOrder.
        if (GetWindowRect(hwnd, out var current)
            && current.Left == left && current.Top == top
            && current.Right == left + width && current.Bottom == top + height)
            return true;
        return SetWindowPos(hwnd, Topmost, left, top, width, height, NoActivatePosition);
    }

    internal static bool RestoreTaskbarZOrder(IntPtr hwnd)
    {
        if (hwnd == IntPtr.Zero) return false;
        // SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER |
        // SWP_SHOWWINDOW. Explorer may hide or reorder a layered WPF window
        // when the notification flyout opens or closes.
        return SetWindowPos(hwnd, Topmost, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010 | 0x0200 | 0x0040);
    }

    private static bool IsTaskbarLeftAligned()
    {
        try
        {
            using var key = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced");
            return Convert.ToInt32(key?.GetValue("TaskbarAl") ?? 1) == 0;
        }
        catch
        {
            return false;
        }
    }

    internal static bool IsFullscreenForeground(IntPtr own)
    {
        var fg = GetForegroundWindow();
        if (fg == IntPtr.Zero || fg == own || fg == FindTaskbar()) return false;
        // Only fullscreen on the taskbar's monitor may hide this widget.
        // A fullscreen video/game on another monitor must not hide the primary taskbar.
        var monitor = MonitorFromWindow(fg, 2);
        var taskbar = FindTaskbar();
        if (taskbar == IntPtr.Zero || monitor != MonitorFromWindow(taskbar, 2)) return false;
        var info = new MonitorInfo { Size = Marshal.SizeOf<MonitorInfo>() };
        if (monitor == IntPtr.Zero || !GetMonitorInfo(monitor, ref info)) return false;
        if (!GetWindowRect(fg, out var win)) return false;
        // Ignore invisible resize borders of maximized application windows.
        // Their raw RECT can extend into the taskbar despite not being fullscreen.
        if (DwmGetWindowAttribute(fg, 9, out var visible, Marshal.SizeOf<NativeRect>()) == 0)
            win = visible;
        var bounds = info.Monitor;
        return win.Left <= bounds.Left + 2 && win.Top <= bounds.Top + 2
            && win.Right >= bounds.Right - 2 && win.Bottom >= bounds.Bottom - 2;
    }

    internal static Guid? ActivePlanGuid()
    {
        IntPtr plan = IntPtr.Zero;
        try
        {
            if (PowerGetActiveScheme(IntPtr.Zero, out plan) != 0 || plan == IntPtr.Zero) return null;
            return Marshal.PtrToStructure<Guid>(plan);
        }
        finally
        {
            if (plan != IntPtr.Zero) LocalFree(plan);
        }
    }

    internal static bool RequestSelectedProfile(int slot)
    {
        if (slot is not (0 or 1)) return false;
        string name = slot == 0
            ? @"Local\EPlanTaskbarWidget-ProfileFirst-566AC889"
            : @"Local\EPlanTaskbarWidget-ProfileSecond-566AC889";
        IntPtr handle = OpenEvent(0x0002, false, name); // EVENT_MODIFY_STATE
        if (handle == IntPtr.Zero) return false; // ePlan not ready
        try { return SetEvent(handle); }
        finally { CloseHandle(handle); }
    }

    internal static bool PressHotkey(string value)
    {
        string[] parts = value.Split('+', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        var keys = new List<ushort>();
        foreach (string part in parts)
        {
            switch (part.ToLowerInvariant())
            {
                case "ctrl": keys.Add(0x11); break;
                case "alt": keys.Add(0x12); break;
                case "shift": keys.Add(0x10); break;
                case "win": keys.Add(0x5B); break;
                default:
                    var key = ParseMainKey(part);
                    if (key == 0) return false;
                    keys.Add(key);
                    break;
            }
        }
        if (keys.Count == 0 || keys.Count > 5) return false;
        var events = new List<NativeInput>();
        foreach (ushort key in keys)
            events.Add(Input(key, false));
        for (int n = keys.Count-1; n >= 0; n--)
            events.Add(Input(keys[n], true));
        return SendInput((uint)events.Count, events.ToArray(), Marshal.SizeOf<NativeInput>()) == events.Count;
    }

    internal static int NativeInputStructSize => Marshal.SizeOf<NativeInput>();

    internal static ushort ParseMainKey(string s)
    {
        if (s.Length >= 2 && s.StartsWith("F", StringComparison.OrdinalIgnoreCase)
            && int.TryParse(s[1..], out int f) && f is >= 1 and <= 24) return (ushort)(0x6F+f);
        if (s.Length == 1 && char.IsLetterOrDigit(s[0])) return (ushort)char.ToUpperInvariant(s[0]);
        return 0;
    }

    static NativeInput Input(ushort key, bool up)
        => new() { Type = 1, Union = new InputUnion { Keyboard = new KeyboardInput { VirtualKey = key, Flags = up ? 2u : 0u } } };

    [StructLayout(LayoutKind.Sequential)] private struct NativeRect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] private struct MonitorInfo
    {
        public int Size;
        public NativeRect Monitor;
        public NativeRect Work;
        public int Flags;
    }
    [StructLayout(LayoutKind.Sequential)] private struct NativeInput
    {
        public uint Type;
        public InputUnion Union;
    }
    // Windows INPUT uses a 32-byte union on x64 (MOUSEINPUT is larger than KEYBDINPUT).
    // Without explicit padding Marshal.SizeOf<NativeInput>() is 32 instead of 40,
    // causing SendInput to fail with ERROR_INVALID_PARAMETER (87).
    [StructLayout(LayoutKind.Explicit, Size = 32)] private struct InputUnion
    {
        [FieldOffset(0)] public KeyboardInput Keyboard;
    }
    [StructLayout(LayoutKind.Sequential)] private struct KeyboardInput
    {
        public ushort VirtualKey;
        public ushort Scan;
        public uint Flags;
        public uint Time;
        public UIntPtr ExtraInfo;
    }

    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string? name);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr FindWindowEx(IntPtr parent, IntPtr previous, string className, string? name);
    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr hwnd, out NativeRect rect);
    [DllImport("user32.dll")]
    static extern uint GetDpiForWindow(IntPtr hwnd);
    [DllImport("user32.dll", EntryPoint="GetWindowLongPtrW")]
    static extern IntPtr GetWindowLongPtr(IntPtr hwnd, int index);
    [DllImport("user32.dll", EntryPoint="SetWindowLongPtrW")]
    static extern IntPtr SetWindowLongPtr(IntPtr hwnd, int index, IntPtr value);
    [DllImport("user32.dll")]
    static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")]
    static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);
    [DllImport("dwmapi.dll")]
    static extern int DwmGetWindowAttribute(IntPtr hwnd, int attribute, out NativeRect result, int size);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr OpenEvent(uint desiredAccess, bool inheritHandle, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetEvent(IntPtr handle);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("powrprof.dll")]
    static extern uint PowerGetActiveScheme(IntPtr root, out IntPtr active);
    [DllImport("kernel32.dll")]
    static extern IntPtr LocalFree(IntPtr handle);
    [DllImport("user32.dll", SetLastError=true)]
    static extern uint SendInput(uint n, NativeInput[] inputs, int size);
}
