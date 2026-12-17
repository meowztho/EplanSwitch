# ePlan Switch 1.9.5

## Neu in Version 1.9.5

- **Speichern schließt den Konfigurationseditor nicht mehr:** Nach „Speichern“ und „Speichern und anwenden“ bleibt das Fenster geöffnet; geschlossen wird ausschließlich durch den Nutzer (Abbrechen, Esc oder Fensterschaltfläche).
- **Sprachwechsel in Echtzeit:** Die Auswahl von Deutsch oder English im Dropdown stellt die Editor-Oberfläche sofort ohne Speichern um; ungespeicherte Änderungen, offene Reiter und Auswahlen bleiben erhalten. Dauerhaft übernommen wird die Sprache weiterhin mit „Speichern“ oder „Speichern und anwenden“.
- **Einheitliche Symbole:** Die Profil-Tabs und Rollen-Badges im Editor verwenden exakt dieselbe Blatt-, Blitz- und Neutralpunkt-Geometrie wie das Taskleisten-Widget.
- **Natives Widget ohne Drittanbieter:** Das Widget besteht ausschließlich aus eigenem .NET-8-WPF-Code und direkten Windows-API-Aufrufen. Frühere Drittanbieter-Hinweise, Upstream-Lizenzdateien und Referenznennungen wurden entfernt; es gibt keine Paketabhängigkeiten.
- Konfigurationsschema 8, Energieprofile, Hotkey, Tray und Energieplan-Verhalten bleiben unverändert.

## Neu in Version 1.9.4

- Die redundante Leiste **„Direkt zu“** wurde vollständig entfernt; die vorhandenen Hauptreiter und der jeweilige einzelne Scrollbereich bleiben alleinige Navigation.
- Eigenständige Navigations-Callbacks, Zwischenspeicher, Übersetzungen und ausschließlich dafür bestehende Tests wurden entfernt.
- Die feste Speichern-Leiste, der umgebrochene Hilfetext und die responsive Hauptaktion bleiben erhalten.
- Dies ist ein gezielter Core-First-Rückbau ohne Änderung an Profilen, Hotkey, Tray, Konfigurationsschema oder Energieplan-Verhalten.

## Neu in Version 1.9.2

- Eine einzige Scrollfläche je Hauptreiter: kein konkurrierendes Mausrad-Scrolling der Netz-/Akku-Unterreiter mehr.
- Prozesslisten geben am eigenen Scrollende das Mausrad an den Einstellungsreiter weiter.
- Verbesserte native Windows-Oberfläche mit klaren Abschnittstiteln, responsiver Fenstergröße und jederzeit erreichbarer Aktionsleiste.
- Sicherer Energieplan-Löschschutz gegen gespeicherte, geänderte und mehrdeutige Profilreferenzen.
- Bei „Speichern und anwenden“ nur nach tatsächlich bestätigter Profilanwendung eine Erfolgsmeldung.
- Neue Tastenkürzel: Strg+S (Speichern), Strg+Enter (ausgewähltes Profil anwenden), Esc (Schließen).
- Versehentlich nach dem Schließen ausgeführte Tk-Fenster-Callbacks werden abgebrochen.

## Neu in Version 1.9.3

Die native Windows-Oberfläche bleibt erhalten. Im langen Reiter **Allgemein**
gibt es jetzt eine dauerhafte Abschnittsnavigation zu Start, Hotkey, Automatik,
CPU und Popup. Sie nutzt ausschließlich den bereits vorhandenen Scrollbereich.
Die Sprungziele bleiben auch bei aktivierter Lastautomatik und nach Reiterwechseln
erreichbar. Hinweise zu Profilen werden nur im jeweiligen Profilreiter angezeigt.

Der Einstellungsbereich schrumpft bei kompakten Fenstern; die Schaltflächen
**Speichern**, **Speichern und anwenden** sowie **Abbrechen** bleiben erreichbar.
Auch der Prozessauswahldialog orientiert seine Größe am Bildschirm.

Bei hoher DPI-Skalierung werden Abschnittsbuttons in zwei Zeilen angeordnet,
der Hilfetext umbrochen und die Hauptaktion kompakt beschriftet. Der Zustand der
Installationen ist unabhängig vom hier dokumentierten Quellrelease zu prüfen.

[English documentation](README_EN.md)

Leichte Windows-Tray-Anwendung zum schnellen Wechseln und Bearbeiten beliebig vieler Energieprofile.

## Funktionen

- Globaler Hotkey, standardmäßig **Strg + F12**
- Dynamische Tray-Anzeige des aktuell aktiven ePlan-Switch-Profils
- Beliebig viele Profile mit frei wählbarem Windows-Energieplan
- Profile hinzufügen, entfernen, umbenennen und vom Hotkey-Wechsel ausschließen
- CPU-Minimum und CPU-Maximum
- CPU-Boostmodus
- Core Parking: unverändert, benutzerdefiniert oder vollständig deaktiviert
- Energie-/Leistungspräferenz (EPP)
- Kühlungsrichtlinie
- Bildschirm-, Standby- und Ruhezustandszeiten für Netz- und Akkubetrieb
- Automatische Erkennung der von Windows angebotenen CPU-Einstellungen
- Optionale zweite Effizienzklasse für unterstützte Hybrid-CPUs
- Deutsch und Englisch
- Autostart für den aktuellen Windows-Benutzer
- Energieplan-Verwaltung zum Aktivieren, Entfernen und Wiederherstellen von Standardplänen
- Automatischer Wechsel nach Benutzer-Inaktivität oder Systemauslastung
- Externe `config.json`

## Neu in Version 1.9.1

- ePlan-Profilzustand und Windows-Energieplan sind intern getrennt. Mehrere ePlan-Profile dürfen denselben Windows-Plan verwenden.
- Das zuletzt erfolgreich angewendete ePlan-Profil wird in einer kleinen Laufzeitdatei `state.json` gespeichert. Dadurch bleibt die Tray-Anzeige auch nach einem Neustart eindeutig.
- Wird ein Windows-Energieplan im Reiter **Energiepläne** direkt aktiviert, wird der ePlan-Profilstatus bewusst auf „Unbekannt“ gesetzt.
- Teilweise angewendete Profile werden im Tray als „teilweise angewendet“ markiert.
- Wenn ein gespeicherter Plan nur noch über den Namen gefunden werden kann, wird der Fallback nur bei genau einem Treffer verwendet. Mehrdeutige Treffer werden abgelehnt.
- Eine `config.json` aus einer neueren, noch nicht unterstützten Schema-Version wird nicht mehr überschrieben oder zurückgesetzt.
- `validate_release.py` prüft vor dem EXE-Build Versions- und Schema-Konsistenz.
- Die RDP- und `tscon`-Logik aus 1.9.0 bleibt unverändert erhalten.

## Automatischer Profilwechsel

Unter **Allgemein → Automatischer Profilwechsel** stehen drei Modi zur Verfügung:

1. **Deaktiviert** – keine automatische Prüfung.
2. **Nach Benutzer-Inaktivität** – wechselt zwischen Nutzungs- und Idle-Profil.
3. **Nach Systemauslastung** – wechselt zwischen Energiespar- und Leistungsprofil.

Eine manuelle Profilwahl bleibt standardmäßig erhalten, bis sich der automatische Zustand wirklich ändert. Sofort auslösende Prozesse haben bewusst Vorrang und können die manuelle Auswahl direkt überschreiben.

## Lastabhängiger Profilwechsel

Der Lastmodus verwendet getrennte Schwellwerte für das Hoch- und Zurückschalten. Dadurch entsteht eine Hysterese und das Programm wechselt nicht ständig zwischen zwei Profilen.

Standardwerte:

- Leistungsprofil ab 35 % gesamter CPU-Auslastung
- Zurück zum Energiesparprofil unter 15 % CPU-Auslastung
- Überwachte Prozesse ab 3 % der gesamten CPU-Leistung
- Zurück unter 1 % Prozesslast
- Hohe Last muss 15 Sekunden anliegen
- Niedrige Last muss 120 Sekunden anliegen
- Nach einem Wechsel mindestens 30 Sekunden halten
- Prüfung alle 3 Sekunden

Die Werte können vollständig in der Oberfläche geändert werden.

### Prozessregeln

In den Prozessfeldern wird ein Muster pro Zeile eingetragen. `*` und `?` können als Platzhalter verwendet werden. Die Groß-/Kleinschreibung spielt keine Rolle.

#### Sofort auslösende Prozesse

Sobald ein passender Prozess erkannt wird, wechselt ePlan Switch beim nächsten Prüflauf direkt zum Leistungsprofil. Dieser Auslöser ist unabhängig von CPU-, Prozess- und GPU-Prozentwerten. Auch Hochlaufverzögerung, Mindesthaltezeit und eine manuelle Profilauswahl werden dabei bewusst übergangen.

Die Prozessprüfung erfolgt alle drei Sekunden. „Sofort“ bedeutet daher spätestens beim nächsten Prüflauf.

Remote Desktop wird separat über die Windows-Sitzungsverwaltung erkannt. Eine RDP-Sitzung zählt nur, wenn sie aktiv verbunden, entsperrt und innerhalb des eingestellten Zeitfensters verwendet wurde. Wird das Remote-Fenster geschlossen oder die Sitzung getrennt, wechselt Windows den Sitzungsstatus auf getrennt und ePlan Switch behandelt sie nicht mehr als Sofort-Auslöser. Das gleiche gilt nach Ablauf der konfigurierten RDP-Inaktivitätszeit.

Die Erkennung ist mit `tscon <Sitzungs-ID> /dest:console` kompatibel: Nach der Übergabe an die Konsole wird die Sitzung nicht mehr als aktive RDP-Verbindung gewertet. ePlan Switch führt `tscon` selbst niemals aus. Ein separates `tscon`-Skript sollte nicht bei jeder neuen RDP-Verbindung automatisch gestartet werden, da dieses Skript die neue Verbindung sonst unmittelbar wieder an die Konsole übergeben und eine Verbindungsschleife verursachen kann.

Dauerhaft laufende Dienste sollten nicht in die Liste der Sofort-Auslöser eingetragen werden, da sie das Leistungsprofil sonst dauerhaft aktiv halten. Nach dem Ende eines Sofort-Auslösers erfolgt das Zurückschalten weiterhin mit der eingestellten Niedriglast-Verzögerung.

#### Laufende Prozesse auswählen

Neben jedem Prozessfeld befindet sich **Aus laufenden Prozessen auswählen...**. Der Dialog erlaubt eine Mehrfachauswahl und zeigt Prozessname, PID und Programmpfad. Windows-Systemprozesse sind standardmäßig ausgeblendet und können bei Bedarf eingeblendet werden. Übernommen wird nur der ausführbare Dateiname, beispielsweise `PalServer-Win64-Shipping.exe`.

#### Lastabhängige Prozesse

Diese Prozesse lösen nur aus, wenn ihre gemeinsame CPU-Auslastung den eingestellten Schwellwert überschreitet.

Voreingestellt sind unter anderem:

```text
PalServer-Win64-Shipping.exe
PalServer.exe
*Server-Win64-Shipping.exe
ffmpeg.exe
sunshine.exe
```

`sunshine.exe` wird bewusst lastabhängig geprüft, weil Sunshine häufig als dauerhaft laufender Dienst eingerichtet ist. Eine aktive Übertragung wird zusätzlich über NVIDIA-GPU-, Encoder- oder Decoderlast erkannt, sofern NVML verfügbar ist.

#### Launcher und Elternprozesse

Bei diesen Mustern wird die Last des Launchers selbst ignoriert. Es zählen nur seine Unterprozesse.

Voreinstellung:

```text
DGSM*.exe
dgsm*.exe
```

Damit löst DGSM nicht allein den Wechsel aus. Ein von DGSM gestarteter dedizierter Gameserver kann das Leistungsprofil aktivieren, sobald dessen Unterprozess tatsächlich Last erzeugt. Falls der Launcher nach dem Start beendet wird, sollte der Name des dedizierten Servers zusätzlich unter **Lastabhängige Prozesse** eingetragen sein.

#### WSL, Docker und virtuelle Maschinen

Diese Prozesse werden ebenfalls nur bei messbarer CPU-Last berücksichtigt:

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

Ein gestarteter, aber untätiger Container oder eine nur bereitstehende Webseite hält daher nicht automatisch das Leistungsprofil aktiv. Erzeugt ein Webdienst echte Rechenlast, wird diese über `vmmem`, WSL oder den Docker-Backend-Prozess erkannt.

Sehr leichte Webseiten benötigen häufig kein Leistungsprofil. Soll ein bestimmter Dienst unabhängig von seiner Last immer Leistung erhalten, kann sein Windows-Prozess unter **Sofort auslösende Prozesse** eingetragen werden.

### NVIDIA-GPU

Optional werden über die bereits mit dem NVIDIA-Treiber gelieferte NVML-Bibliothek folgende Werte geprüft:

- GPU-Auslastung
- Video-Encoder-Auslastung
- Video-Decoder-Auslastung

Es ist kein zusätzliches Python-Paket erforderlich. Ist NVML nicht verfügbar, läuft die Automatik ohne GPU-Werte weiter.

## Ressourcenverbrauch

Die Automatik wurde bewusst leichtgewichtig umgesetzt:

- kein zusätzlicher Windows-Dienst
- kein Tastatur- oder Maus-Hook
- keine Aufzeichnung von Eingaben
- keine Abhängigkeit von `psutil`
- CPU-Zeiten und Prozessbaum direkt über die Windows-API
- Prozess- und Lastprüfung nur alle 3 Sekunden
- im Idle-Profil eine Eingabeprüfung pro Sekunde für eine schnelle Rückkehr
- bei deaktivierter Automatik keine Last- oder Idle-Abfrage
- `powercfg` wird nur bei einem tatsächlichen Profilwechsel gestartet

## Profile verwalten

Ein ePlan-Profil ist **kein eigener Windows-Energieplan**. Es speichert die von ePlan Switch verwalteten Werte und schreibt sie beim Anwenden auf den im Profil ausgewählten Windows-Energieplan. Andere Windows-Planwerte, die ePlan Switch nicht verwaltet, bleiben bestehen. Deshalb dürfen mehrere ePlan-Profile denselben Windows-Energieplan verwenden.

Jedes Profil besitzt einen eigenen Reiter.

- **+** fügt ein neues Profil hinzu.
- **Profil entfernen** entfernt nur das ePlan-Switch-Profil, nicht den Windows-Energieplan.
- **Beim Hotkey-Wechsel verwenden** bestimmt, ob das Profil im normalen Zyklus enthalten ist.
- Deaktivierte Profile bleiben bearbeitbar und können manuell angewendet werden.

## CPU-Einstellungen

### CPU-Leistungsbereich

CPU-Minimum und CPU-Maximum werden in Prozent angegeben. Ein Maximum unter 100 % kann den Boost begrenzen.

### Core Parking

- **Nicht verändern** – vorhandenen Windows-Wert beibehalten
- **Benutzerdefiniert** – Minimum und Maximum festlegen
- **Core Parking deaktivieren** – Minimum und Maximum auf 100 % setzen

### Energiepräferenz (EPP)

- `0` bevorzugt Leistung
- `100` bevorzugt Energiesparen

### Hybrid-CPU-Unterstützung

Zusätzliche Werte für eine zweite Effizienzklasse werden nur gesetzt, wenn Windows die entsprechenden Parameter anbietet. Nicht unterstützte Werte werden übersprungen und protokolliert.

## Energieplan-Verwaltung

Der Reiter **Energiepläne** kann:

- vorhandene Pläne aktivieren
- nicht verwendete Pläne entfernen
- fehlende Windows-Standardpläne wiederherstellen

Aktive oder einem Profil zugeordnete Pläne sind vor dem Entfernen geschützt.

## Zeitwerte

- `0` = Nie
- leer oder `null` = vorhandenen Windows-Wert nicht verändern
- positive Zahl = Minuten

## EXE bauen

Optional `logo.ico` oder `logo.png` in den Projektordner legen und anschließend `build.bat` in einer Kommandozeile ausführen. Voraussetzung ist Windows mit Python 3.12 und dem Python Launcher `py`; die Abhängigkeiten sind in `requirements.txt` exakt gepinnt und per SHA-256 gebunden. Für einen Offline-Build können `PIP_NO_INDEX=1` und `PIP_FIND_LINKS=<wheelhouse>` gesetzt werden.

`build.bat` läuft unbeaufsichtigt, prüft die Release-Dateien und setzt für reproduzierbare Builds `PYTHONHASHSEED=0`, `SOURCE_DATE_EPOCH=1797379200` sowie `PYTHONDONTWRITEBYTECODE=1`.

Ergebnis:

```text
dist\ePlan-Switch.exe
```

Zusätzlich werden Dokumentation und ein vorhandenes Logo nach `dist` kopiert. `build.bat` kopiert bewusst **keine** `config.json` nach `dist` und bricht ab, wenn bereits eine `dist\config.json` existiert, damit ein Build keine bestehende `dist\config.json` überschreibt oder löscht. Dieser Schutz gilt ausschließlich für `dist\config.json`; andere Dateien in `dist` (zum Beispiel `state.json`, Logs oder `config-fehlerhaft-*.json`) können beim Cleanup gelöscht werden. Für eine frische Installation legt ePlan Switch die Konfiguration beim ersten Start an; eine gewünschte `config.json` kann vor dem ersten Start manuell neben die EXE gelegt werden. `dist` ist kein Installer.

Neben der EXE sollten mindestens liegen:

```text
ePlan-Switch.exe
config.json
```

## Konfiguration und Migration

Die aktuelle Konfiguration verwendet `schema_version: 8`. Ältere Konfigurationen werden automatisch migriert. Eine Konfiguration mit einer **neueren** Schema-Version wird abgelehnt und unverändert gelassen. Vor einer Aktualisierung empfiehlt sich trotzdem eine Sicherung der angepassten `config.json`.

`state.json` enthält nur den zuletzt von ePlan Switch angewendeten Laufzeitzustand (Profil-ID, Windows-Plan-GUID und Anwendestatus). Die Datei wird automatisch erstellt und kann bei Bedarf gefahrlos gelöscht werden; dann zeigt ePlan Switch das aktive Profil zunächst als unbekannt an.

Fehler und übersprungene Einstellungen stehen in:

```text
energieplan-umschalter.log
```
