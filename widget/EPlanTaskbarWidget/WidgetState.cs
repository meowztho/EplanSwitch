using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;

namespace EPlanTaskbarWidget;

// ePlan owns switching, state.json, and powercfg; widget only renders verified identity.
internal enum Mode { Unknown, First, Second, Other }
internal readonly record struct Snapshot(
    Mode Mode, string Caption, bool Degraded, string Hotkey, string? Error,
    string FirstId, string SecondId, string FirstName, string SecondName)
{
    internal bool PairAvailable => FirstId.Length > 0 && SecondId.Length > 0;
}

internal static class WidgetState
{
    private static Snapshot Unknown(string caption, string? error = null) =>
        new(Mode.Unknown, caption, false, "", error, "", "", "", "");

    private sealed class CachedFile
    {
        private bool _exists;
        private DateTime _writeUtc;
        private long _length;
        private string? _text;

        internal string? ReadIfChanged(string path, out bool changed)
        {
            var file = new FileInfo(path);
            if (!file.Exists)
            {
                changed = _exists;
                _exists = false;
                _text = null;
                return null;
            }
            changed = !_exists || file.LastWriteTimeUtc != _writeUtc || file.Length != _length;
            if (changed)
            {
                // Read before updating the cache keys: an atomic ePlan rename
                // may race this read. On failure, retry on the next poll.
                string text = File.ReadAllText(path);
                _text = text;
                _exists = true;
                _writeUtc = file.LastWriteTimeUtc;
                _length = file.Length;
                DiskReadCount++;
            }
            return _text;
        }
    }

    private static string? _directory;
    private static CachedFile _configFile = new();
    private static CachedFile _stateFile = new();
    private static Guid? _lastWindowsPlan;
    private static bool _haveSnapshot;
    private static Snapshot _snapshot;
    internal static long DiskReadCount { get; private set; }

    internal static Snapshot Read(string directory)
        => Read(directory, WindowsShell.ActivePlanGuid());

    internal static Snapshot Read(string directory, Guid? activeWindowsPlan)
    {
        try
        {
            if (!StringComparer.OrdinalIgnoreCase.Equals(_directory, directory))
            {
                _directory = directory;
                _configFile = new CachedFile();
                _stateFile = new CachedFile();
                _haveSnapshot = false;
            }
            string? config = _configFile.ReadIfChanged(Path.Combine(directory, "config.json"), out bool configChanged);
            string? state = _stateFile.ReadIfChanged(Path.Combine(directory, "state.json"), out bool stateChanged);
            if (config is null) return Unknown("Unbekannt", "ePlan-Konfiguration fehlt.");
            if (!_haveSnapshot || configChanged || stateChanged || _lastWindowsPlan != activeWindowsPlan)
            {
                _snapshot = Resolve(config, state, activeWindowsPlan);
                _haveSnapshot = true;
                _lastWindowsPlan = activeWindowsPlan;
            }
            return _snapshot;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            _haveSnapshot = false;
            return Unknown("Unbekannt", ex.Message);
        }
    }

    internal static Snapshot Resolve(string configJson, string? stateJson, Guid? activeWindowsPlan)
    {
        using var config = JsonDocument.Parse(configJson);
        var root = config.RootElement;
        var app = root.GetProperty("app");
        var profiles = root.GetProperty("profiles");
        var order = app.GetProperty("profile_order");
        var enabled = new List<(string Id, string Name)>();
        foreach (var value in order.EnumerateArray())
        {
            var id = value.GetString();
            if (id is null || !profiles.TryGetProperty(id, out var profile)) continue;
            if (profile.TryGetProperty("enabled", out var flag) && flag.ValueKind != JsonValueKind.True)
                continue;
            string name = profile.TryGetProperty("display_name", out var label)
                ? label.GetString() ?? id : id;
            if (!enabled.Any(p => p.Id == id)) enabled.Add((id, name));
        }

        var hotkey = ReadHotkey(app);
        string[] pair;
        var options = app.TryGetProperty("taskbar_widget", out var widget) ? widget : default;
        if (widget.ValueKind == JsonValueKind.Object
            && widget.TryGetProperty("profile_ids", out var ids))
        {
            if (ids.ValueKind != JsonValueKind.Array)
                return Unknown("Auswahl ungültig", "Die Widget-Profilwahl ist ungültig.");
            pair = ids.EnumerateArray().Select(x =>
                x.ValueKind == JsonValueKind.String ? x.GetString() ?? "" : "").ToArray();
        }
        else
        {
            // Backward-compatible fallback; extra profiles do not break this widget.
            pair = enabled.Take(2).Select(x => x.Id).ToArray();
        }
        if (pair.Length != 2 || pair[0] == pair[1]
            || !enabled.Any(x => x.Id == pair[0]) || !enabled.Any(x => x.Id == pair[1]))
            return Unknown("2 Profile wählen", "Bitte in ePlan zwei aktivierte Widget-Profile auswählen.");

        string firstName = enabled.First(x => x.Id == pair[0]).Name;
        string secondName = enabled.First(x => x.Id == pair[1]).Name;

        Snapshot selected(Mode mode, string caption, bool degraded = false, string? error = null)
            => new(mode, caption, degraded, hotkey, error, pair[0], pair[1], firstName, secondName);

        if (activeWindowsPlan is null || stateJson is null)
            return selected(Mode.Unknown, "Unbekannt");
        using var state = JsonDocument.Parse(stateJson);
        var idState = state.RootElement.TryGetProperty("active_profile_id", out var rawId)
            ? rawId.GetString() : null;
        var guidText = state.RootElement.TryGetProperty("windows_plan_guid", out var rawGuid)
            ? rawGuid.GetString() : null;
        if (idState is null || !Guid.TryParse(guidText, out var persistedGuid)
            || persistedGuid != activeWindowsPlan.Value)
            return selected(Mode.Unknown, "Unbekannt");
        var status = state.RootElement.TryGetProperty("apply_status", out var rawStatus)
            ? rawStatus.GetString() : null;
        bool degraded = status == "degraded";
        if (idState == pair[0])
            return selected(Mode.First, firstName, degraded);
        if (idState == pair[1])
            return selected(Mode.Second, secondName, degraded);
        // Crucial with shared plan GUIDs: identity is the profile ID, not only the OS GUID.
        string otherName = enabled.FirstOrDefault(p => p.Id == idState).Name;
        return otherName is not null
            ? selected(Mode.Other, "Anderes Profil: " + otherName, degraded)
            : selected(Mode.Unknown, "Profilidentität unbekannt");
    }

    internal static string ReadHotkey(JsonElement app)
    {
        var hotkey = app.GetProperty("hotkey");
        string key = hotkey.GetProperty("key").GetString() ?? "";
        var parts = new List<string>();
        foreach (string modifier in new[] { "ctrl", "alt", "shift", "win" })
            if (hotkey.TryGetProperty(modifier, out var flag) && flag.ValueKind == JsonValueKind.True)
                parts.Add(modifier);
        parts.Add(key);
        return string.Join("+", parts);
    }

    internal static int RunSelfTests()
    {
        const string cfg = """
        {"app":{"profile_order":["summer","performance","other"],"hotkey":{"key":"F12","ctrl":true,"alt":false,"shift":false,"win":false},
        "taskbar_widget":{"enabled":true,"autostart":false,"profile_ids":["summer","performance"]}},
        "profiles":{"summer":{"enabled":true,"display_name":"Sommer"},"performance":{"enabled":true,"display_name":"Leistung"},
        "other":{"enabled":true,"display_name":"Drittes Profil"}}}
        """;
        const string summer = """
        {"active_profile_id":"summer","windows_plan_guid":"381b4222-f694-41f0-9685-ff5bb260df2e","apply_status":"success"}
        """;
        var balanced = Guid.Parse("381b4222-f694-41f0-9685-ff5bb260df2e");
        var first = Resolve(cfg, summer, balanced);
        Check(first.Mode == Mode.First, "first of three");
        Check(first.PairAvailable && first.FirstId == "summer" && first.SecondId == "performance", "selected pair");
        Check(Resolve(cfg, summer, Guid.Empty).Mode == Mode.Unknown, "OS mismatch");
        Check(Resolve(cfg, null, balanced).Mode == Mode.Unknown, "missing runtime state");
        Check(Resolve(cfg, summer.Replace("summer", "performance"), balanced).Mode == Mode.Second, "second profile");
        Check(Resolve(cfg, summer.Replace("success", "degraded"), balanced).Degraded, "degraded");
        Check(Resolve(cfg, summer.Replace("summer", "other"), balanced).Mode == Mode.Other, "third profile sharing GUID");
        Check(Resolve(cfg, summer.Replace("summer", "other"), balanced).Caption ==
            "Anderes Profil: Drittes Profil", "named unselected profile instead of misleading unknown");
        Check(Resolve(cfg, summer, balanced).Hotkey == "ctrl+F12", "unchanged global hotkey");
        const string differentPair = "\"profile_ids\":[\"performance\",\"other\"]";
        var altConfig = cfg.Replace("\"profile_ids\":[\"summer\",\"performance\"]", differentPair);
        Check(Resolve(altConfig, summer, balanced).Mode == Mode.Other, "outside selected pair");
        Check(Resolve(altConfig, summer.Replace("summer","other"), balanced).Mode == Mode.Second, "alternative chosen pair");
        var legacy = cfg.Replace("\"profile_ids\":[\"summer\",\"performance\"]", "\"enabled\":true");
        Check(Resolve(legacy, summer, balanced).Mode == Mode.First, "legacy three profiles fallback");
        string temp = Path.Combine(Path.GetTempPath(), "eplan-widget-cache-test-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            string configPath = Path.Combine(temp, "config.json");
            string statePath = Path.Combine(temp, "state.json");
            File.WriteAllText(configPath, cfg);
            File.WriteAllText(statePath, summer);
            long before = DiskReadCount;
            Check(Read(temp, balanced).Mode == Mode.First, "initial cache read");
            Check(DiskReadCount == before + 2, "only initial two files read");
            for (int poll = 0; poll < 20; poll++)
                Check(Read(temp, balanced).Mode == Mode.First, "cached polling stable");
            Check(DiskReadCount == before + 2, "polling does not reopen files");
            File.Delete(statePath);
            Check(Read(temp, balanced).Mode == Mode.Unknown, "state deletion invalidates identity");
            File.WriteAllText(statePath, summer.Replace("summer", "other"));
            Check(Read(temp, balanced).Mode == Mode.Other, "third profile independent of shared GUID");
            Check(DiskReadCount == before + 3, "only changed state file reread");
            File.WriteAllText(configPath, altConfig + " ");
            // NTFS can reuse the same timestamp for two rapid same-length writes.
            // Force a distinct metadata timestamp so this tests cache invalidation
            // rather than filesystem timestamp granularity.
            File.SetLastWriteTimeUtc(configPath, DateTime.UtcNow.AddSeconds(2));
            Check(Read(temp, balanced).Mode == Mode.Second, "changed config selects third profile");
            Check(DiskReadCount == before + 4, "only changed config reread");
        }
        finally
        {
            Directory.Delete(temp, recursive: true);
        }
        bool handled = false;
        Check(WidgetWindow.NoActivateWindowHook(
            IntPtr.Zero, 0x0021, IntPtr.Zero, IntPtr.Zero, ref handled) == new IntPtr(3)
            && handled, "widget WM_MOUSEACTIVATE must retain foreground focus");
        handled = false;
        Check(WidgetWindow.NoActivateWindowHook(
            IntPtr.Zero, 0x0100, IntPtr.Zero, IntPtr.Zero, ref handled) == IntPtr.Zero
            && !handled, "other messages pass through to WPF");
        Check(WindowsShell.NativeInputStructSize == 40, "Windows x64 INPUT ABI");
        Check(WindowsShell.ParseMainKey("F12") == 0x7B, "F12 code");
        var leaf = System.Windows.Media.Geometry.Parse(WidgetWindow.LeafIconGeometry);
        var bolt = System.Windows.Media.Geometry.Parse(WidgetWindow.BoltIconGeometry);
        Check(leaf.Bounds.Width >= 18.0 && leaf.Bounds.Height >= 18.0, "leaf icon vector geometry");
        Check(bolt.Bounds.Width >= 15.0 && bolt.Bounds.Height >= 20.0, "bolt icon vector geometry");
        Console.WriteLine("WIDGET_STATE_TESTS 27/27 PASS");
        return 0;
    }

    private static void Check(bool pass, string test)
    {
        if (!pass) throw new InvalidOperationException("Widget test failed: " + test);
    }
}
