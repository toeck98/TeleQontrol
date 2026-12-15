## Beschreibung

<!-- Was ändert dieser PR und warum? -->

## Art der Änderung

- [ ] Bugfix
- [ ] Neues Feature
- [ ] Neues TV-Modell / neue Firmware
- [ ] Refactoring / Doku / CI

## Checkliste

- [ ] Multi-TV-Isolierung geprüft (kein globaler Zustand, alles pro Config Entry)
- [ ] Keine LAN-IPs, MAC-Adressen oder Keys enthalten (`python scripts/check_secrets.py`)
- [ ] Tests aktualisiert/ergänzt (`pytest`, Coverage ≥ 85 %)
- [ ] Übersetzungen aktuell (`strings.json`, `translations/en.json`, `translations/de.json`)
- [ ] `ruff check .`, `ruff format --check .` und `mypy custom_components/teleqontrol` laufen grün
- [ ] Commit-Messages folgen Conventional Commits
