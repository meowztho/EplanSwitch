using System;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;

namespace EPlanTaskbarWidget;

internal sealed class WidgetWindow : Window
{
    internal const string LeafIconGeometry =
        "M2,16 C4,5 12,2 20,2 C20,10 16,19 7,20 C12,13 15,10 18,7 C11,9 7,13 2,16 Z";
    internal const string BoltIconGeometry = "M13,1 L4,12 H10 L8,21 L19,9 H13 Z";

    private readonly string _eplanDirectory;
    private readonly System.Threading.EventWaitHandle _shutdown;
    private readonly Border _surface;
    private readonly Border _thumb;
    private readonly Canvas _track;
    private readonly System.Windows.Shapes.Path _firstIcon;
    private readonly System.Windows.Shapes.Path _secondIcon;
    private readonly System.Windows.Shapes.Ellipse _neutralIcon;
    private readonly DispatcherTimer _timer;
    private readonly DispatcherTimer _overlayTimer;
    private IntPtr _hwnd;
    private Snapshot _current;
    private Mode _expectedMode;
    private DateTime _waitingUntil;
    private bool _waiting;
    private string? _notice;
    private Snapshot _lastRenderedSnapshot;
    private bool _lastRenderedWaiting;
    private string? _lastRenderedNotice;
    private bool _hasRendered;

    internal WidgetWindow(string eplanDirectory, System.Threading.EventWaitHandle shutdown)
    {
        _eplanDirectory = eplanDirectory;
        _shutdown = shutdown;
        // Retain taskbar height for usable hit targets; 60 / 238 is
        // approximately 25% of the previous visible footprint.
        Width = 60;
        Height = 40;
        WindowStyle = WindowStyle.None;
        AllowsTransparency = true;
        Background = Brushes.Transparent;
        ResizeMode = ResizeMode.NoResize;
        ShowInTaskbar = false;
        ShowActivated = false;
        Focusable = false;
        Topmost = true;
        Title = "ePlan – Taskbar";
        SnapsToDevicePixels = true;
        UseLayoutRounding = true;

        _surface = new Border
        {
            CornerRadius = new CornerRadius(20),
            Background = Brush("#20242C"),
            BorderBrush = Brush("#56616F"),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(3, 3, 3, 3),
            Cursor = Cursors.Hand,
        };
        // Compact two-position slider. Full names remain in the tooltip.
        _track = new Canvas { Width = 50, Height = 30, ClipToBounds = true };
        var trackBackground = new Border
        {
            Width = 50, Height = 30, CornerRadius = new CornerRadius(15),
            Background = Brush("#111827")
        };
        Canvas.SetLeft(trackBackground, 0);
        _track.Children.Add(trackBackground);

        _thumb = new Border
        {
            Width = 23, Height = 26, CornerRadius = new CornerRadius(13),
            Background = Brush("#475569")
        };
        Canvas.SetLeft(_thumb, 2);
        Canvas.SetTop(_thumb, 2);
        _track.Children.Add(_thumb);

        // Crisp vector icons retain legibility at 60 × 40 WPF pixels:
        // a leaf for the economical browsing profile, a bolt for performance.
        _firstIcon = MakeIcon(LeafIconGeometry);
        _secondIcon = MakeIcon(BoltIconGeometry);
        Canvas.SetLeft(_firstIcon, 4);
        Canvas.SetTop(_firstIcon, 5);
        Canvas.SetLeft(_secondIcon, 28);
        Canvas.SetTop(_secondIcon, 5);
        _track.Children.Add(_firstIcon);
        _track.Children.Add(_secondIcon);
        // Distinct neutral marker only for a verified third profile; an
        // unknown/invalid runtime identity does not pretend to be a profile.
        _neutralIcon = new System.Windows.Shapes.Ellipse
        {
            Width = 8, Height = 8, Fill = Brush("#E2E8F0"),
            Stroke = Brush("#334155"), StrokeThickness = 1,
            Visibility = Visibility.Collapsed, IsHitTestVisible = false
        };
        Canvas.SetLeft(_neutralIcon, 21);
        Canvas.SetTop(_neutralIcon, 11);
        _track.Children.Add(_neutralIcon);
        _surface.Child = _track;
        Content = _surface;

        _surface.MouseLeftButtonUp += (_, e) => { e.Handled = true; Toggle(); };
        var menu = new ContextMenu();
        var toggle = new MenuItem { Header = "Zwischen ausgewählten Profilen wechseln" };
        toggle.Click += (_, _) => Toggle();
        menu.Items.Add(toggle);
        var open = new MenuItem { Header = "ePlan-Ordner öffnen" };
        open.Click += (_, _) => Process.Start(new ProcessStartInfo("explorer.exe", _eplanDirectory) { UseShellExecute = true });
        menu.Items.Add(open);
        menu.Items.Add(new Separator());
        var exit = new MenuItem { Header = "Widget beenden" };
        exit.Click += (_, _) => Close();
        menu.Items.Add(exit);
        _surface.ContextMenu = menu;

        SourceInitialized += (_, _) =>
        {
            _hwnd = new WindowInteropHelper(this).Handle;
            WindowsShell.ConfigureOverlay(_hwnd);
            // Complement WS_EX_NOACTIVATE so mouse clicks reach the widget
            // without stealing keyboard focus from the foreground application.
            HwndSource.FromHwnd(_hwnd)?.AddHook(NoActivateWindowHook);
            WindowsShell.PositionAtWidgetArea(_hwnd, Width, Height);
        };

        _timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(850) };
        _timer.Tick += (_, _) => Tick();
        // Explorer can reorder/hide the tiny overlay during flyout animations.
        // Use only a lightweight nonmoving Win32 z-order recovery; do not
        // repaint WPF, re-layout, re-open files or read the Windows power plan.
        _overlayTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(75) };
        _overlayTimer.Tick += (_, _) => WindowsShell.RestoreTaskbarZOrder(_hwnd);
        Loaded += (_, _) => { Tick(); _timer.Start(); _overlayTimer.Start(); };
        Closed += (_, _) => { _timer.Stop(); _overlayTimer.Stop(); };
    }

    internal static IntPtr NoActivateWindowHook(
        IntPtr hwnd, int message, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (message == 0x0021) // WM_MOUSEACTIVATE
        {
            handled = true;
            return new IntPtr(3); // MA_NOACTIVATE: process click, retain keyboard focus
        }
        return IntPtr.Zero;
    }

    private static System.Windows.Shapes.Path MakeIcon(string geometry) => new()
    {
        Data = Geometry.Parse(geometry),
        Width = 18,
        Height = 20,
        Stretch = Stretch.Uniform,
        Fill = Brush("#CAD3DF"),
        IsHitTestVisible = false
    };

    private static SolidColorBrush Brush(string hex) => new((Color)ColorConverter.ConvertFromString(hex));

    private void Tick()
    {
        if (_shutdown.WaitOne(0))
        {
            Close();
            return;
        }
        try
        {
            _current = WidgetState.Read(_eplanDirectory);
            if (_waiting)
            {
                if (_current.Mode == _expectedMode && !_current.Degraded)
                {
                    _waiting = false;
                    _notice = null;
                }
                else if (DateTime.UtcNow >= _waitingUntil)
                {
                    _waiting = false;
                    _notice = "Der Profilwechsel wurde nicht bestätigt. Bitte ePlan prüfen.";
                }
            }
            Render();
            PositionAndVisibility();
        }
        catch (Exception ex)
        {
            _notice = ex.Message;
            _waiting = false;
            Render();
        }
    }

    private void Render()
    {
        // Recreating brushes and a 140-ms animation on every 850-ms poll
        // allocates continuously even with an unchanged ePlan profile.
        if (_hasRendered && _lastRenderedSnapshot == _current
            && _lastRenderedWaiting == _waiting
            && string.Equals(_lastRenderedNotice, _notice, StringComparison.Ordinal))
            return;
        _lastRenderedSnapshot = _current;
        _lastRenderedWaiting = _waiting;
        _lastRenderedNotice = _notice;
        _hasRendered = true;
        Mode mode = _current.Mode;
        string color = mode switch
        {
            Mode.First => "#14B8A6",
            Mode.Second => "#F59E0B",
            _ => "#64748B"
        };
        if (_current.Degraded || _waiting) color = "#64748B";
        _thumb.Background = Brush(color);
        _thumb.Width = mode == Mode.Other ? 14 : 23;
        _thumb.Height = mode == Mode.Other ? 22 : 26;
        Canvas.SetTop(_thumb, mode == Mode.Other ? 4 : 2);
        _neutralIcon.Visibility = mode == Mode.Other ? Visibility.Visible : Visibility.Collapsed;
        double x = mode switch
        {
            Mode.First => 2,
            Mode.Second => 25,
            Mode.Other => 18,
            _ => 13.5
        };
        _thumb.BeginAnimation(Canvas.LeftProperty,
            new DoubleAnimation(x, TimeSpan.FromMilliseconds(140))
            { EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseOut } });

        _firstIcon.Opacity = mode == Mode.Other ? 0.32 : 1.0;
        _secondIcon.Opacity = mode == Mode.Other ? 0.32 : 1.0;
        _firstIcon.Fill = Brush(mode == Mode.First && !_waiting ? "#07191B" : "#E5E7EB");
        _secondIcon.Fill = Brush(mode == Mode.Second && !_waiting ? "#1C1405" : "#E5E7EB");

        // Unknown means no selected slot is active, not necessarily that ePlan
        // lost the actual identity (for example when a third profile is active).
        string active = _current.Caption;
        if (_current.Degraded) active += " (teilweise angewendet)";
        if (_waiting) active = "Profilwechsel läuft …";
        string details = _notice ?? _current.Error ?? "";
        string action = (mode == Mode.Unknown || mode == Mode.Other) && _current.PairAvailable
            ? $"Klick: zu {_current.FirstName} wechseln"
            : "Klick: zwischen diesen Profilen wechseln";
        _surface.ToolTip = $"ePlan: {active}\nBlatt: {_current.FirstName}\nBlitz: {_current.SecondName}\n{action}\n{details}";
        _surface.BorderBrush = Brush(_notice is null ? "#56616F" : "#EF4444");
    }

    private void PositionAndVisibility()
    {
        if (_hwnd == IntPtr.Zero) return;
        // Keep the taskbar switch available while the taskbar is visible.
        // Maximized/non-client Windows 11 panels can mimic fullscreen bounds;
        // automatically hiding here left the widget invisible in normal use.
        if (!IsVisible) Show();
        WindowsShell.PositionAtWidgetArea(_hwnd, Width, Height);
    }

    private void Toggle()
    {
        if (_waiting) return;
        if (Process.GetProcessesByName("ePlan-Switch").Length == 0)
        {
            _notice = "ePlan Switch läuft nicht.";
            Render();
            return;
        }
        if (!_current.PairAvailable)
        {
            _notice = "Zwei gültige Widget-Profile in ePlan auswählen.";
            Render();
            return;
        }
        int destination = _current.Mode == Mode.First ? 1 : 0;
        if (!WindowsShell.RequestSelectedProfile(destination))
        {
            _notice = "ePlan ist für eine gezielte Profilwahl nicht erreichbar.";
            Render();
            return;
        }
        _expectedMode = destination == 0 ? Mode.First : Mode.Second;
        _waitingUntil = DateTime.UtcNow.AddSeconds(15);
        _waiting = true;
        _notice = null;
        Render();
    }
}
