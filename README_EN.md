# ePlan Switch 1.9.5

## New in version 1.9.5

- **Saving no longer closes the configuration editor:** After “Save” and “Save and apply” the window stays open; it closes only when the user does so (Cancel, Esc, or the window close button).
- **Live language switching:** Selecting Deutsch or English in the dropdown immediately switches the editor interface without saving; unsaved edits, the open tab, and selections are preserved. The language is persisted with “Save” or “Save and apply”.
- **Consistent icons:** Profile tabs and role badges in the editor now use exactly the same leaf, bolt, and neutral-dot geometry as the taskbar widget.
- **Native widget without third parties:** The widget consists solely of original .NET 8 WPF code and direct Windows API calls. Earlier third-party notices, upstream license files, and reference mentions were removed; there are no package dependencies.
- Configuration schema 8, power profiles, hotkey, tray, and power-plan behavior are unchanged.

## New in version 1.9.4

- Removed the redundant **“Go to”** navigation strip. Existing main tabs and their single scroll areas remain the sole navigation.
- Deleted navigation-only callbacks, state, translations, and tests while preserving scroll behavior and the fixed Save footer.
- This is a Core-First simplification; profiles, hotkey, tray, configuration schema, and power-plan behavior are unchanged.

## New in version 1.9.2

- One scroll area per main tab; AC/DC sub-tabs no longer compete for mouse-wheel scrolling.
- Process-pattern editors pass wheel scrolling to their parent when at their own boundary.
- Improved native Windows interface, clearer headings, screen-adaptive window sizing, and persistent bottom actions.
- Plan deletion now protects saved, unsaved and ambiguous profile references.
- ?Save and apply? reports success only if applying the profile actually succeeded.
- Shortcuts: Ctrl+S to save, Ctrl+Enter to apply the selected profile, Esc to close.
- Pending Tk window callbacks are canceled when closing the editor.

[Deutsche Dokumentation](README.md)

A lightweight Windows tray application for quickly switching between and editing any number of power profiles.

## Features

- Global hotkey, default **Ctrl + F12**
- Dynamic tray display of the currently active ePlan Switch profile
- Any number of profiles with a selectable Windows power plan
- Add, remove, rename and exclude profiles from hotkey switching
- Processor minimum and maximum state
- Processor boost mode
- Core Parking: unchanged, custom or fully disabled
- Energy/performance preference (EPP)
- Cooling policy
- Display, sleep and hibernation timers for AC and battery power
- Automatic detection of CPU settings exposed by Windows
- Optional second-efficiency-class support for compatible hybrid CPUs
- German and English interface
- Per-user Windows autostart
- Power-plan manager for activation, removal and restoration
- Automatic switching by user inactivity or system load
- External `config.json`

## New in version 1.9.3

The familiar native Windows appearance is preserved. The long **General** tab
now has a fixed five-section navigator (Start, Hotkey, Automatic, CPU, Popup)
that uses its existing scroll viewport. Profile-specific notes appear only on
profile tabs. On compact windows, the settings scroll while **Save**, **Save and
apply**, and **Cancel** remain accessible. The process picker also sizes itself
to the display.

At higher DPI scaling, navigation wraps to two rows and the primary action
uses a compact label. Check each installed PC separately to confirm deployment.

## New in version 1.9.1

- ePlan profile state and the Windows power plan are tracked separately. Multiple ePlan profiles may intentionally use the same Windows plan.
- The last successfully applied ePlan profile is stored in a small runtime file, `state.json`, so the tray state remains unambiguous across restarts.
- Directly activating a Windows plan from the **Power plans** tab intentionally sets the ePlan profile state to “Unknown”.
- Partially applied profiles are marked as such in the tray.
- Name-based plan fallback is accepted only when it resolves to exactly one installed plan; ambiguous matches are rejected.
- A `config.json` from a newer unsupported schema is no longer overwritten or reset.
- `validate_release.py` checks version and schema consistency before the EXE build.
- The RDP and `tscon` behavior introduced in 1.9.0 remains unchanged.

## Automatic profile switching

Under **General → Automatic profile switching**, three modes are available:

1. **Disabled** – no automatic polling.
2. **By user inactivity** – switches between an active and an idle profile.
3. **By system load** – switches between a power-saving and a performance profile.

A manually selected profile is kept by default until the automatic state actually changes. Immediate process triggers intentionally take priority and may directly override the manual selection.

## Load-based profile switching

The load mode uses separate thresholds for switching up and switching back down. This hysteresis prevents frequent profile flapping.

Default values:

- Performance profile above 35% total CPU load
- Return below 15% CPU load
- Monitored processes above 3% of total CPU capacity
- Return below 1% monitored-process load
- High load must persist for 15 seconds
- Low load must persist for 120 seconds
- Minimum hold time of 30 seconds after a switch
- Polling every 3 seconds

All values are editable in the user interface.

### Process rules

Enter one pattern per line. `*` and `?` wildcards are supported and matching is case-insensitive.

#### Processes that trigger immediately

As soon as a matching process is detected, ePlan Switch switches directly to the performance profile on the next scan. This trigger is independent of CPU, monitored-process and GPU percentage thresholds. It also intentionally bypasses the high-load delay, minimum hold time and a manual profile selection.

Processes are scanned every three seconds, so “immediate” means no later than the next scan.

Remote Desktop is handled separately through Windows session management. An RDP session counts only while it is actively connected, unlocked and used within the configured time window. When the remote window is closed or the session is disconnected, Windows reports the session as disconnected and ePlan Switch no longer treats it as an immediate trigger. The same applies after the configured RDP idle time expires.

The detection is compatible with `tscon <session ID> /dest:console`: after the session is transferred to the console, it is no longer treated as an active RDP connection. ePlan Switch never runs `tscon` itself. A separate `tscon` script should not be launched automatically for every new RDP connection, because that script would immediately transfer the new connection back to the console and can create a reconnect loop.

Do not place permanently running services in the immediate-trigger list unless they should keep the performance profile active at all times. Switching back after an immediate trigger ends still uses the configured low-load delay.

#### Choose running processes

Each process field has a **Choose from running processes...** button. The dialog supports multiple selection and shows the process name, PID and executable path. Windows system processes are hidden by default and can be shown when needed. Only the executable name, such as `PalServer-Win64-Shipping.exe`, is added to the rule.

#### Load-sensitive processes

These processes trigger only when their combined CPU usage exceeds the configured threshold.

Defaults include:

```text
PalServer-Win64-Shipping.exe
PalServer.exe
*Server-Win64-Shipping.exe
ffmpeg.exe
sunshine.exe
```

`sunshine.exe` is deliberately load-sensitive because Sunshine is often installed as a continuously running service. Active streaming can also be detected through NVIDIA GPU, encoder or decoder utilization when NVML is available.

#### Launchers and parent processes

For these patterns, the launcher's own load is ignored. Only descendant processes are counted.

Default:

```text
DGSM*.exe
dgsm*.exe
```

This prevents DGSM itself from triggering the performance profile. A dedicated game server started by DGSM can trigger once its child process creates real load. If the launcher exits after starting the server, add the dedicated server executable to the **Load-sensitive processes** list as well.

#### WSL, Docker and virtual machines

The following processes are considered only when they produce measurable CPU load:

```text
vmmem*
wslhost.exe
wsl.exe
wslservice.exe
wslrelay.exe
com.docker.backend.exe
com.docker.build.exe
Docker Desktop.exe
dockerd.exe
```

An idle container or a hosted website waiting for requests therefore does not keep the performance profile active. Actual compute load is detected through `vmmem`, WSL or Docker backend processes.

Very light websites often do not need the performance profile. A service that should always request performance can be added to **Processes that trigger immediately**.

### NVIDIA GPU

When enabled, ePlan Switch uses the NVML library included with the NVIDIA driver to read:

- GPU utilization
- video encoder utilization
- video decoder utilization

No extra Python package is required. If NVML is unavailable, the automation continues without GPU metrics.

## Resource usage

The automation is intentionally lightweight:

- no additional Windows service
- no keyboard or mouse hooks
- no input recording
- no `psutil` dependency
- CPU times and process trees are read directly through the Windows API
- process and load polling only every 3 seconds
- one idle-input check per second while the idle profile is active
- no load or idle polling when automation is disabled
- `powercfg` runs only when a profile actually changes

## Profile management

An ePlan profile is **not a separate Windows power plan**. It stores the values managed by ePlan Switch and writes them to the Windows power plan selected by the profile when applied. Windows plan settings not managed by ePlan Switch remain unchanged. Multiple ePlan profiles may therefore use the same Windows power plan.

Each profile has its own tab.

- **+** adds a new profile.
- **Remove profile** removes only the ePlan Switch profile, not the Windows power plan.
- **Include in hotkey switching** controls whether the profile is part of the normal cycle.
- Disabled profiles remain editable and can still be applied manually.

## CPU settings

### Processor performance range

Minimum and maximum values are percentages. A maximum below 100% may limit boost behavior.

### Core Parking

- **Do not change** – preserve the existing Windows value
- **Custom** – configure minimum and maximum active-core percentages
- **Disable Core Parking** – set both values to 100%

### Energy preference (EPP)

- `0` favors performance
- `100` favors power saving

### Hybrid CPU support

Second-efficiency-class values are applied only when Windows exposes the corresponding parameters. Unsupported optional values are skipped and logged.

## Power-plan manager

The **Power plans** tab can:

- activate installed plans
- remove unused plans
- restore missing Windows standard plans

Active plans and plans assigned to a profile are protected from removal.

## Time values

- `0` = Never
- blank or `null` = keep the existing Windows value
- positive number = minutes

## Build the EXE

Optionally place `logo.ico` or `logo.png` in the project directory, then run `build.bat` from a command prompt. Requirements are Windows with Python 3.12 and the `py` Python Launcher; dependencies are exactly pinned and SHA-256 bound in `requirements.txt`. For an offline build, set `PIP_NO_INDEX=1` and `PIP_FIND_LINKS=<wheelhouse>`.

`build.bat` runs unattended, validates the release files and pins `PYTHONHASHSEED=0`, `SOURCE_DATE_EPOCH=1797379200` and `PYTHONDONTWRITEBYTECODE=1` for reproducible builds.

Output:

```text
dist\ePlan-Switch.exe
```

Documentation and an existing logo are copied to `dist` as well. `build.bat` deliberately does **not** copy `config.json` into `dist` and aborts if `dist\config.json` already exists, so a build cannot overwrite or delete an existing `dist\config.json`. This guard covers **only** `dist\config.json`; other files in `dist` (for example `state.json`, logs or `config-fehlerhaft-*.json`) may be deleted by the cleanup step. For a fresh installation ePlan Switch creates the configuration on first start; a desired `config.json` may be placed next to the EXE before first start. `dist` is not an installer.

At minimum, keep these files together:

```text
ePlan-Switch.exe
config.json
```

## Configuration and migration

The current configuration uses `schema_version: 8`. Older configurations are migrated automatically. A configuration using a **newer** schema version is rejected and left unchanged. Backing up a customized `config.json` before upgrading is still recommended.

`state.json` contains only the last runtime state applied by ePlan Switch (profile ID, Windows plan GUID, and apply status). It is created automatically and can be deleted safely; ePlan Switch will then report the active profile as unknown until a profile is applied again.

Errors and skipped settings are written to:

```text
energieplan-umschalter.log
```
