

ePlan Switch is a lightweight Windows tray application for quickly switching between and editing any number of power profiles. It can reduce power draw while idle and automatically return to the performance profile when real compute, server or game load appears.

<img src="logo.png" alt="ePlan Switch logo" width="50%">


ePlan Switch is a lightweight Windows tray application that switches between configurable power profiles manually or automatically based on user inactivity, system load, running processes, GPU activity, and Remote Desktop usage.

A lightweight Windows tray application for quickly switching between and editing configurable Windows power profiles.

ePlan Switch is a lightweight Windows tray application that switches
between configurable power profiles manually or automatically based on
user inactivity, system load, running processes, GPU activity, and
Remote Desktop usage.


[Version history](CHANGELOG_EN.md)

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
- Optional native taskbar widget (separate .NET 8 WPF EXE) with profile switching, right-click menu and its own exit command
- External `config.json`

## Quick start

1. Place `ePlan-Switch.exe` in its own folder and start it. On first start ePlan Switch creates `config.json` (schema 8) next to the EXE.
2. Open the tray icon and choose **Edit configuration**.
3. Create at least two profiles, for example a power-saving and a performance profile. Each profile selects a Windows power plan and defines which values ePlan Switch applies to it.
4. Under **General → Automatic profile switching**, enable **By system load** and assign the power-saving and performance profiles. Thresholds, delays and process rules can be edited there.
5. Apply with **Save** or **Save and apply selected profile**. The editor stays open; close it with **Cancel**, **Esc** or the window close button.

### Example: throttle an idle server and ramp up under game load

- Create a power-saving profile with a lower CPU maximum and the Windows power-saver plan.
- Create a performance profile with the full CPU range and the Windows high-performance plan.
- In **By system load** mode, assign both profiles and keep the default hysteresis values initially.
- Add the Windows process names of the game server, for example `PalServer-Win64-Shipping.exe`, to **Load-sensitive processes**. A process that must switch up immediately regardless of its load belongs in **Processes that trigger immediately**.
- Optionally enable the **taskbar widget** and select two profiles for leaf (power-saving profile) and bolt (performance profile).

Without sufficient load, ePlan Switch returns to the power-saving profile after the configured low-load delay. A started but idle server or container therefore does not keep the performance profile active indefinitely.

## Operation

- The global hotkey cycles through all profiles enabled for hotkey switching.
- The tray menu shows the active profile and allows applying individual profiles directly, editing or reloading the configuration, and opening the program folder.
- The configuration editor can switch between German and English immediately; unsaved changes are preserved. The language is persisted only with **Save** or **Save and apply selected profile**.
- An optional native taskbar widget can appear beside the taskbar. Left-click switches between the two selected widget profiles; right-click offers profile switching, opening the program folder and **Exit widget**.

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

## Installation and files

The release ZIP is not an installer. Extract it into its own folder; at minimum these files are needed:

```text
ePlan-Switch.exe
config.json
```

`config.json` is created automatically on first start. For the optional taskbar widget, the `TaskbarWidget` folder containing `EPlanTaskbarWidget.exe` must sit next to the main EXE. The widget is disabled by default and requires the .NET 8 Windows Desktop runtime.

## Configuration and migration

The current configuration uses `schema_version: 8`. Older configurations are migrated automatically. A configuration using a **newer** schema version is rejected and left unchanged. Backing up a customized `config.json` before upgrading is still recommended.

`state.json` contains only the last runtime state applied by ePlan Switch (profile ID, Windows plan GUID, and apply status). It is created automatically and can be deleted safely; ePlan Switch will then report the active profile as unknown until a profile is applied again.

Errors and skipped settings are written to:

```text
energieplan-umschalter.log
```

## Build the EXE

Optionally place `logo.ico` or `logo.png` in the project directory, then run `build.bat` from a command prompt. Requirements are Windows with Python 3.12 and the `py` Python Launcher; dependencies are exactly pinned and SHA-256 bound in `requirements.txt`. For an offline build, set `PIP_NO_INDEX=1` and `PIP_FIND_LINKS=<wheelhouse>`.

`build.bat` runs unattended, validates the release files and pins `PYTHONHASHSEED=0`, `SOURCE_DATE_EPOCH=1797379200` and `PYTHONDONTWRITEBYTECODE=1` for reproducible builds.

Output:

```text
dist\ePlan-Switch.exe
```

Documentation, changelogs and an existing logo are copied to `dist` as well. `build.bat` deliberately does **not** copy `config.json` into `dist` and aborts if `dist\config.json` already exists, so a build cannot overwrite or delete an existing `dist\config.json`. This guard covers **only** `dist\config.json`; other files in `dist` (for example `state.json`, logs or `config-fehlerhaft-*.json`) may be deleted by the cleanup step. For a fresh installation ePlan Switch creates the configuration on first start; a desired `config.json` may be placed next to the EXE before first start. `dist` is not an installer.

For a local start from the source tree, `start-python.bat` can be used instead.
