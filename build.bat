@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================================
echo  ePlan Switch v1.9.5 - EXE Build
echo ============================================================

echo.
where py >nul 2>nul
if errorlevel 1 (
    echo FEHLER: Der Python Launcher "py" wurde nicht gefunden.
    echo Installiere Python fuer Windows und aktiviere den Python Launcher.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] Virtuelle Umgebung wird erstellt...
    py -3 -m venv .venv
    if errorlevel 1 goto :error
) else (
    echo [1/6] Virtuelle Umgebung ist bereits vorhanden.
)

echo [2/6] Abhaengigkeiten werden hash-geprueft installiert...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-input --require-hashes -r requirements.txt
if errorlevel 1 goto :error

set "ICON_ARG="
if exist "logo.ico" (
    set "ICON_ARG=--icon="%~dp0logo.ico""
    echo Icon: logo.ico
) else if exist "logo.png" (
    set "ICON_ARG=--icon="%~dp0logo.png""
    echo Icon: logo.png ^(wird von PyInstaller mit Pillow umgewandelt^)
) else (
    echo Kein logo.ico oder logo.png gefunden. Es wird das Standard-EXE-Icon verwendet.
)

echo [3/6] Release-Dateien werden geprueft...
".venv\Scripts\python.exe" "validate_release.py"
if errorlevel 1 goto :error

echo [4/6] Alte Build-Dateien werden entfernt...
if exist "dist\config.json" (
    echo FEHLER: In dist\config.json liegt eine Benutzerkonfiguration.
    echo Sie wird nicht geloescht. Verschiebe sie vor dem Build aus dist.
    exit /b 1
)
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "Energieplan-Umschalter.spec" del /q "Energieplan-Umschalter.spec"

echo [5/6] Reproduzierbare Build-Umgebung wird gesetzt...
set "PYTHONHASHSEED=0"
set "SOURCE_DATE_EPOCH=1797379200"
set "PYTHONDONTWRITEBYTECODE=1"

echo [6/6] EXE wird gebaut...
".venv\Scripts\python.exe" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "ePlan-Switch" ^
    --specpath "build\spec" ^
    %ICON_ARG% ^
    "power_plan_switcher.py"
if errorlevel 1 goto :error

if exist "logo.ico" copy /y "logo.ico" "dist\logo.ico" >nul
if exist "logo.png" copy /y "logo.png" "dist\logo.png" >nul
if exist "README.md" copy /y "README.md" "dist\README.md" >nul
if exist "README_EN.md" copy /y "README_EN.md" "dist\README_EN.md" >nul
if exist "VERSION.txt" copy /y "VERSION.txt" "dist\VERSION.txt" >nul

echo.
echo ============================================================
echo  FERTIG
echo  EXE: %CD%\dist\ePlan-Switch.exe
echo  config.json wird absichtlich nicht nach dist kopiert.
echo  Eine vorhandene Benutzerkonfiguration bleibt erhalten.
echo ============================================================
exit /b 0

:error
echo.
echo ============================================================
echo  BUILD FEHLGESCHLAGEN
echo  Pruefe die Fehlermeldung oberhalb.
echo ============================================================
exit /b 1
