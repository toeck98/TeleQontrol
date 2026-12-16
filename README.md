# TeleQontrol

Native **Home Assistant Custom Integration** (HACS-kompatibel) zur rein softwareseitigen Steuerung von **TCL Google TV**-Fernsehern (entwickelt für den **TCL C7K**) über **ADB** und **Wake-on-LAN**.

Standard-Integrationen wie *Android TV Remote* decken nur Basis-Fernbedienungsfunktionen ab. **TeleQontrol** spricht zusätzlich die TCL-Systemservices direkt an (ohne externen ADB-Server, ohne On-Screen-Menüs, ohne Tasten-Makros) und erreicht damit Bildeinstellungen, HDMI-Eingänge und Diagnosewerte, die sonst nur im TV-Menü verfügbar sind. Zum Einschalten kombiniert die Integration **Wake-on-LAN** mit einem **ADB-Wake**.

## Funktionsumfang

| Plattform | Entitäten (je Fernseher) |
|---|---|
| `media_player` | Ein/Aus, Lautstärke, Stumm, Eingangsquelle (HDMI 1–4, Live-TV) |
| `number` | Backlight, Helligkeit, Kontrast, Schärfe (0–100) |
| `select` | Eingangsquelle, Bildmodus, Farbtemperatur, Motion Clarity |
| `switch` | VRR, ALLM |
| `sensor` | HDR-Modus, VRR-Bildwiederholrate |
| `binary_sensor` | eARC (Diagnose) |
| `button` | Wake on LAN, Aktualisieren |

Die Bild-Entitäten richten sich nach dem erkannten **Geräteprofil**: Der TCL C7K bekommt alle oben genannten Entitäten, unbekannte Android-TV-Modelle nur Power, Lautstärke, Eingänge und die Buttons – es werden nie ungeprüfte Systemaufrufe abgesetzt.

### Mehrere Fernseher

Ein Konfigurationseintrag ist ein Fernseher. Jeder TV hat eine eigene ADB-Verbindung, einen eigenen Coordinator, eigene Polling-Intervalle und ein eigenes Gerät in Home Assistant; ein ausgeschalteter oder fehlerhafter TV beeinflusst die anderen nicht. Beliebig viele TVs lassen sich über **Integration hinzufügen** einrichten.

### Domain-Actions

Zwei Actions gelten für einen oder mehrere TVs gleichzeitig. Als Ziel wählst du in der UI ein oder mehrere **Geräte** (YAML: `device_id`) und/oder einen **Konfigurationseintrag** (`entry_id`). Ohne Ziel werden **alle geladenen** TeleQontrol-TVs angesprochen.

**`teleqontrol.send_keyevent`** – sendet einen Android-Tastencode (1–65535):

```yaml
action: teleqontrol.send_keyevent
target:
  device_id:
    - <geraete-id-wohnzimmer>
    - <geraete-id-schlafzimmer>
data:
  keycode: 85 # KEYCODE_MEDIA_PLAY_PAUSE
```

**`teleqontrol.apply_picture_preset`** – setzt mehrere Bildwerte nacheinander und aktualisiert jeden TV danach genau einmal. Mindestens ein Wert ist Pflicht: `backlight`, `brightness`, `contrast`, `sharpness` (je 0–100), `color_temperature`, `motion_clarity`.

```yaml
action: teleqontrol.apply_picture_preset
target:
  device_id: <geraete-id-wohnzimmer>
data:
  backlight: 80
  contrast: 95
  color_temperature: warm
  motion_clarity: "off"
```

Alle Ziel-TVs werden vor dem Schreiben geprüft: Unterstützt ein TV (z. B. ein generisches Profil) eine der Einstellungen nicht, wird nichts geschrieben und die Action meldet einen Fehler. Die Actions stehen bereit, solange mindestens ein TeleQontrol-TV geladen ist. Die Auswahl eines Bereichs, einer Etage oder eines Labels als Ziel wird nicht aufgelöst – wähle Geräte oder Einträge.

## Schnellstart (HACS)

1. In HACS **Benutzerdefinierte Repositories** öffnen, `https://github.com/toeck98/TeleQontrol` mit Kategorie **Integration** hinzufügen und **TeleQontrol** herunterladen.
2. Home Assistant neu starten.
3. Am TV USB-Debugging und Netzwerk-Standby aktivieren ([TV vorbereiten](docs/tv-preparation.md)).
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → TeleQontrol**, IP-Adresse eingeben und den ADB-Dialog am TV bestätigen.

**Updates** erscheinen automatisch unter **Einstellungen → System → Updates**, sobald ein neues Release veröffentlicht ist – Details in [Installation & HACS](docs/installation-and-hacs.md).

## Diagnose

Unter **Einstellungen → Geräte & Dienste → TeleQontrol → ⋮ → Diagnose herunterladen** gibt es einen Export mit Profil, aktuellem TV-Zustand und Eingängen. IP/Host, MAC-Adresse, Seriennummer, ADB-Schlüsselpfad und die eindeutige ID sind darin automatisch geschwärzt (`**REDACTED**`), sodass der Export in Fehlerberichten geteilt werden kann.

## Dokumentation

- [TV vorbereiten](docs/tv-preparation.md) – Entwickleroptionen, USB-Debugging, Netzwerk-Standby
- [Installation & HACS](docs/installation-and-hacs.md) – Installation, Updates, mehrere TVs, Optionen, VLAN/Subnetze
- [C7K-API-Referenz](docs/c7k-api-reference.md) – verifizierte Binder-Transaktionen, HDMI-IDs, Standby-Erkenntnisse
- [Entwicklung](docs/development.md) – Setup, Tests, Architektur, Release-Prozess
