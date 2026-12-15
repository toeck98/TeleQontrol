# TeleQontrol – Projektanweisungen

## Ziel
Native Home Assistant Custom Integration (Python, HACS-kompatibel) unter `custom_components/teleqontrol/` zur rein softwareseitigen Steuerung eines TCL Google TV (**TCL C7K**, Plattform `TCL-EU-MT9653-S1` / `mt5896`, Android 14).

## Architektur & Grundsatzentscheidungen
- **Transport:** Direkte Python-ADB-Verbindung über `adb-shell` (Port `5555`) – kein externer ADB-Daemon, keine separate MQTT-Bridge.
- **Power-On:** 2-Stufen-Mechanismus aus Wake-on-LAN (Magic Packet an TV-MAC) + ADB-Wake, sobald Port `5555` wieder antwortet.
- **Systemservices:** Direkte Nutzung der TCL-Binder-Services (`tcl_tv_display`, `hdmi_control`, `tv_input`, `vendor.tcl.audio`) statt fragiler Tasten-Makros.
- **Wissensbasis:** Projektdokumentation, Entscheidungen und Learnings liegen zusätzlich im Second Brain unter `/srv/dev/LastBraincell/01_Projekte/TeleQontrol/`.

## Referenzen im Repo
- `docs/c7k-api-reference.md`: Alle bereits aus den Framework-JARs des TCL C7K extrahierten und verifizierten Binder-Transaktionen, HDMI-IDs und Standby-Erkenntnisse.

## Konventionen
- Niemals private ADB-Keys, Zugangsdaten, MAC-Adressen oder lokale LAN-IPs committen.
- Änderungen immer auf Feature-Branches (`agent/<kurzbeschreibung>`) entwickeln und per Pull Request einreichen.
