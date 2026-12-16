# Entwicklung

## Lokales Setup

Python ≥ 3.12 (CI: 3.13, lokal getestet mit 3.14).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

| Zweck | Befehl |
|---|---|
| Lint | `ruff check .` |
| Format prüfen / anwenden | `ruff format --check .` / `ruff format .` |
| Typprüfung (strict) | `mypy custom_components/teleqontrol` |
| Tests + Coverage (≥ 85 %) | `pytest --cov=custom_components.teleqontrol --cov-report=term-missing --cov-fail-under=85` |
| PII-/Secret-Guard | `python scripts/check_secrets.py` |
| Workflow-Lint | `actionlint` |

`scripts/check_secrets.py` prüft getrackte (und neue, nicht ignorierte) Dateien auf private Schlüssel,
private LAN-IPs (10/8, 172.16/12, 192.168/16) und MAC-Adressen. Für Beispiele in Doku und Tests
immer die RFC-5737-Adressen (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`) und Platzhalter-MACs verwenden.
Muss eine Zeile ein Muster bewusst enthalten, kann sie mit dem Marker `secrets-ok` ausgenommen werden.

## Architekturprinzipien (Multi-TV)

- **Ein Config Entry = ein TV.** Kein modulweiter oder globaler Zustand; ADB-Verbindung, Coordinator
  und Caches liegen pro Entry (`entry.runtime_data`).
- **Eindeutige IDs:** Entities und Devices werden über eine stabile, TV-bezogene ID identifiziert
  (nicht über die IP, die sich ändern kann).
- **Isolierte Fehler:** Ein nicht erreichbarer TV darf andere Einträge nicht blockieren; Timeouts und
  Reconnects sind pro Verbindung gekapselt.
- **Transport:** `adb-shell` direkt (Port `5555`), kein ADB-Daemon. Power-On = Wake-on-LAN + ADB-Wake.
- **Systemservices:** Binder-Transaktionen laut [c7k-api-reference.md](c7k-api-reference.md) statt Tasten-Makros.
- **Keine Secrets im Repo:** ADB-Keys, IPs und MACs liegen ausschließlich in der HA-Konfiguration.

## Protokoll-Core & Probe-CLI

`custom_components/teleqontrol/api/` ist der Home-Assistant-unabhängige Protokoll-Core (keine
`homeassistant.*`-Imports; `adb_shell` wird erst beim ersten Verbindungsaufbau importiert). Jede
`TclTvClient`-/`AdbTransport`-Instanz hält eigenen Zustand, eigenes Lock und eigenes `DeviceProfile`.
Neue Modelle werden als `DeviceProfile` unter `api/profiles/` ergänzt; Einstellungen bleiben
`verified=False` (Schreibzugriffe blockiert), bis sie am echten Gerät bestätigt sind.

`scripts/c7k_probe.py` ist ein reines Lese-Diagnosetool (Extra `adb` nötig: `pip install -e ".[adb]"`):

```bash
python scripts/c7k_probe.py --host 192.0.2.10 identify   # Identität, Inputs, gewähltes Profil
python scripts/c7k_probe.py --host 192.0.2.10 snapshot   # alle Getter: Parcel-Rohwerte + int32
python scripts/c7k_probe.py --host 192.0.2.10 diff       # Einstellung am TV ändern, Enter, Delta
```

Der ADB-Schlüssel wird beim ersten Start unter `~/.config/teleqontrol/adbkey` erzeugt
(überschreibbar mit `--adb-key`); beim ersten Verbindungsaufbau am TV den Schlüssel bestätigen.
Die Ausgabe kann Seriennummer und MAC enthalten und sollte vor dem Teilen geschwärzt werden.

## Home-Assistant-Integration (Phase 3)

Ein Config Entry = ein TV. Jeder Entry besitzt seinen eigenen `TclTvClient` und
`TeleQontrolCoordinator` auf `entry.runtime_data` (`TeleQontrolRuntimeData`); in `hass.data` liegt
nichts. Nur der ADB-Schlüssel ist gemeinsam: `<ha_config>/.storage/teleqontrol/adbkey`
(`adb_keys.py`, per Executor erzeugt, Rechte `0600`, pro Entry über `CONF_ADB_KEY_PATH` überschreibbar).

| Modul | Aufgabe |
|---|---|
| `config_flow.py` | `user` → (`authorize`) → Entry; `reconfigure` (Host/Port/MAC/Broadcast); Options-Flow (Intervalle, Broadcast, Eingangs-Aliase) |
| `coordinator.py` | adaptives Polling (`scan_interval` an/waking, `standby_scan_interval` Standby/aus), optimistisches Waking-Fenster, Log-Once bei nicht erreichbarem TV, Steuerungsmethoden |
| `entity.py` | Basis-Entity mit vollständiger `DeviceInfo` (Identifier = `unique_id`, MAC als Connection) |
| `media_player.py`, `number.py`, `select.py`, `button.py` | Plattformen |
| `identity.py` | `DeviceIdentity` ↔ `entry.data` (Fallback beim HA-Start, wenn der TV im Deep Standby ist) |

`custom_components/teleqontrol/__init__.py` importiert Home Assistant auf Modulebene nur für Typen,
damit der Protokoll-Core (`api/`, `scripts/c7k_probe.py`) ohne Home Assistant importierbar bleibt;
`tests/test_manifest.py` prüft das per AST.

### Diagnostics und Domain-Actions (Phase 5)

| Modul | Aufgabe |
|---|---|
| `diagnostics.py` | `async_get_config_entry_diagnostics`: Entry, Profil (verifizierte/unverifizierte Settings), State, Eingänge; schwärzt `host`, `mac`, `serial`, `adb_key_path`, `unique_id` per `async_redact_data` |
| `services.py` / `services.yaml` | Actions `send_keyevent` und `apply_picture_preset`; Ziele `device_id` (Device Registry → Config Entries) und/oder `entry_id`, ohne Ziel alle geladenen TVs |

Die Actions gehören zur Domain, nicht zu einem Entry: `async_setup_entry` registriert sie idempotent,
`async_unload_entry` meldet sie nur ab, wenn kein weiterer TeleQontrol-Entry geladen ist (Entladen von TV 1
darf TV 2 nicht die Actions nehmen). `apply_picture_preset` validiert alle Ziel-TVs gegen ihr `DeviceProfile`,
bevor geschrieben wird, und löst pro TV genau einen Refresh aus (`coordinator.async_apply_settings`).
Neue Action-Felder müssen in `services.yaml`, `strings.json` und beiden `translations/*.json` stehen
(`tests/test_manifest.py` prüft das). `services.yaml` wird mit PyYAML (Dev-Extra) zusätzlich strukturell geprüft.

### Tests ohne Home Assistant

`tests/ha/ha_stub.py` stellt leichtgewichtige HA-Stubs bereit (Config Entries samt Setup/Reload,
Flow-Manager, `DataUpdateCoordinator`, Entity-Basisklassen); `tests/ha/conftest.py` installiert sie
nur für `tests/ha`. `tests/ha/fake_tv.py` simuliert mehrere TVs hinter einem Fake-ADB-Transport, sodass
der echte `TclTvClient` samt Parsing durchläuft. Benötigt wird nur `voluptuous` (Dev-Extra).
`mypy` kennt `homeassistant.*` nicht (`ignore_missing_imports`); die Plattform-Module erlauben deshalb
`disallow_subclassing_any = false`.

## GitHub-Repository-Einstellungen (Checkliste)

- [ ] **Description** gesetzt (z. B. „Home Assistant integration for TCL Google TV via ADB & Wake-on-LAN“)
- [ ] **Topics:** `home-assistant`, `hacs`, `hacs-integration`, `tcl`, `google-tv`, `adb`, `wake-on-lan`
- [ ] Repository **public** (Voraussetzung für HACS)
- [ ] **Merge-Strategie:** nur *Squash merge* (Titel = PR-Titel, damit Conventional Commits greifen); Merge-Commit und Rebase deaktiviert; „Automatically delete head branches“ aktiv
- [ ] **Settings → Actions → General → Workflow permissions:** „Allow GitHub Actions to create and approve pull requests“ aktivieren (nötig für release-please)
- [ ] **Branch Ruleset für `main`:** Pull Request erforderlich, Force-Push und Löschen verbieten, erforderliche Status-Checks:
  `Lint & Typecheck`, `Unit & HA Integration Tests`, `Validate with hassfest`, `Validate with HACS`
- [ ] Dependabot-Updates und Security-Alerts aktiv

## Conventional Commits & release-please

Commits (bzw. Squash-Titel) folgen [Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `docs:`, `chore:`, `ci:`, `refactor:`, `test:`; Breaking Changes mit `!` oder `BREAKING CHANGE:`.
Solange die Version `< 1.0.0` ist, erhöht `feat` die Minor- und `fix` die Patch-Version
(`bump-minor-pre-major`, `bump-patch-for-minor-pre-major`).

Bei jedem Push auf `main` pflegt `release-please` einen Release-PR (Changelog + Versionssprung in
`custom_components/teleqontrol/manifest.json` und `pyproject.toml`, Stand in `.github/.release-please-manifest.json`).
Beim Merge dieses PRs entstehen Tag und GitHub-Release.

## HACS-Update-Flow

1. Release-PR mergen → Tag `vX.Y.Z` + GitHub-Release.
2. Der Job *Publish HACS Release Zip* baut `teleqontrol.zip` (Inhalt von `custom_components/teleqontrol/`
   direkt im Zip-Root, wie für `zip_release: true` erforderlich) und `SHA256SUMS.txt` und hängt beide ans Release.
3. HACS erkennt das neue Release und bietet es den Nutzern als Update an; installiert wird das Zip-Asset
   `teleqontrol.zip`.
