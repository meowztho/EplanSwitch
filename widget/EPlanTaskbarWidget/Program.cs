using System;
using System.IO;
using System.Threading;
using System.Windows;

namespace EPlanTaskbarWidget;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--self-test")
            return WidgetState.RunSelfTests();

        using var mutex = new Mutex(true, @"Local\EPlanTaskbarWidget-566AC889", out var first);
        if (!first) return 0;

        string directory = FindEPlanDirectory(args);
        string configPath = Path.Combine(directory, "config.json");
        if (!File.Exists(configPath))
        {
            MessageBox.Show("ePlan-Konfiguration fehlt: " + directory,
                "ePlan Taskbar Widget", MessageBoxButton.OK, MessageBoxImage.Warning);
            return 2;
        }
        // Defense in depth: even a leftover legacy HKCU autostart cannot
        // activate the companion unless ePlan settings explicitly opt in.
        try
        {
            using var config = System.Text.Json.JsonDocument.Parse(File.ReadAllText(configPath));
            if (!config.RootElement.TryGetProperty("app", out var appOptions)
                || !appOptions.TryGetProperty("taskbar_widget", out var widgetOptions)
                || !widgetOptions.TryGetProperty("enabled", out var flag)
                || flag.ValueKind != System.Text.Json.JsonValueKind.True)
                return 0;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        {
            MessageBox.Show("Widget-Konfiguration ungültig: " + ex.Message,
                "ePlan Taskbar Widget", MessageBoxButton.OK, MessageBoxImage.Error);
            return 2;
        }

        using var shutdown = new EventWaitHandle(false, EventResetMode.AutoReset,
            @"Local\EPlanTaskbarWidget-Shutdown-566AC889");
        // Ignore a previously signalled stop left from a failed handoff.
        shutdown.WaitOne(0);
        var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        var window = new WidgetWindow(directory, shutdown);
        app.MainWindow = window;
        app.Run(window);
        return 0;
    }

    private static string FindEPlanDirectory(string[] args)
    {
        if (args.Length == 2 && args[0] == "--eplan-dir")
            return Path.GetFullPath(args[1]);
        // Single-file self-contained .NET applications may extract assemblies
        // into a runtime directory. Only the process executable's actual path
        // identifies the installed widget and its adjacent ePlan directory.
        string own = Path.GetDirectoryName(Environment.ProcessPath ?? "")
            ?? AppContext.BaseDirectory;
        if (File.Exists(Path.Combine(own, "config.json")))
            return own;
        return Directory.GetParent(own)?.FullName ?? own;
    }
}
