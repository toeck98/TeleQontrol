# TCL C7K – Verifizierte ADB- & Systemservice-Referenz

Diese Referenz fasst alle Erkenntnisse aus der initialen Analyse eines **TCL C7K** (EU-Modell) zusammen.

## 1. Geräte- & Plattformdaten

| Eigenschaft | Wert |
|---|---|
| Modell / Device | `C7K` (`ro.product.productName`) / `G08` |
| Client-Typ | `TCL-EU-MT9653-S1` |
| SoC / Hardware | `mt5896` (MediaTek Pentonic 700 / MT9653) |
| OS | Android 14 (Google TV) |
| ADB-Port | `5555` (statisch) |

### Identifikation per `getprop` (Phase 2, live verifiziert)

| Property | Inhalt auf dem C7K |
|---|---|
| `ro.product.clientType` | `TCL-EU-MT9653-S1` (bevorzugte Quelle für den Client-Typ) |
| `ro.boot.client_type` | `TCL-EU-MT9653-S1` (Fallback) |
| `ro.product.productName` | `C7K` (bevorzugt als Modellname) |
| `ro.product.model` | nur generisch `Smart TV Pro` (Fallback) |

`async_identify` fragt die Client-Type-Props in der Reihenfolge `ro.product.clientType`,
`ro.boot.client_type`, `persist.sys.client_type`, `ro.tcl.client_type` ab und nimmt den ersten
nicht-leeren Wert.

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

### Phase 2: live verifiziert & Enum-Tabellen (aus `com.tcl.tv.display.jar` `<clinit>`)

**Setter-Layout der Bildeinstellungen:** `set<X>(applyType, <0>, value, actType)` →
`service call tcl_tv_display <TX> i32 0 i32 0 i32 <VALUE> i32 2` (Backlight: `setBacklight(I, I, I)` →
`i32 0 i32 <VALUE> i32 2`). Getter wie `getBrightness(I)` brauchen ein `i32 0`
(`service call tcl_tv_display 30 i32 0`); ohne dieses Argument kommt ein leerer Parcel.

`EnApplyType`:

| Wert | Name |
|---|---|
| 0 | `EN_APPLY_CURRENT` |
| 1 | `EN_APPLY_ALL_PICMODE` |

`EnTclActType`:

| Wert | Name | Bedeutung |
|---|---|---|
| 0 | `EN_TCL_ACT_EXEC` | nur anwenden |
| 1 | `EN_TCL_ACT_SAVE` | nur speichern |
| 2 | `EN_TCL_ACT_EXEC_SAVE` | sofort anwenden **und** persistieren (von uns verwendet) |

Backlight wurde live mit Suffix `0` verifiziert; das Profil verwendet jetzt wie alle verifizierten
Setter Suffix `2` (`EXEC_SAVE`, Setter-Signatur aus `ITvPqManager`).

Live gelesene Getter: Brightness `50`, Contrast `100`, Sharpness `10` (je `getX(i32 0)`),
`getPictureMode` `21`, `getLocalDimming` `1`, `getDynamicContrast(i32 0)` und
`getLedMotionClarity(i32 0)` je `0`, `getEarcStatus` `0`.

`HdrMode` (TX 172, nur lesen – es gibt keinen nutzbaren Setter; `173` war eine Fehlextraktion):

| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| `sdr` | `hdr10` | `hdr10_plus` | `hlg` | `hlg18` | `dolby_vision` | `hdr10_plus_premium` | `unknown` |

`ColorTemperature` (TX 54/53, Getter `i32 0`, Setter `i32 0 i32 0 i32 <V> i32 2`):

| Wert | Name | Wert | Name | Wert | Name |
|---|---|---|---|---|---|
| 0 | `cool` | 5 | `cool_1` | 10 | `warm_2` |
| 1 | `standard` | 6 | `cool_2` | 11 | `warm_3` |
| 2 | `warm` | 7 | `cool_3` | 12 | `warm_4` |
| 3 | `personal` | 8 | `cool_4` | | |
| 4 | `custom_1` | 9 | `warm_1` | | |

`MotionClarity` (TX 77/76, Getter `i32 0`, Setter `i32 0 i32 0 i32 <V> i32 2`):

| 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| `off` | `low` | `mid` | `high` | `custom` | `24p_film` |

`PictureMode` (TX 27, `getPictureMode() -> I`) – **Getter-Enum-Map live am C7K verifiziert**
(HDR10-Inhalt; die verfügbaren Presets hängen vom aktiven HDR-Format ab):

| 16 | 17 | 19 | 20 | 21 | 24 | 26 | 27 | 29 |
|---|---|---|---|---|---|---|---|---|
| `standard` | `dynamic` | `movie` | `sport` | `game` | `pc` | `intelligent` | `imax` | `filmmaker` |

**Setter (live verifiziert, TX 26, `setPictureMode(I, I, I, I) -> Z`):**
```bash
service call tcl_tv_display 26 i32 0 i32 <MODE> i32 2 i32 2
# Live verifiziert: 19 -> 19, 21 -> 21
```
Layout: `applyType (EN_APPLY_CURRENT = 0)`, `Mode-ID`, `EnPicModeField (EN_PIC_MODE_FIELD_NORMAL = 2)`,
`actType (EN_TCL_ACT_EXEC_SAVE = 2)`. Im Profil: `setter_tx=26`, `setter_prefix_args=(0,)`,
`setter_suffix_args=(2, 2)`. In HA erscheint `picture_mode` deshalb als Select (nicht mehr als Sensor).

`VrrMode` (TX 125 / Setter TX 124) und `AllmMode` (TX 127 / Setter TX 126) (`getX(I) -> I`,
`setX(I, I, I) -> Z`): Getter beim Umschalten des GameMode live als echte 0/1-Booleans verifiziert;
**Setter live verifiziert** (1 → 0 → 1):
```bash
service call tcl_tv_display 124 i32 0 i32 <0|1> i32 2   # VRR
service call tcl_tv_display 126 i32 0 i32 <0|1> i32 2   # ALLM
```
Im Profil `verified=True`, `setter_prefix_args=(0,)`, `setter_suffix_args=(2,)`; in HA sind es Switches.

`LocalDimming` (TX 97, `getLocalDimming() -> I`): beim Wechsel des Bildmodus wurde live ein
Wechsel zwischen den Werten **1** und **3** beobachtet – `1` bei *Spiel*/*PC*, `3` bei
*Kino*/*Filmmaker*/*Standard*. Eine Namenszuordnung der Werte steht noch aus, daher gibt es
noch keine Enum-Map; der Setter (TX 96) ist unverifiziert.

Noch **nicht** verifiziert: der Setter von `local_dimming` (TX 96) sowie die Namen der
`local_dimming`-Werte.

**VRR-Refresh-Rate (`TX 147`, `getVrrRefreshRate() -> F`):** liefert die Bitfolge eines float32.
```bash
service call tcl_tv_display 147
# Result: Parcel(00000000 42f00000) -> 0x42f00000 = 120.0 Hz
```
Geparst mit `parse_parcel_float32` (`struct.unpack('<f', struct.pack('<I', word))`).

### Extrahierte Transaktionen & Methodensignaturen (Stand Phase 1; siehe oben für den verifizierten Teil)

| Einstellung | Getter TX | Setter TX | Setter-Signatur |
|---|---|---|---|
| Picture Mode | `27` (`getPictureMode() -> I`, Enum-Map live verifiziert) | `26` | `setPictureMode(I, I, I, I) -> Z` |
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
| HDR Mode | `172` (verifiziert, read-only) | – | – |
| VRR Refresh Rate | `147` (`getVrrRefreshRate() -> F`, verifiziert) | – | – |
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

Live verifiziert: `getEarcStatus` (`TX 10001`) liefert `0` (read-only, im Profil `verified=True`).
`getNightMode`, `getBassEnhancer` und `getDialogEnhancer` liefern `-1`, solange keine
CEC-/eARC-Soundbar verbunden ist; sie bleiben daher `verified=False`, bis sie mit Soundbar getestet sind.

## 6. HDMI- & TV-Eingänge (`tv_input`)

Aus `dumpsys tv_input` auf dem C7K:

| Eingang | Input-ID |
|---|---|
| HDMI 1 | `com.tcl.tvinput/.TvPassThroughService/HW15` |
| HDMI 2 | `com.tcl.tvinput/.TvPassThroughService/HW16` |
| HDMI 3 | `com.tcl.tvinput/.TvPassThroughService/HW17` |
| HDMI 4 | `com.tcl.tvinput/.TvPassThroughService/HW18` |
| Live-TV Tuner | `com.tcl.tvinput/.TunerInputService/HW2` |

### Aktiver Eingang (Phase 2, live verifiziert)

`dumpsys tv_input` enthält die Zeile `mainSessionToken: android.os.Binder@<hex>` (oder `null`, wenn
keine Session läuft) sowie unter `sessionStateMap:` Einträge aus `inputId: <id>` und
`sessionToken: android.os.Binder@<hex>`. Der aktive Eingang ist der `inputId`-Eintrag, dessen
`sessionToken` dem `mainSessionToken` entspricht, z. B. `com.tcl.tvinput/.TvPassThroughService/HW16`
(= HDMI 2). Bei `null` oder ohne Treffer ist `TclTvState.active_input` `None`.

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

## 8. Lautstärke & Mute (Phase 2, live verifiziert)

`dumpsys audio` enthält im Abschnitt `- STREAM_MUSIC:` u. a. `Muted: false`, `Min: 0`, `Max: 100` und
`streamVolume:20`. Der Poll liest nur diesen Block (`grep -A40 -m1 -e '- STREAM_MUSIC:'`) und füllt
`TclTvState.volume` / `is_muted` (nur im Zustand *Awake*).

| Aktion | Befehl |
|---|---|
| Lautstärke setzen (0..100) | `cmd media_session volume --stream 3 --set <LEVEL>` |
| Stumm / Ton an | `cmd media_session volume --stream 3 --adj mute` / `--adj unmute` |
| Mute umschalten | `input keyevent 164` (`KEYCODE_VOLUME_MUTE`) |

Client-API: `async_set_volume(level)`, `async_set_mute(muted)`, `async_mute_toggle()`.

## 9. Nächste Schritte im Projekt

1. Schreibtest für `PictureMode` (TX 26), Namen der `LocalDimming`-Werte (`1`/`3` beobachtet), Soundbar-Getter mit
   verbundener Soundbar prüfen sowie `vendor.tcl.audio` & `ITclScreenControl` am C7K auslesen und verifizieren.
2. Wake-on-LAN + Power-Off/On-Zyklus am C7K testen (inkl. MAC-Adresse).
3. Grundgerüst der Home-Assistant-Custom-Integration (`custom_components/teleqontrol/`, `hacs.json`, Config Flow, `DataUpdateCoordinator` auf Basis von `adb-shell`) aufbauen.
