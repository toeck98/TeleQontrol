# TeleQontrol

Native **Home Assistant Custom Integration** (Python / HACS-kompatibel) zur rein softwareseitigen Steuerung von **TCL Google TV**-Fernsehern (entwickelt für den **TCL C7K**) über **ADB** und **Wake-on-LAN**.

## Motivation

Standard-Integrationen wie *Android TV Remote* decken nur Basis-Fernbedienungsfunktionen (Navigation, Lautstärke, App-Start) ab, bieten aber keinen direkten Zugriff auf TV-Hardware-Einstellungen wie Backlight/Helligkeit, Bildmodus, Local Dimming, Game Mode oder HDMI-Eingänge.

**TeleQontrol** spricht direkt die proprietären TCL-Android-Systemservices per `adb-shell` an (ohne externen ADB-Server und ohne On-Screen-Menüs) und kombiniert dies mit **Wake-on-LAN + ADB-Wake** für zuverlässiges Ein- und Ausschalten.

## Geplanter Funktionsumfang

- **Power (`media_player` / `switch`):**
  - Zuverlässiger Ein-/Aus-Status (`dumpsys power` → `mWakefulness`)
  - Ausschalten per ADB-Sleep (`input keyevent 223`)
  - Einschalten per Wake-on-LAN + anschließendem ADB-Wake
- **Bild & Panel (`number`, `select`, `switch`):**
  - Backlight / Panel-Helligkeit (`0–100`, live verifiziert)
  - Bildmodus (Standard, Filmmaker, Vivid, Game etc.)
  - Local Dimming, Micro Dimming, Mix Dimming
  - Kontrast, Schwarzwert, Schärfe, Gamma, Farbtemperatur, Motion Clarity
  - Game Mode, VRR, ALLM, HDR-Optionen
- **Eingänge (`select` / `media_player` source):**
  - Direktes Umschalten auf HDMI 1–4 (`HW15`–`HW18`) und Live-TV (`HW2`)
- **Audio & HDMI (`hdmi_control` / `vendor.tcl.audio`):**
  - eARC-Status, Nachtmodus, Dialog-/Bass-Enhancer, Tonmodus/Audio-Ausgang
- **Home Assistant UI:**
  - Einrichtung per Config Flow (IP, Port `5555`, MAC-Adresse für WoL)
  - HACS-kompatible Struktur (`custom_components/teleqontrol/`)

## Technische Dokumentation

Alle bereits auf dem TCL C7K verifizierten ADB-Befehle, Binder-Services und Methodensignaturen sind unter [docs/c7k-api-reference.md](docs/c7k-api-reference.md) dokumentiert.
