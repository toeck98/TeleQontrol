# Installation & HACS

Voraussetzung: Home Assistant mit installiertem [HACS](https://hacs.xyz) und ein vorbereiteter Fernseher ([TV vorbereiten](tv-preparation.md)).

## Installation über HACS

1. In Home Assistant **HACS** öffnen → Menü **⋮** (oben rechts) → **Benutzerdefinierte Repositories**.
2. Als Repository `https://github.com/toeck98/TeleQontrol` eintragen, als **Kategorie** `Integration` wählen und **Hinzufügen** klicken.
3. **TeleQontrol** in HACS suchen, öffnen und **Herunterladen** wählen (die neueste Version).
4. Home Assistant **neu starten**.
5. **Einstellungen → Geräte & Dienste → Integration hinzufügen → TeleQontrol** wählen.

## Automatische Update-Benachrichtigungen

HACS prüft regelmäßig auf neue GitHub-Releases. Gibt es eine neuere Version, erscheint sie in Home Assistant unter **Einstellungen → System → Updates** als Update-Entität *TeleQontrol*. Dort kannst du die Release-Notes lesen und das Update installieren; danach ist ein Neustart von Home Assistant nötig. In den HACS-Einstellungen lassen sich Benachrichtigungen für das Repository ein- und ausschalten.

## Fernseher einrichten

1. IP-Adresse (oder Host-Name) des TVs eingeben. Optional: Anzeigename, MAC-Adresse und Broadcast-Adresse für Wake-on-LAN.
2. Ist der ADB-Schlüssel dem TV noch unbekannt, erscheint der Schritt *ADB-Zugriff autorisieren*: den Dialog am TV bestätigen und **Absenden** wählen.
3. Der TV wird mit Modell, Eingängen und Geräteprofil als Gerät angelegt.

### Mehrere Fernseher

Wiederhole **Integration hinzufügen → TeleQontrol** für jeden weiteren TV. Jeder Fernseher ist ein eigener Eintrag mit eigenem Gerät, eigenen Entitäten und eigener Verbindung; der ADB-Dialog wird für jeden TV einmal bestätigt. Ein TV wird über seine Seriennummer identifiziert, nicht über die IP – ändert sich die IP, genügt **Neu konfigurieren** am Eintrag.

Die [Domain-Actions](../README.md#domain-actions) (`teleqontrol.send_keyevent`, `teleqontrol.apply_picture_preset`) können mehrere TVs auf einmal ansprechen. Entladen oder Deaktivieren eines TVs lässt die Actions für die übrigen TVs aktiv.

## Optionen

**Einstellungen → Geräte & Dienste → TeleQontrol → Konfigurieren** am jeweiligen TV:

| Option | Bedeutung |
|---|---|
| Scan-Intervall (TV an) | Sekunden zwischen Abfragen, solange der TV an ist (5–300, Standard 30) |
| Scan-Intervall (Standby) | Sekunden zwischen Abfragen im Standby oder aus (5–300, Standard 120) |
| Broadcast-Adresse | Zieladresse des Wake-on-LAN-Pakets (Standard `255.255.255.255`) |
| Eingangsnamen (Input-Aliases) | Eigene Namen für Eingänge, z. B. „HDMI 1“ → „Konsole“; leer lassen für den Standardnamen |

Nach dem Speichern wird nur dieser eine TV neu geladen.

## VLAN-/Subnetz-Hinweise (Wake-on-LAN)

Das Magic Packet ist ein UDP-**Broadcast** (Port 9) und wird nicht über Router hinweg weitergeleitet. Liegen Home Assistant und TV in **unterschiedlichen Subnetzen oder VLANs**, gilt:

- **Gezielte Broadcast-Adresse:** In den Optionen die Broadcast-Adresse des TV-Subnetzes eintragen, z. B. `192.0.2.255` für das Netz `192.0.2.0/24` (statt `255.255.255.255`). Der Router bzw. die Firewall muss *directed broadcasts* zu diesem Subnetz erlauben.
- **Besser:** Home Assistant eine Schnittstelle im TV-VLAN geben (zusätzliches VLAN-Interface bzw. Netzwerkzugriff im selben Layer-2-Segment), dann funktioniert der normale Broadcast.
- **Firewall:** ADB (TCP **5555**) muss von Home Assistant zum TV erreichbar sein, UDP **9** (Wake-on-LAN) in Richtung TV-Netz.
- Mehrere Netze: Die Broadcast-Adresse ist **pro TV** einstellbar.
- Bleibt der TV trotzdem aus, die Verbindung mit dem Button **Wake on LAN** testen und prüfen, ob Netzwerk-Standby am TV aktiv ist.
