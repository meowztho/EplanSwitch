# ePlan Taskbar Widget

Native Windows taskbar companion for ePlan Switch, implemented with .NET 8 WPF and direct Win32 P/Invoke. It contains no third-party widget code, no NuGet packages, and no external UI, overlay, or tray libraries.

- Native 60×40 logical-pixel overlay positioned beside the Windows taskbar (left of the weather/widgets area with centered Start, right beside the notification area with left-aligned Start). The teal **leaf** marks the economical browsing profile, the amber **bolt** marks the performance profile, and full mode names remain in the tooltip. Slate gray indicates unknown, degraded, or transition states. It is a non-activating topmost tool window, not a shell extension and not owned by Explorer. The compact overlay restores its Win32 z-order every 75 ms; WPF content is redrawn **only when the profile or status changes**. The 850-ms profile poll uses cached `config.json`/`state.json`; unchanged files are not reopened and unchanged snapshots are not reparsed. Taskbar geometry is repositioned only when coordinates change. The **notification clock/calendar flyout can still briefly hide the overlay on closing**.
- Left-click sends a **targeted selected-profile signal** to the running ePlan Switch application over one of two local, auto-reset Windows named events. The main ePlan action queue resolves the selected IDs and remains the **only** owner of profile changes and `powercfg`. The global ePlan hotkey continues to cycle all enabled profiles independently. The widget never writes `state.json`, `config.json`, or Windows plan settings.
- The active identity is read from ePlan's own `state.json` and compared with the active OS plan GUID from `PowerGetActiveScheme`. A mismatched or missing identity shows **unknown**. A **verified profile outside the two widget targets** shows the dedicated neutral center dot between the teal leaf and amber bolt; the target icons dim and the tooltip names the other profile. Changes are never assumed successful merely because the input was sent.
- The ePlan configuration editor renders its profile-tab and detail badges from the **same leaf/bolt vector geometry** (`WidgetWindow.LeafIconGeometry` / `WidgetWindow.BoltIconGeometry`) and the same neutral dot. Changing the two widget selectors previews the assignment immediately; only Save persists it.
- Any number of ePlan profiles are supported overall. Choose **exactly two** enabled profiles under **ePlan → Configuration → General → Taskbar widget → Leaf profile / Bolt profile**. Stable IDs are stored in `app.taskbar_widget.profile_ids`. Configurations without `profile_ids` use the first two enabled profiles in `profile_order`. A third profile sharing a Windows power-plan GUID with either selected profile remains a **different identity** and is shown neutrally. Clicking from an unselected profile selects the first (leaf) profile.
- Right-click opens switching, the ePlan installation directory, and widget exit actions.
- **Off by default:** Enable the widget in ePlan Switch → Configuration → General → Taskbar widget. The additional "Start widget with Windows" checkbox is available only when the widget is enabled. Saving starts or gracefully stops the companion through a named Windows event; its separate HKCU autostart is opt-in.
- Standalone widget startup verifies `app.taskbar_widget.enabled == true` in the ePlan config; a stale Run entry cannot force it on when the setting is missing or false. Config schema 8 remains compatible and legacy configurations default to disabled.
- Operates in the current user session and requires the ePlan Switch main process running its targeted widget-command listener. The global hotkey configuration does not control the widget request path.
- The companion can live in `<ePlan install>\TaskbarWidget`; it then finds `config.json` and `state.json` in the parent directory. Or launch it with `--eplan-dir <absolute-directory>`.

## Build

.NET 8 Windows Desktop SDK is needed for development. **For installations with the Windows Desktop .NET 8 runtime already installed**, build the small framework-dependent executable:

```powershell
dotnet publish EPlanTaskbarWidget.csproj -c Release -r win-x64 --self-contained false -p:PublishSingleFile=true -o publish
```

It is approximately 177 KB and uses the shared Windows Desktop .NET 8 runtime. This deployment **requires** `Microsoft.WindowsDesktop.App` 8.x on the target machine. To distribute to computers without that runtime, retain the self-contained fallback:

```powershell
dotnet publish EPlanTaskbarWidget.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o publish-standalone
```

The self-contained fallback is approximately 162 MB. It must not be confused with the smaller runtime-dependent build.

Regression checks: `EPlanTaskbarWidget.exe --self-test`.

## Safety

The two named events are scoped to the local Windows session and use Windows default object access controls; they are **not an authenticated IPC protocol**. The main process revalidates the selected profile IDs on every request. If ePlan is not running, the event is unavailable; if applying the selected profile fails, the widget does not report success and times out after 15 seconds. The widget has no Windows power-plan writer; the running ePlan application remains the canonical owner of profile switching and applies all OS settings.

## Native implementation

All widget files are part of this repository and use only the .NET 8 Windows Desktop framework plus documented Windows APIs (`user32`, `kernel32`, `dwmapi`, `powrprof`). No third-party source code, package reference, or external runtime component is included.
