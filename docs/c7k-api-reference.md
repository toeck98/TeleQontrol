# TCL C7K – Verifizierte ADB- & Systemservice-Referenz

Diese Referenz fasst alle Erkenntnisse aus der initialen Analyse eines **TCL C7K** (EU-Modell) zusammen.

## 1. Geräte- & Plattformdaten

| Eigenschaft | Wert |
|---|---|
| Modell / Device | `Smart TV Pro` / `G08` |
| Client-Typ | `TCL-EU-MT9653-S1` |
| SoC / Hardware | `mt5896` (MediaTek Pentonic 700 / MT9653) |
| OS | Android 14 (Google TV) |
| ADB-Port | `5555` (statisch) |

## 2. Voraussetzungen am TV

1. **Entwickleroptionen** aktivieren (*Einstellungen → System → Info* → 7× auf Build).
2. **USB-Debugging** aktivieren → setzt automatisch `persist.sys.usb.config=adb` und `service.adb.tcp.port=5555`.
3. **Wireless-Debugging kann deaktiviert bleiben** – Port `5555` bleibt dauerhaft erreichbar (verifiziert).
4. **Schnellstart** (*Quick Start*) und **Netzwerk-Standby** (*Network Standby*) aktivieren.
   - Hinweis: `settings get system com.tcl.initSetup.BASICMODEL` ist auf dem C7K bereits `false` (Netzwerk-Standby nicht versteckt).

## 3. Relevante Android-/TCL-Systemservices

Aus `service list` auf dem C7K:
- `tcl_tv_display` (`com.tcl.tv.display.ITvDisplayManagerService`) – Bild, Backlight, Dimming, Game Mode, HDR
- `hdmi_control` (`android.hardware.hdmi.ITclHdmiControlServiceEx`) – eARC, CEC, Nachtmodus, Audio-Enhancer
- `tcl_tvinput` (`com.tcl.dtv.ITService`) – TV-Inputs
- `tcl_mode_manager` (`android.mode.ITclModeManager`) – Modi/Presets
- `vendor.tcl.audio.ITclAudio/default` – Audio / Tonmodus / Ausgang *(noch zu analysieren)*
- `vendor.tcl.display.screencontrol.ITclScreenControl/default` – Bildschirm-Steuerung *(noch zu analysieren)*
- `tv_input` (`android.media.tv.ITvInputManager`) – HDMI-Passthrough-Inputs
- `power` (`android.os.IPowerManager`) – Power-/Wakefulness-Status

### Quelle der AIDL-Definitionen auf dem TV
- `/system_ext/framework/com.tcl.tv.display.jar`
- `/system_ext/framework/com.tcl.tvinput.jar`
- `/system_ext/framework/com.tcl.hdmi.jar`
- `/apex/com.tcl.tcore/javalib/tcl-framework.jar`

## 4. `tcl_tv_display` (`ITvDisplayManagerService`)

### Live verifiziert
- **Backlight lesen (`TX 101`):**
  ```bash
  service call tcl_tv_display 101
  # Rückgabe z. B.: Result: Parcel(00000000 00000014) -> 0x14 = 20
  ```
- **Backlight setzen (`TX 100`, Signatur `setBacklight(I, I, I) -> Z`):**
  ```bash
  service call tcl_tv_display 100 i32 0 i32 <LEVEL_0_TO_100> i32 0
  # Rückgabe: Result: Parcel(00000000 00000001) -> true
  # Live verifiziert: 20 -> 100 -> 20
  ```

### Extrahierte Transaktionen & Methodensignaturen (noch live zu testen & Enum-Werte zu mappen)

| Einstellung | Getter TX | Setter TX | Setter-Signatur |
|---|---|---|---|
| Picture Mode | `27` (`getPictureMode() -> I`) | `26` | `setPictureMode(I, I, I, I) -> Z` |
| Picture Mode by Type | – | `182` | `setPictureModeByType(I, I, I, I, I) -> Z` |
| Brightness (Schwarzwert) | `30` (`getBrightness(I) -> I`) | `29` | `setBrightness(I, I, I, I) -> Z` |
| Contrast | `32` (`getContrast(I) -> I`) | `31` | `setContrast(I, I, I, I) -> Z` |
| Sharpness | `36` (`getSharpness(I) -> I`) | `35` | `setSharpness(I, I, I, I) -> Z` |
| Dynamic Contrast | `48` | `47` | – |
| Gamma Level | `52` (`getGammaLevel() -> I`) | `51` | `setGammaLevel(I, I, I) -> Z` |
| Color Temperature | `54` (`getColorTemperature(I) -> I`) | `53` | `setColorTemperature(I, I, I, I) -> Z` |
| Motion Clarity | `77` (`getMotionClarity(I) -> I`) | `76` | `setMotionClarity(I, I, I, I) -> Z` |
| LED Motion Clarity | `85` | `84` | – |
| Local Dimming | `97` (`getLocalDimming() -> I`) | `96` | `setLocalDimming(I, I, I) -> Z` |
| Micro Dimming | `99` | `98` | – |
| Backlight | `101` (`getBacklight() -> I`) | `100` | `setBacklight(I, I, I) -> Z` |
| Mix Dimming | `105` | `104` | – |
| VRR Mode | `125` (`getVRRMode(I) -> I`) | `124` | `setVRRMode(I, I, I) -> Z` |
| ALLM Mode | `127` (`getALLMMode(I) -> I`) | `126` | `setALLMMode(I, I, I) -> Z` |
| Game Picture Mode Type | `158` | `157` | – |
| Game Mode Config | `160` (`getGameModeConfig(I) -> I`) | `159` | `setGameModeConfig(I, I, I) -> Z` |
| HDR Mode | `172` | `173` | – |
| HDR Tone Mapping Adjust | `146` | `145` | – |

## 5. `hdmi_control` (`ITclHdmiControlServiceEx`)

Auszug aus `tcl-framework.jar`:
- `TX 10001`: `getEarcStatus() -> I`
- `TX 10003`: `setEqMode`
- `TX 10016` / `10017`: `setNightMode` / `getNightMode() -> I`
- `TX 10018` / `10019`: `setBassEnhancer` / `getBassEnhancer() -> I`
- `TX 10020` / `10021`: `setSurroundVirtualizer` / `getSurroundVirtualizer() -> I`
- `TX 10022` / `10023`: `setDialogEnhancer` / `getDialogEnhancer() -> I`
- `TX 10028` / `10029`: `setAiSonic` / `getAiSonic() -> I`
- `TX 10033`: `enableSystemCecControl(Z) -> V`

## 6. HDMI- & TV-Eingänge (`tv_input`)

Aus `dumpsys tv_input` auf dem C7K:

| Eingang | Input-ID |
|---|---|
| HDMI 1 | `com.tcl.tvinput/.TvPassThroughService/HW15` |
| HDMI 2 | `com.tcl.tvinput/.TvPassThroughService/HW16` |
| HDMI 3 | `com.tcl.tvinput/.TvPassThroughService/HW17` |
| HDMI 4 | `com.tcl.tvinput/.TvPassThroughService/HW18` |
| Live-TV Tuner | `com.tcl.tvinput/.TunerInputService/HW2` |

Umschalt-Befehl (per Intent):
```bash
am start -a android.intent.action.VIEW -d content://android.media.tv/passthrough/com.tcl.tvinput%2F.TvPassThroughService%2FHW15
```

## 7. Power & Standby

- **Status auslesen:** `dumpsys power | grep mWakefulness` (`Awake` = an, `Asleep`/`Dozing` = Standby).
- **Ausschalten:** `input keyevent 223` (Sleep, hält Netzwerk-Standby aktiv).
- **Einschalten:**
  1. Wake-on-LAN Magic Packet an die MAC-Adresse des TVs senden.
  2. Auf Erreichbarkeit von Port `5555` warten und ggf. Wake/Power-Keyevent senden, falls das Panel nach WoL noch aus bleibt.

## 8. Nächste Schritte im Projekt

1. Enum-Werte für `PictureMode`, `LocalDimming`, `ColorTemperature` etc. sowie `vendor.tcl.audio` & `ITclScreenControl` am C7K auslesen und verifizieren.
2. Wake-on-LAN + Power-Off/On-Zyklus am C7K testen (inkl. MAC-Adresse).
3. Grundgerüst der Home-Assistant-Custom-Integration (`custom_components/teleqontrol/`, `hacs.json`, Config Flow, `DataUpdateCoordinator` auf Basis von `adb-shell`) aufbauen.
