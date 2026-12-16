# TV vorbereiten

Diese Schritte werden **einmalig pro Fernseher** am TCL Google TV ausgeführt (Menünamen können je nach Firmware leicht abweichen). Danach kann Home Assistant den TV per ADB steuern und per Wake-on-LAN einschalten.

## 1. Entwickleroptionen freischalten

1. **Einstellungen → System → Info** (bzw. *Geräteeinstellungen → Info*) öffnen.
2. Den Eintrag **Build** (Build-Nummer) sieben Mal hintereinander mit **OK** auswählen, bis „Du bist jetzt Entwickler“ erscheint.
3. Zurück in **Einstellungen → System** ist nun **Entwickleroptionen** vorhanden.

## 2. USB-Debugging aktivieren (ohne Wireless-Debugging)

1. **Entwickleroptionen → USB-Debugging** einschalten und die Warnung bestätigen.
2. **Wireless-Debugging** (Debugging über WLAN) bleibt **ausgeschaltet**. TeleQontrol nutzt das klassische ADB über das Netzwerk auf dem festen Port **5555**, der nach dem Aktivieren von USB-Debugging am TV erreichbar ist (der TV muss dafür im selben Netzwerk hängen, per LAN-Kabel oder WLAN).

## 3. Schnellstart und Netzwerk-Standby

Damit der TV auch im Standby erreichbar bleibt und per Wake-on-LAN aufgeweckt werden kann:

1. **Einstellungen → System → Energie & Energie sparen** (bzw. *Stromversorgung*) öffnen.
2. **Schnellstart** (Quick Start) einschalten.
3. **Netzwerk-Standby** (Einschalten über Netzwerk / *Power on via network*) einschalten.

Ohne Netzwerk-Standby ist der TV im Standby nicht erreichbar (Deep Standby): Er wird in Home Assistant dann als *aus* angezeigt und lässt sich nicht einschalten, solange er nicht auf das Magic Packet reagiert.

## 4. IP-Adresse festlegen

Vergib dem TV in deinem Router eine **feste IP-Adresse** (DHCP-Reservierung). Die IP-Adresse brauchst du beim Einrichten der Integration; die MAC-Adresse für Wake-on-LAN wird, wenn der TV erreichbar ist, automatisch erkannt und kann sonst manuell eingetragen werden.

## 5. ADB-Dialog bestätigen

Beim ersten Verbindungsversuch einer Home-Assistant-Installation zeigt der TV den Dialog **„USB-Debugging zulassen?“**:

1. Das Häkchen **„Immer von diesem Computer zulassen“** setzen.
2. **Zulassen** bestätigen.
3. In Home Assistant im Schritt *ADB-Zugriff autorisieren* auf **Absenden** klicken.

Alle TVs verwenden denselben ADB-Schlüssel von Home Assistant, der Dialog muss aber **für jeden Fernseher einmal** bestätigt werden. Der Schlüssel liegt im Konfigurationsverzeichnis von Home Assistant (`.storage/teleqontrol/adbkey`) und darf nicht weitergegeben werden.

## Fehlersuche

| Symptom | Ursache / Lösung |
|---|---|
| „Verbindung nicht möglich“ | TV ist aus oder im Deep Standby – einschalten; USB-Debugging aktiv? IP-Adresse korrekt? |
| „Der TV hat diesen Home Assistant noch nicht autorisiert“ | ADB-Dialog am TV bestätigen (Schritt 5). |
| TV lässt sich nicht einschalten | Schnellstart und Netzwerk-Standby aktivieren; bei getrenntem Netz die [Broadcast-Adresse](installation-and-hacs.md#vlan--subnetz-hinweise-wake-on-lan) prüfen. |
| Nach einem TV-Update fehlt die Verbindung | USB-Debugging ist ggf. zurückgesetzt – erneut aktivieren und den Dialog bestätigen. |
