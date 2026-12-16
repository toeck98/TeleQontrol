"""Static checks for integration metadata, constants and the secret guard."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from custom_components.teleqontrol import DOMAIN, const
from custom_components.teleqontrol.api import TCL_MT9653_A14_PROFILE, SettingKind
from custom_components.teleqontrol.api.profiles.mt9653_a14 import (
    COLOR_TEMPERATURES,
    MOTION_CLARITY_MODES,
    PICTURE_MODES,
)

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "teleqontrol"
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_check_secrets() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_secrets", ROOT / "scripts" / "check_secrets.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data = _load_json(INTEGRATION / "manifest.json")
    assert isinstance(data, dict)
    return data


# --- manifest.json -------------------------------------------------------------


def test_manifest_required_fields(manifest: dict[str, Any]) -> None:
    required = {
        "domain",
        "name",
        "codeowners",
        "config_flow",
        "documentation",
        "integration_type",
        "iot_class",
        "issue_tracker",
        "requirements",
        "version",
    }
    assert required <= manifest.keys()
    assert manifest["domain"] == DOMAIN == "teleqontrol"
    assert manifest["name"] == "TeleQontrol"
    assert manifest["codeowners"] == ["@toeck98"]
    assert manifest["integration_type"] == "device"
    assert manifest["iot_class"] == "local_polling"
    assert manifest["config_flow"] is True
    assert any(r.startswith("adb-shell") for r in manifest["requirements"])


def test_manifest_key_order(manifest: dict[str, Any]) -> None:
    keys = list(manifest)
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_manifest_version_is_semver(manifest: dict[str, Any]) -> None:
    assert SEMVER.match(manifest["version"])


def test_versions_in_sync(manifest: dict[str, Any]) -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    release_manifest = _load_json(ROOT / ".github" / ".release-please-manifest.json")
    assert pyproject["project"]["version"] == manifest["version"]
    assert release_manifest["."] == manifest["version"]


def test_hacs_json_in_sync() -> None:
    hacs = _load_json(ROOT / "hacs.json")
    manifest = _load_json(INTEGRATION / "manifest.json")
    assert hacs["name"] == manifest["name"]
    assert hacs["zip_release"] is True
    assert hacs["filename"] == "teleqontrol.zip"
    assert hacs["render_readme"] is True
    assert re.match(r"^\d{4}\.\d+\.\d+$", hacs["homeassistant"])


# --- const.py ------------------------------------------------------------------


def test_constants() -> None:
    assert const.DOMAIN == "teleqontrol"
    assert const.DEFAULT_PORT == 5555
    assert 0 < const.WOL_PORT < 65536
    assert const.WAKE_TIMEOUT_SECONDS > 0
    assert 0 < const.DEFAULT_SCAN_INTERVAL <= const.STANDBY_SCAN_INTERVAL


def test_config_and_option_constants() -> None:
    assert const.DEFAULT_BROADCAST_IP == "255.255.255.255"
    assert (const.MIN_SCAN_INTERVAL, const.MAX_SCAN_INTERVAL) == (5, 300)
    assert const.MIN_SCAN_INTERVAL <= const.DEFAULT_SCAN_INTERVAL <= const.MAX_SCAN_INTERVAL
    assert const.MIN_SCAN_INTERVAL <= const.STANDBY_SCAN_INTERVAL <= const.MAX_SCAN_INTERVAL
    keys = {
        "CONF_MAC": "mac",
        "CONF_BROADCAST_IP": "broadcast_ip",
        "CONF_SCAN_INTERVAL": "scan_interval",
        "CONF_STANDBY_SCAN_INTERVAL": "standby_scan_interval",
        "CONF_INPUT_ALIASES": "input_aliases",
        "CONF_ADB_KEY_PATH": "adb_key_path",
        "CONF_SERIAL": "serial",
        "CONF_MODEL": "model",
        "CONF_CLIENT_TYPE": "client_type",
        "CONF_HARDWARE": "hardware",
        "CONF_ANDROID_VERSION": "android_version",
        "CONF_INPUTS": "inputs",
    }
    for name, value in keys.items():
        assert getattr(const, name) == value, name


def test_platforms_exist_as_modules() -> None:
    assert const.PLATFORMS == (
        "media_player",
        "number",
        "select",
        "sensor",
        "binary_sensor",
        "switch",
        "button",
    )
    for platform in const.PLATFORMS:
        assert (INTEGRATION / f"{platform}.py").is_file(), platform


# --- strings / translations / icons --------------------------------------------

PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _leaves(data: Any, prefix: str = "") -> dict[str, str]:
    """Flatten nested JSON into ``{"a.b.c": "text"}``."""
    if isinstance(data, dict):
        found: dict[str, str] = {}
        for key, value in data.items():
            found.update(_leaves(value, f"{prefix}.{key}" if prefix else key))
        return found
    assert isinstance(data, str), prefix
    return {prefix: data}


@pytest.mark.parametrize("name", ["strings.json", "translations/en.json", "translations/de.json"])
def test_translation_files_valid(name: str) -> None:
    data = _load_json(INTEGRATION / name)
    assert isinstance(data, dict)
    assert data["title"] == "TeleQontrol"
    assert all(text.strip() for text in _leaves(data).values())


@pytest.mark.parametrize("name", ["translations/en.json", "translations/de.json"])
def test_translations_have_exactly_the_keys_of_strings(name: str) -> None:
    strings = _leaves(_load_json(INTEGRATION / "strings.json"))
    translated = _leaves(_load_json(INTEGRATION / name))
    assert translated.keys() == strings.keys()
    for key, text in strings.items():
        assert set(PLACEHOLDER.findall(translated[key])) == set(PLACEHOLDER.findall(text)), key


def test_english_translation_is_a_copy_of_strings() -> None:
    strings = _load_json(INTEGRATION / "strings.json")
    english = _load_json(INTEGRATION / "translations" / "en.json")
    assert english == strings


def test_german_translation_is_really_translated() -> None:
    strings = _leaves(_load_json(INTEGRATION / "strings.json"))
    german = _leaves(_load_json(INTEGRATION / "translations" / "de.json"))
    untranslated = [key for key, text in german.items() if text == strings[key]]
    # Only product names and technical terms may be identical.
    assert set(untranslated) <= {
        "title",
        "config.step.user.data.host",
        "config.step.user.data.port",
        "config.step.user.data.name",
        "config.step.reconfigure.data.host",
        "config.step.reconfigure.data.port",
        "entity.button.wake_on_lan.name",
        "entity.binary_sensor.earc.name",
        "entity.switch.vrr.name",
        "entity.switch.allm.name",
        "entity.select.picture_mode.state.standard",
        "entity.select.picture_mode.state.sport",
        "entity.select.picture_mode.state.pc",
        "entity.select.picture_mode.state.intelligent",
        "entity.select.picture_mode.state.imax",
        "entity.select.picture_mode.state.filmmaker",
        "entity.select.color_temperature.state.standard",
        "entity.select.color_temperature.state.warm",
        "entity.select.color_temperature.state.warm_1",
        "entity.select.color_temperature.state.warm_2",
        "entity.select.color_temperature.state.warm_3",
        "entity.select.color_temperature.state.warm_4",
        "entity.sensor.hdr_mode.state.sdr",
        "entity.sensor.hdr_mode.state.hdr10",
        "entity.sensor.hdr_mode.state.hdr10_plus",
        "entity.sensor.hdr_mode.state.hlg",
        "entity.sensor.hdr_mode.state.hlg18",
        "entity.sensor.hdr_mode.state.dolby_vision",
        "entity.sensor.hdr_mode.state.hdr10_plus_premium",
    }


def test_strings_cover_all_flow_errors_aborts_and_exceptions() -> None:
    config = _load_json(INTEGRATION / "strings.json")["config"]
    errors = {
        "cannot_connect",
        "auth_failed",
        "invalid_host",
        "invalid_mac",
        "invalid_broadcast_ip",
        "unknown",
    }
    aborts = {"already_configured", "wrong_device", "reconfigure_successful"}
    assert errors <= config["error"].keys()
    assert aborts <= config["abort"].keys()
    assert config["step"].keys() == {"user", "authorize", "reconfigure"}
    options = _load_json(INTEGRATION / "strings.json")["options"]
    assert options["step"].keys() == {"init"}
    assert "invalid_broadcast_ip" in options["error"]


def test_every_translation_key_used_in_code_exists() -> None:
    strings = _load_json(INTEGRATION / "strings.json")
    exceptions = set(strings["exceptions"])
    entities = {key for platform in strings["entity"].values() for key in platform}
    used: set[str] = set()
    for source in INTEGRATION.glob("*.py"):
        used |= set(re.findall(r'translation_key\s*=\s*"(\w+)"', source.read_text("utf-8")))
    # Setting-driven entities take their translation key from the profile setting key
    # (number/select), from ``const.SWITCH_TRANSLATION_KEYS`` (switches) or from
    # ``const.BINARY_SENSOR_TRANSLATION_KEYS`` (binary sensors).
    used |= {
        spec.key
        for spec in TCL_MT9653_A14_PROFILE.verified_settings()
        if spec.setter_tx is not None and spec.kind is not SettingKind.BOOL
    }
    used |= set(const.SWITCH_TRANSLATION_KEYS.values())
    used |= set(const.BINARY_SENSOR_TRANSLATION_KEYS.values())
    assert used, "the scan must find the translation keys"
    assert used <= exceptions | entities, used - (exceptions | entities)
    assert exceptions <= used, "unused exception translations"
    assert entities <= used, "unused entity translations"


def test_icons_match_the_entity_translations() -> None:
    strings = _load_json(INTEGRATION / "strings.json")
    icons = _load_json(INTEGRATION / "icons.json")
    assert set(icons) == {"entity"}
    assert icons["entity"].keys() == strings["entity"].keys()
    for platform, entities in icons["entity"].items():
        assert entities.keys() == strings["entity"][platform].keys(), platform
        for key, icon in entities.items():
            assert re.fullmatch(r"mdi:[a-z0-9-]+", icon["default"]), (platform, key)


# --- services.yaml -------------------------------------------------------------

SERVICES_YAML = INTEGRATION / "services.yaml"
EXPECTED_SERVICES = {
    "send_keyevent": {"device_id", "entry_id", "keycode"},
    "apply_picture_preset": {
        "device_id",
        "entry_id",
        "backlight",
        "picture_mode",
        "brightness",
        "contrast",
        "sharpness",
        "color_temperature",
        "motion_clarity",
    },
}


def _scan_services_yaml() -> dict[str, list[str]]:
    """Return ``{service: [field, ...]}`` without a YAML parser (strict, 2-space layout)."""
    found: dict[str, list[str]] = {}
    service: str | None = None
    in_fields = False
    for raw in SERVICES_YAML.read_text("utf-8").splitlines():
        assert "\t" not in raw, "tabs are not allowed in YAML"
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            match = re.fullmatch(r"([a-z0-9_]+):", raw)
            assert match, f"unexpected top-level line: {raw!r}"
            service = match.group(1)
            found[service] = []
            in_fields = False
        elif indent == 2:
            in_fields = raw.strip() == "fields:"
        elif indent == 4 and in_fields and service is not None:
            match = re.fullmatch(r" {4}([a-z0-9_]+):", raw)
            assert match, f"unexpected field line: {raw!r}"
            found[service].append(match.group(1))
    return found


def test_services_yaml_declares_the_documented_actions() -> None:
    scanned = _scan_services_yaml()
    assert {name: set(fields) for name, fields in scanned.items()} == EXPECTED_SERVICES
    for name, fields in scanned.items():
        assert len(fields) == len(set(fields)), f"duplicate field in {name}"


def test_services_yaml_is_valid_yaml_with_hassfest_structure() -> None:
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(SERVICES_YAML.read_text("utf-8"))
    assert data.keys() == EXPECTED_SERVICES.keys()
    for name, service in data.items():
        assert set(service) == {"fields"}, name
        assert service["fields"].keys() == EXPECTED_SERVICES[name], name
        for field, definition in service["fields"].items():
            assert isinstance(definition["required"], bool), (name, field)
            (selector_type, selector), *rest = definition["selector"].items()
            assert not rest, (name, field)
            assert selector_type in {"number", "select", "config_entry", "device"}, (name, field)
            if selector_type == "number":
                assert selector["min"] <= selector["max"], (name, field)
            if selector_type == "select":
                assert all(isinstance(option, str) for option in selector["options"])
            if selector_type == "config_entry":
                assert selector == {"integration": DOMAIN}
            if selector_type == "device":
                assert selector == {"integration": DOMAIN, "multiple": True}
    assert data["send_keyevent"]["fields"]["keycode"]["required"] is True
    assert not any(f["required"] for f in data["apply_picture_preset"]["fields"].values())


def test_services_yaml_matches_strings_and_translations() -> None:
    scanned = _scan_services_yaml()
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        translated = _load_json(INTEGRATION / name)["services"]
        assert translated.keys() == scanned.keys(), name
        for service, fields in scanned.items():
            entry = translated[service]
            assert entry["name"].strip()
            assert entry["description"].strip()
            assert entry["fields"].keys() == set(fields), (name, service)
            for text in entry["fields"].values():
                assert text["name"].strip()
                assert text["description"].strip()


def test_service_options_match_the_profile_enums() -> None:
    yaml = pytest.importorskip("yaml")
    fields = yaml.safe_load(SERVICES_YAML.read_text("utf-8"))["apply_picture_preset"]["fields"]
    expected = {
        "picture_mode": list(PICTURE_MODES.values()),
        "color_temperature": list(COLOR_TEMPERATURES.values()),
        "motion_clarity": list(MOTION_CLARITY_MODES.values()),
    }
    for field, options in expected.items():
        assert fields[field]["selector"]["select"]["options"] == options, field


def test_service_translation_keys_exist_for_every_raised_exception() -> None:
    """Every ``translation_key`` raised by services.py is defined as an exception."""
    exceptions = set(_load_json(INTEGRATION / "strings.json")["exceptions"])
    source = (INTEGRATION / "services.py").read_text("utf-8")
    used = set(re.findall(r'translation_key="(\w+)"', source))
    assert used == {
        "unknown_target",
        "no_loaded_tv",
        "invalid_keycode",
        "empty_preset",
        "unsupported_setting",
        "invalid_setting_value",
    }
    assert used <= exceptions


# --- the protocol core must stay free of Home Assistant ------------------------


def _is_homeassistant(module: str | None) -> bool:
    return (module or "").split(".")[0] == "homeassistant"


def _homeassistant_imports(nodes: Iterable[ast.AST]) -> list[str]:
    found: list[str] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if _is_homeassistant(alias.name)]
        elif isinstance(node, ast.ImportFrom) and _is_homeassistant(node.module):
            found.append(node.module or "")
    return found


def test_api_package_never_imports_homeassistant() -> None:
    sources = sorted((INTEGRATION / "api").rglob("*.py"))
    assert sources
    for source in sources:
        tree = ast.parse(source.read_text("utf-8"))
        assert _homeassistant_imports(ast.walk(tree)) == [], source.name


@pytest.mark.parametrize("module", ["__init__", "const", "identity", "adb_keys"])
def test_light_modules_do_not_import_homeassistant_at_import_time(module: str) -> None:
    """These modules are imported by the CLI/probe: only ``TYPE_CHECKING`` imports allowed."""
    tree = ast.parse((INTEGRATION / f"{module}.py").read_text("utf-8"))
    assert _homeassistant_imports(tree.body) == [], module


# --- scripts/check_secrets.py --------------------------------------------------


def test_check_secrets_flags_private_ips() -> None:
    cs = _load_check_secrets()
    samples = [
        ".".join(["192", "168", "1", "10"]),
        ".".join(["10", "0", "0", "5"]),
        ".".join(["172", "16", "4", "2"]),
        ".".join(["172", "31", "255", "1"]),
    ]
    for ip in samples:
        found = cs.scan_text(f"host = {ip}\n", "x")
        assert [f.kind for f in found] == ["private LAN IP"], ip


def test_check_secrets_allows_public_and_test_ips() -> None:
    cs = _load_check_secrets()
    allowed = [
        ".".join(["192", "0", "2", "1"]),
        ".".join(["198", "51", "100", "7"]),
        ".".join(["203", "0", "113", "9"]),
        ".".join(["172", "32", "0", "1"]),
        ".".join(["8", "8", "8", "8"]),
        "version 1.2.3.4",
        "110.1.2.3",
    ]
    for text in allowed:
        assert cs.scan_text(text, "x") == [], text


def test_check_secrets_flags_private_key_and_mac() -> None:
    cs = _load_check_secrets()
    header = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
    assert [f.kind for f in cs.scan_text(header, "x")] == ["private key"]
    mac = ":".join(["12", "34", "56", "78", "9a", "bc"])
    assert [f.kind for f in cs.scan_text(f"mac={mac}", "x")] == ["MAC address"]
    assert cs.scan_text("mac=" + ":".join(["00"] * 6), "x") == []


def test_check_secrets_allow_marker() -> None:
    cs = _load_check_secrets()
    ip = ".".join(["10", "1", "2", "3"])
    assert cs.scan_text(f"{ip}  # secrets-ok", "x") == []


def test_check_secrets_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cs = _load_check_secrets()
    clean = tmp_path / "clean.txt"
    clean.write_text("nothing here\n", encoding="utf-8")
    dirty = tmp_path / "dirty.txt"
    dirty.write_text("ip=" + ".".join(["192", "168", "0", "1"]) + "\n", encoding="utf-8")
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\xff\xfe\x00\x01")

    assert cs.main([str(clean), str(binary)]) == 0
    assert cs.main([str(dirty)]) == 1
    out = capsys.readouterr().out
    assert "private LAN IP" in out
    assert "192" not in out.split("dirty.txt", 1)[1]  # matched value is never echoed


def test_repository_is_clean() -> None:
    """The repository itself must not contain private IPs, MACs or keys."""
    cs = _load_check_secrets()
    assert cs.main([]) == 0
