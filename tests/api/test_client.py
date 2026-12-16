"""Tests for ``TclTvClient`` including multi-TV isolation."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

import pytest

import custom_components.teleqontrol.api.client as client_module
from custom_components.teleqontrol.api import (
    GENERIC_ANDROID_TV_PROFILE,
    TCL_MT9653_A14_PROFILE,
    AdbTransport,
    BinderTransactionError,
    DeviceProfile,
    PowerState,
    SettingKind,
    SettingSpec,
    TclTvClient,
    TeleQontrolError,
    TvAuthError,
    UnsupportedFeatureError,
)
from tests.api.fakes import FakeTransport

MAC = "02:00:00:00:00:01"  # secrets-ok
MAC_WLAN = "02:00:00:00:00:02"  # secrets-ok
ZERO_MAC = "00:00:00:00:00:00"
HOST_A = "192.0.2.10"
HOST_B = "192.0.2.11"
WAKE_CMD = "dumpsys power | grep -m1 mWakefulness="
HDMI1 = "com.tcl.tvinput/.TvPassThroughService/HW15"
TUNER = "com.tcl.tvinput/.TunerInputService/HW2"


def parcel(value: int) -> str:
    return f"Result: Parcel(00000000 {value & 0xFFFFFFFF:08x}   '........')"


def poll_output(wakefulness: str, backlight: int | None = None) -> str:
    text = f"@@TQ:wake@@\nmWakefulness={wakefulness}\n"
    if backlight is not None:
        text += f"@@TQ:set_backlight@@\n{parcel(backlight)}\n"
    return text


TV_INPUT_DUMP = """\
TvInputManagerService
  mainSessionToken: android.os.Binder@a1b2c3
  sessionStateMap:
    inputId: com.tcl.tvinput/.TvPassThroughService/HW15
    sessionToken: android.os.Binder@0f0f0f
    inputId: com.tcl.tvinput/.TvPassThroughService/HW16
    sessionToken: android.os.Binder@a1b2c3
"""

AUDIO_DUMP = """\
- STREAM_MUSIC:
   Muted: false
   Muted Internally: false
   Min: 0
   Max: 100
   streamVolume:20
   Current: 2 (speaker): 20
- STREAM_ALARM:
   Muted: true
   streamVolume:7
"""


def interface(name: str, mac: str, *, up: bool) -> str:
    flags = "UP,LOWER_UP" if up else "UP"
    state = "UP" if up else "DOWN"
    return (
        f"2: {name}: <BROADCAST,MULTICAST,{flags}> mtu 1500 qdisc mq state {state} qlen 1000\n"
        f"    link/ether {mac} brd ff:ff:ff:ff:ff:ff\n"
    )


INPUTS_DUMP = """\
User Ids (size: 1)
  inputMap:
    TvInputInfo{id=com.tcl.tvinput/.TvPassThroughService/HW16, type=1007}
    TvInputInfo{id=com.tcl.tvinput/.TvPassThroughService/HW15, type=1007}
    TvInputInfo{id=com.tcl.tvinput/.TunerInputService/HW2, type=0}
    TvInputInfo{id=com.tcl.tvinput/.TvPassThroughService/HW20, type=1007}
    TvInputInfo{id=com.tcl.tvinput/.TvPassThroughService/HW15, type=1007}
    TvInputInfo{id=com.other.app/.OtherTuner/HW7, type=0}
"""


def identify_output(
    *,
    client_type: str = "TCL-EU-MT9653-S1",
    client_type_ro: str = "",
    client_type_product: str = "",
    client_type_boot: str = "",
    product_name: str = "",
    hardware: str = "mt5896",
    release: str = "14",
    eth0: str = "",
    wlan0: str = "",
    inputs: str = "",
) -> str:
    return (
        "@@TQ:serial@@\nSN-TEST-1\n"
        "@@TQ:model@@\nSmart TV Pro\n"
        f"@@TQ:product_name@@\n{product_name}\n"
        f"@@TQ:release@@\n{release}\n"
        f"@@TQ:hardware@@\n{hardware}\n"
        f"@@TQ:client_type_product@@\n{client_type_product}\n"
        f"@@TQ:client_type_boot@@\n{client_type_boot}\n"
        f"@@TQ:client_type@@\n{client_type}\n"
        f"@@TQ:client_type_ro@@\n{client_type_ro}\n"
        f"@@TQ:eth0@@\n{eth0}\n"
        f"@@TQ:wlan0@@\n{wlan0}\n"
        f"@@TQ:inputs@@\n{inputs}\n"
    )


def handler_for(responses: dict[str, str]) -> Callable[[str], str]:
    """Answer commands containing one of the given substrings."""

    def handler(command: str) -> str:
        for needle, output in responses.items():
            if needle in command:
                return output
        return ""

    return handler


def make_client(
    transport: FakeTransport,
    *,
    profile: DeviceProfile | None = TCL_MT9653_A14_PROFILE,
    mac: str | None = None,
    host: str = HOST_A,
) -> TclTvClient:
    return TclTvClient(host, mac=mac, transport=transport, profile=profile)


# ------------------------------------------------------------- construction


def test_default_transport_is_adb_transport() -> None:
    client = TclTvClient(HOST_A, mac=MAC.lower(), adb_key_path="/nonexistent/adbkey")
    assert isinstance(client._transport, AdbTransport)
    assert client.host == HOST_A
    assert client.port == 5555
    assert client.mac == MAC
    assert client.profile is GENERIC_ANDROID_TV_PROFILE
    assert client.identity is None
    assert client.is_connected is False


def test_invalid_mac_is_rejected() -> None:
    with pytest.raises(ValueError, match="invalid MAC"):
        TclTvClient(HOST_A, mac="zz")


async def test_context_manager_connects_and_closes() -> None:
    transport = FakeTransport()
    async with make_client(transport) as client:
        assert client.is_connected
        assert transport.connect_calls == 1
    assert transport.close_calls == 1
    assert not transport.connected


def test_split_sections_handles_crlf() -> None:
    assert client_module._split_sections("@@TQ:a@@\r\nx\r\n@@TQ:b@@\r\n") == {"a": "x", "b": ""}


# --------------------------------------------------------------------- poll


async def test_poll_awake_reads_backlight_in_single_shell_call() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": poll_output("Awake", 20)}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.ON
    assert state.is_reachable is True
    assert state.wakefulness == "Awake"
    assert state.backlight == 20
    assert state.settings == {"backlight": 20}
    assert len(transport.commands) == 1
    command = transport.commands[0]
    assert "service call tcl_tv_display 101" in command
    assert "service call tcl_tv_display 100" not in command
    assert "mWakefulness=" in command


async def test_poll_only_runs_getters_when_awake() -> None:
    transport = FakeTransport()
    await make_client(transport).async_poll_state()
    command = transport.commands[0]
    assert command.index('case "$W" in *Awake*|*Dreaming*)') < command.index("service call")
    assert command.endswith(";; esac")


async def test_poll_only_includes_verified_getters() -> None:
    transport = FakeTransport()
    await make_client(transport).async_poll_state()
    command = transport.commands[0]
    for tx in ("101", "30", "32", "36", "54", "77", "27", "125", "127", "172", "147"):
        assert re.search(rf"service call tcl_tv_display {tx}\b", command)
    assert "service call hdmi_control 10001" in command
    # Unverified getters (e.g. local_dimming TX 97, night_mode) are not polled.
    assert "service call tcl_tv_display 97" not in command
    assert "service call hdmi_control 10017" not in command


async def test_poll_decodes_read_only_gaming_and_picture_settings() -> None:
    sections = {"picture_mode": 21, "vrr_mode": 1, "allm_mode": 0}
    output = poll_output("Awake", 20) + "".join(
        f"@@TQ:set_{key}@@\n{parcel(value)}\n" for key, value in sections.items()
    )
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport).async_poll_state()
    assert state.settings["picture_mode"] == 21
    assert state.settings["vrr_mode"] is True
    assert state.settings["allm_mode"] is False


async def test_poll_reads_input_audio_and_vrr() -> None:
    output = (
        poll_output("Awake", 20)
        + f"@@TQ:input@@\n{TV_INPUT_DUMP}\n"
        + f"@@TQ:audio@@\n{AUDIO_DUMP}\n"
        + "@@TQ:vrr@@\nResult: Parcel(00000000 42f00000   'B.......')\n"
    )
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport).async_poll_state()
    assert state.active_input == "com.tcl.tvinput/.TvPassThroughService/HW16"
    assert state.volume == 20
    assert state.is_muted is False
    assert state.vrr_refresh_rate == 120.0
    command = transport.commands[0]
    assert "dumpsys tv_input" in command
    assert "STREAM_MUSIC" in command
    assert "service call tcl_tv_display 147" in command


async def test_poll_vrr_binder_error_is_ignored() -> None:
    output = poll_output("Awake") + "@@TQ:vrr@@\nResult: Parcel(ffffffff)\n"
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport).async_poll_state()
    assert state.vrr_refresh_rate is None


async def test_poll_standby_ignores_media_state() -> None:
    output = poll_output("Asleep") + f"@@TQ:input@@\n{TV_INPUT_DUMP}\n@@TQ:audio@@\n{AUDIO_DUMP}\n"
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport).async_poll_state()
    assert state.active_input is None
    assert state.volume is None
    assert state.is_muted is None
    assert state.vrr_refresh_rate is None


async def test_poll_generic_profile_skips_media_sections() -> None:
    transport = FakeTransport()
    await make_client(transport, profile=None).async_poll_state()
    command = transport.commands[0]
    assert "tv_input" not in command
    assert "STREAM_MUSIC" not in command


# ----------------------------------------------------- active input / volume


def test_active_input_matches_main_session_token() -> None:
    assert (
        client_module.parse_active_input(TV_INPUT_DUMP)
        == "com.tcl.tvinput/.TvPassThroughService/HW16"
    )


def test_active_input_null_token_is_none() -> None:
    main_line = "mainSessionToken: android.os.Binder@a1b2c3"
    text = TV_INPUT_DUMP.replace(main_line, "mainSessionToken: null")
    assert "mainSessionToken: null" in text
    assert client_module.parse_active_input(text) is None


def test_active_input_without_match_is_none() -> None:
    text = TV_INPUT_DUMP.replace("Binder@a1b2c3", "Binder@ffffff", 1)
    assert client_module.parse_active_input(text) is None


def test_active_input_without_session_map_is_none() -> None:
    assert client_module.parse_active_input("mainSessionToken: android.os.Binder@a1b2c3") is None
    assert client_module.parse_active_input("") is None


def test_active_input_token_before_input_id() -> None:
    text = (
        "mainSessionToken: android.os.Binder@abc\n"
        "sessionStateMap:\n"
        "  sessionToken: android.os.Binder@111\n"
        "  inputId: other/.Svc/HW1\n"
        "  sessionToken: android.os.Binder@abc\n"
        "  inputId: com.tcl.tvinput/.TvPassThroughService/HW17\n"
    )
    assert client_module.parse_active_input(text) == "com.tcl.tvinput/.TvPassThroughService/HW17"


def test_stream_music_volume_and_mute() -> None:
    assert client_module.parse_stream_music(AUDIO_DUMP) == (20, False)
    assert client_module.parse_stream_music(AUDIO_DUMP.replace("false", "true", 1)) == (20, True)


def test_stream_music_ignores_other_streams() -> None:
    text = "- STREAM_MUSIC:\n   Min: 0\n- STREAM_ALARM:\n   Muted: true\n   streamVolume:7\n"
    assert client_module.parse_stream_music(text) == (None, None)


def test_stream_music_missing_block() -> None:
    assert client_module.parse_stream_music("- STREAM_ALARM:\n   Muted: true\n") == (None, None)
    assert client_module.parse_stream_music("") == (None, None)


async def test_set_volume_falls_back_to_media_session_when_current_unknown() -> None:
    transport = FakeTransport()
    await make_client(transport).async_set_volume(35)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        "cmd media_session volume --stream 3 --set 35",
    ]


@pytest.mark.parametrize("level", [0, 100])
async def test_set_volume_accepts_bounds(level: int) -> None:
    transport = FakeTransport()
    await make_client(transport).async_set_volume(level)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        f"cmd media_session volume --stream 3 --set {level}",
    ]


async def test_set_volume_steps_up_and_down_in_batches() -> None:
    current = 20

    def handler(cmd: str) -> str:
        if cmd.startswith("dumpsys audio"):
            return f"- STREAM_MUSIC:\n   Muted: false\n   streamVolume:{current}\n"
        return ""

    transport = FakeTransport(handler)
    client = make_client(transport)
    await client.async_set_volume(23)
    current = 23
    await client.async_set_volume(21)
    current = 21
    await client.async_set_volume(21)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        "input keyevent 24 24 24",
        client_module._STREAM_MUSIC_COMMAND,
        "input keyevent 25 25",
        client_module._STREAM_MUSIC_COMMAND,
    ]


async def test_set_volume_chunks_large_deltas() -> None:
    transport = FakeTransport(
        lambda cmd: (
            "- STREAM_MUSIC:\n   Muted: false\n   streamVolume:10\n"
            if cmd.startswith("dumpsys audio")
            else ""
        )
    )
    await make_client(transport).async_set_volume(35)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        "input keyevent " + " ".join(["24"] * 20),
        "input keyevent " + " ".join(["24"] * 5),
    ]


@pytest.mark.parametrize("level", [-1, 101, True, 1.5, "5"])
async def test_set_volume_validates(level: object) -> None:
    transport = FakeTransport()
    with pytest.raises(ValueError, match="volume"):
        await make_client(transport).async_set_volume(level)  # type: ignore[arg-type]
    assert transport.commands == []


async def test_set_volume_reports_errors() -> None:
    transport = FakeTransport(lambda command: "Exception occurred while executing 'volume'")
    with pytest.raises(TeleQontrolError, match="volume"):
        await make_client(transport).async_set_volume(10)


async def test_set_mute_and_unmute_fallback() -> None:
    transport = FakeTransport()
    client = make_client(transport)
    await client.async_set_mute(True)
    await client.async_set_mute(False)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        "cmd media_session volume --stream 3 --adj mute",
        client_module._STREAM_MUSIC_COMMAND,
        "cmd media_session volume --stream 3 --adj unmute",
    ]


async def test_set_mute_toggles_keyevent_only_when_needed() -> None:
    muted = False

    def handler(cmd: str) -> str:
        if cmd.startswith("dumpsys audio"):
            return (
                f"- STREAM_MUSIC:\n   Muted: {'true' if muted else 'false'}\n   streamVolume:20\n"
            )
        return ""

    transport = FakeTransport(handler)
    client = make_client(transport)
    await client.async_set_mute(False)
    await client.async_set_mute(True)
    muted = True
    await client.async_set_mute(True)
    await client.async_set_mute(False)
    assert transport.commands == [
        client_module._STREAM_MUSIC_COMMAND,
        client_module._STREAM_MUSIC_COMMAND,
        "input keyevent 164",
        client_module._STREAM_MUSIC_COMMAND,
        client_module._STREAM_MUSIC_COMMAND,
        "input keyevent 164",
    ]


async def test_mute_toggle_sends_volume_mute_keyevent() -> None:
    transport = FakeTransport()
    await make_client(transport).async_mute_toggle()
    assert transport.commands == ["input keyevent 164"]


async def test_poll_standby_skips_settings() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": poll_output("Asleep")}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.STANDBY
    assert state.is_reachable is True
    assert state.wakefulness == "Asleep"
    assert state.backlight is None
    assert state.settings == {}


async def test_poll_ignores_stale_settings_when_not_awake() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": poll_output("Dozing", 50)}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.STANDBY
    assert state.settings == {}


async def test_poll_dreaming_counts_as_on() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": poll_output("Dreaming", 5)}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.ON
    assert state.backlight == 5


async def test_poll_unparseable_wakefulness_is_standby() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": "@@TQ:wake@@\n\n"}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.STANDBY
    assert state.wakefulness is None
    assert state.is_reachable is True


async def test_poll_unreachable_reports_off() -> None:
    transport = FakeTransport()
    transport.reachable = False
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.OFF
    assert state.is_reachable is False
    assert state.settings == {}


async def test_poll_connection_lost_during_shell_reports_off() -> None:
    transport = FakeTransport()
    client = make_client(transport)
    await client.async_connect()
    transport.reachable = False
    state = await client.async_poll_state()
    assert state.power is PowerState.OFF


async def test_poll_propagates_auth_errors() -> None:
    def handler(command: str) -> str:
        raise TvAuthError("denied")

    with pytest.raises(TvAuthError):
        await make_client(FakeTransport(handler)).async_poll_state()


async def test_poll_skips_setting_with_binder_exception() -> None:
    output = "@@TQ:wake@@\nmWakefulness=Awake\n@@TQ:set_backlight@@\nResult: Parcel(ffffffff)\n"
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport).async_poll_state()
    assert state.power is PowerState.ON
    assert state.backlight is None
    assert state.settings == {}


async def test_poll_generic_profile_reads_only_wakefulness() -> None:
    transport = FakeTransport(handler_for({"mWakefulness": poll_output("Awake")}))
    state = await make_client(transport, profile=None).async_poll_state()
    assert state.power is PowerState.ON
    assert "service call" not in transport.commands[0]
    assert "case" not in transport.commands[0]


async def test_poll_decodes_bool_settings() -> None:
    spec = SettingSpec("flag", "svc", 5, 6, SettingKind.BOOL, verified=True)
    profile = DeviceProfile("p", "P", (), (), {"flag": spec})
    output = f"@@TQ:wake@@\nmWakefulness=Awake\n@@TQ:set_flag@@\n{parcel(1)}\n"
    transport = FakeTransport(handler_for({"mWakefulness": output}))
    state = await make_client(transport, profile=profile).async_poll_state()
    assert state.settings == {"flag": True}
    assert state.backlight is None


async def test_poll_reports_waking_without_touching_the_transport() -> None:
    transport = FakeTransport()
    client = make_client(transport)
    client._waking = True
    state = await client.async_poll_state()
    assert state.power is PowerState.WAKING
    assert transport.commands == []
    assert transport.connect_calls == 0


# ----------------------------------------------------------------- identify


async def test_identify_c7k() -> None:
    output = identify_output(
        eth0=interface("eth0", MAC, up=True),
        wlan0='Device "wlan0" does not exist.',
        inputs=INPUTS_DUMP,
    )
    transport = FakeTransport(handler_for({"getprop ro.serialno": output}))
    client = make_client(transport, profile=None)
    identity = await client.async_identify()
    assert identity.serial == "SN-TEST-1"
    assert identity.model == "Smart TV Pro"
    assert identity.client_type == "TCL-EU-MT9653-S1"
    assert identity.hardware == "mt5896"
    assert identity.android_version == "14"
    assert identity.mac == MAC
    assert client.identity is identity
    assert client.profile is TCL_MT9653_A14_PROFILE
    assert client.mac == MAC
    assert [(i.input_id, i.label, i.is_tuner) for i in identity.inputs] == [
        ("com.tcl.tvinput/.TvPassThroughService/HW15", "HDMI 1", False),
        ("com.tcl.tvinput/.TvPassThroughService/HW16", "HDMI 2", False),
        ("com.tcl.tvinput/.TvPassThroughService/HW20", "Input HW20", False),
        ("com.tcl.tvinput/.TunerInputService/HW2", "Live TV", True),
        ("com.other.app/.OtherTuner/HW7", "Live TV", True),
    ]


async def test_identify_prefers_product_name_and_ro_client_type_props() -> None:
    output = identify_output(
        client_type="legacy-value",
        client_type_product="TCL-EU-MT9653-S1",
        client_type_boot="ignored-boot-value",
        product_name="C7K",
    )
    transport = FakeTransport(handler_for({"getprop": output}))
    client = make_client(transport, profile=None)
    identity = await client.async_identify()
    assert identity.model == "C7K"
    assert identity.client_type == "TCL-EU-MT9653-S1"
    assert client.profile is TCL_MT9653_A14_PROFILE
    command = transport.commands[0]
    assert "getprop ro.product.clientType" in command
    assert "getprop ro.boot.client_type" in command
    assert "getprop ro.product.productName" in command


async def test_identify_falls_back_to_boot_client_type() -> None:
    output = identify_output(client_type="", client_type_boot="TCL-EU-MT9653-S1")
    transport = FakeTransport(handler_for({"getprop": output}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.client_type == "TCL-EU-MT9653-S1"
    assert identity.model == "Smart TV Pro"


async def test_identify_reads_everything_in_one_shell_call() -> None:
    transport = FakeTransport(handler_for({"getprop": identify_output()}))
    await make_client(transport, profile=None).async_identify()
    assert len(transport.commands) == 1
    command = transport.commands[0]
    for needle in (
        "getprop ro.serialno",
        "getprop ro.product.model",
        "getprop ro.build.version.release",
        "getprop ro.hardware",
        "getprop persist.sys.client_type",
        "getprop ro.tcl.client_type",
        "ip addr show eth0",
        "ip addr show wlan0",
        "dumpsys tv_input",
    ):
        assert needle in command


async def test_identify_falls_back_to_default_inputs() -> None:
    transport = FakeTransport(handler_for({"getprop": identify_output()}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.inputs == TCL_MT9653_A14_PROFILE.default_inputs


async def test_identify_unknown_device_uses_generic_profile() -> None:
    output = identify_output(client_type="", client_type_ro="OTHER-X", hardware="other")
    transport = FakeTransport(handler_for({"getprop": output}))
    client = make_client(transport, profile=None)
    identity = await client.async_identify()
    assert identity.client_type == "OTHER-X"
    assert client.profile is GENERIC_ANDROID_TV_PROFILE
    assert identity.inputs == ()
    assert identity.mac is None
    assert client.mac is None


async def test_identify_empty_properties_become_none() -> None:
    transport = FakeTransport(handler_for({"getprop": "@@TQ:serial@@\n\n@@TQ:model@@\n  \n"}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.serial is None
    assert identity.model is None
    assert identity.client_type is None


async def test_identify_prefers_interface_that_is_up() -> None:
    output = identify_output(
        eth0=interface("eth0", MAC, up=False),
        wlan0=interface("wlan0", MAC_WLAN, up=True),
    )
    transport = FakeTransport(handler_for({"getprop": output}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.mac == MAC_WLAN


async def test_identify_uses_state_up_without_lower_up_flag() -> None:
    eth0 = f"eth0: <UP> state UP\n    link/ether {MAC} brd ff:ff:ff:ff:ff:ff\n"
    transport = FakeTransport(handler_for({"getprop": identify_output(eth0=eth0)}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.mac == MAC


async def test_identify_falls_back_to_any_known_mac() -> None:
    output = identify_output(eth0=interface("eth0", MAC, up=False))
    transport = FakeTransport(handler_for({"getprop": output}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.mac == MAC


async def test_identify_ignores_all_zero_mac() -> None:
    output = identify_output(eth0=interface("eth0", ZERO_MAC, up=True))
    transport = FakeTransport(handler_for({"getprop": output}))
    identity = await make_client(transport, profile=None).async_identify()
    assert identity.mac is None


async def test_identify_keeps_configured_mac() -> None:
    output = identify_output(eth0=interface("eth0", MAC_WLAN, up=True))
    transport = FakeTransport(handler_for({"getprop": output}))
    client = make_client(transport, profile=None, mac=MAC)
    identity = await client.async_identify()
    assert identity.mac == MAC_WLAN
    assert client.mac == MAC


async def test_identify_does_not_replace_pinned_profile() -> None:
    transport = FakeTransport(handler_for({"getprop": identify_output()}))
    client = make_client(transport, profile=GENERIC_ANDROID_TV_PROFILE)
    await client.async_identify()
    assert client.profile is GENERIC_ANDROID_TV_PROFILE


# -------------------------------------------------------------------- power


class SimulatedTv:
    """A TV behind a ``FakeTransport`` whose wakefulness reacts to keyevents."""

    def __init__(self, wakefulness: str = "Asleep") -> None:
        self.wakefulness = wakefulness
        self.wol_calls: list[tuple[str, str]] = []
        self.transport = FakeTransport(self.handle)

    def handle(self, command: str) -> str:
        if command == WAKE_CMD:
            return f"mWakefulness={self.wakefulness}\n"
        if command == "input keyevent 224":
            self.wakefulness = "Awake"
        if command == "input keyevent 223":
            self.wakefulness = "Asleep"
        return ""

    async def send_wol(self, mac: str, broadcast_ip: str) -> None:
        self.wol_calls.append((mac, broadcast_ip))


async def test_power_off_sends_sleep_keyevent() -> None:
    tv = SimulatedTv("Awake")
    await make_client(tv.transport).async_power_off()
    assert tv.transport.commands == ["input keyevent 223"]
    assert tv.wakefulness == "Asleep"


async def test_power_on_wol_then_keyevent(monkeypatch: pytest.MonkeyPatch) -> None:
    tv = SimulatedTv("Asleep")
    tv.transport.reachable = False

    async def wol(mac: str, broadcast_ip: str) -> None:
        await tv.send_wol(mac, broadcast_ip)
        tv.transport.reachable = True

    monkeypatch.setattr(client_module, "async_send_wol", wol)
    client = TclTvClient(
        HOST_A,
        mac=MAC,
        broadcast_ip="198.51.100.255",
        transport=tv.transport,
        profile=TCL_MT9653_A14_PROFILE,
    )
    assert await client.async_power_on(wake_timeout=1, poll_interval=0.01) is True
    assert tv.wol_calls == [(MAC, "198.51.100.255")]
    assert "input keyevent 224" in tv.transport.commands
    assert client._waking is False


async def test_power_on_skips_keyevent_when_wol_wakes_the_tv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tv = SimulatedTv("Asleep")
    tv.transport.reachable = False

    async def wol(mac: str, broadcast_ip: str) -> None:
        tv.wakefulness = "Awake"
        tv.transport.reachable = True

    monkeypatch.setattr(client_module, "async_send_wol", wol)
    client = make_client(tv.transport, mac=MAC)
    assert await client.async_power_on(wake_timeout=1, poll_interval=0.01) is True
    assert "input keyevent 224" not in tv.transport.commands


async def test_power_on_waits_for_the_adb_port(monkeypatch: pytest.MonkeyPatch) -> None:
    tv = SimulatedTv("Awake")
    tv.transport.fail_connects = 2
    monkeypatch.setattr(client_module, "async_send_wol", tv.send_wol)
    client = make_client(tv.transport, mac=MAC)
    assert await client.async_power_on(wake_timeout=2, poll_interval=0.01) is True
    assert tv.transport.connect_calls == 3


async def test_power_on_without_mac_uses_only_adb(monkeypatch: pytest.MonkeyPatch) -> None:
    tv = SimulatedTv("Asleep")
    monkeypatch.setattr(client_module, "async_send_wol", tv.send_wol)
    assert await make_client(tv.transport).async_power_on(1, 0.01) is True
    assert tv.wol_calls == []
    assert tv.transport.commands == [WAKE_CMD, "input keyevent 224", WAKE_CMD]


async def test_power_on_is_a_noop_when_already_awake(monkeypatch: pytest.MonkeyPatch) -> None:
    tv = SimulatedTv("Awake")
    monkeypatch.setattr(client_module, "async_send_wol", tv.send_wol)
    client = make_client(tv.transport, mac=MAC)
    await client.async_connect()
    assert await client.async_power_on(wake_timeout=1, poll_interval=0.01) is True
    assert tv.wol_calls == []
    assert tv.transport.commands == [WAKE_CMD]


async def test_power_on_returns_false_when_tv_never_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tv = SimulatedTv()
    tv.transport.reachable = False
    monkeypatch.setattr(client_module, "async_send_wol", tv.send_wol)
    client = make_client(tv.transport, mac=MAC)
    assert await client.async_power_on(wake_timeout=0.05, poll_interval=0.01) is False
    assert tv.wol_calls == [(MAC, "255.255.255.255")]
    assert tv.transport.connect_calls >= 2
    assert client._waking is False


async def test_power_on_returns_false_when_panel_stays_off() -> None:
    tv = SimulatedTv()
    tv.transport.handler = lambda command: f"mWakefulness={tv.wakefulness}\n"
    client = make_client(tv.transport)
    assert await client.async_power_on(wake_timeout=0.05, poll_interval=0.01) is False
    assert "input keyevent 224" in tv.transport.commands


async def test_power_on_survives_wol_send_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    tv = SimulatedTv("Asleep")

    async def broken_wol(mac: str, broadcast_ip: str) -> None:
        raise OSError("network unreachable")

    monkeypatch.setattr(client_module, "async_send_wol", broken_wol)
    client = make_client(tv.transport, mac=MAC)
    assert await client.async_power_on(wake_timeout=1, poll_interval=0.01) is True


async def test_power_on_resets_waking_flag_on_errors() -> None:
    def handler(command: str) -> str:
        raise TvAuthError("denied")

    client = make_client(FakeTransport(handler))
    with pytest.raises(TvAuthError):
        await client.async_power_on(wake_timeout=0.05, poll_interval=0.01)
    assert client._waking is False


# ------------------------------------------------------------------ backlight


async def test_set_backlight_calls_tx_100() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    assert await make_client(transport).async_set_backlight(55) is True
    # Suffix 2 = EN_TCL_ACT_EXEC_SAVE (apply and persist).
    assert transport.commands == ["service call tcl_tv_display 100 i32 0 i32 55 i32 2"]


async def test_set_verified_enum_and_number_settings_use_exec_save() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    client = make_client(transport)
    assert await client.async_set_setting("color_temperature", 2) is True
    assert await client.async_set_setting("brightness", 40) is True
    assert transport.commands == [
        "service call tcl_tv_display 53 i32 0 i32 0 i32 2 i32 2",
        "service call tcl_tv_display 29 i32 0 i32 0 i32 40 i32 2",
    ]
    with pytest.raises(ValueError, match="one of"):
        await client.async_set_setting("motion_clarity", 9)


async def test_hdr_mode_is_read_only() -> None:
    transport = FakeTransport(lambda command: parcel(5))
    client = make_client(transport)
    assert await client.async_get_setting("hdr_mode") == 5
    with pytest.raises(UnsupportedFeatureError, match="read-only"):
        await client.async_set_setting("hdr_mode", 0)


async def test_set_backlight_returns_false_for_rejected_value() -> None:
    transport = FakeTransport(lambda command: parcel(0))
    assert await make_client(transport).async_set_backlight(0) is False


@pytest.mark.parametrize("level", [-1, 101, True])
async def test_set_backlight_validates_range(level: int) -> None:
    transport = FakeTransport(lambda command: parcel(1))
    with pytest.raises(ValueError, match="backlight"):
        await make_client(transport).async_set_backlight(level)
    assert transport.commands == []


async def test_set_backlight_unsupported_on_generic_profile() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    with pytest.raises(UnsupportedFeatureError):
        await make_client(transport, profile=None).async_set_backlight(10)
    assert transport.commands == []


async def test_set_backlight_binder_error_is_raised() -> None:
    transport = FakeTransport(lambda command: "Result: Parcel(fffffffc 00000000)")
    with pytest.raises(BinderTransactionError):
        await make_client(transport).async_set_backlight(10)


# ------------------------------------------------------------------- settings


async def test_get_setting_backlight() -> None:
    transport = FakeTransport(lambda command: parcel(20))
    assert await make_client(transport).async_get_setting("backlight") == 20
    assert transport.commands == ["service call tcl_tv_display 101"]


async def test_get_setting_allows_reading_unverified_settings() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    value = await make_client(transport).async_get_setting("local_dimming")
    assert value == 1
    assert transport.commands == ["service call tcl_tv_display 97"]


async def test_get_setting_decodes_verified_boolean() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    assert await make_client(transport).async_get_setting("allm_mode") is True
    assert transport.commands == ["service call tcl_tv_display 127 i32 0"]


async def test_get_setting_negative_value() -> None:
    transport = FakeTransport(lambda command: parcel(-1))
    assert await make_client(transport).async_get_setting("brightness") == -1


async def test_read_setting_raw_returns_service_output() -> None:
    transport = FakeTransport(lambda command: parcel(7))
    assert await make_client(transport).async_read_setting_raw("backlight") == parcel(7)


async def test_get_unknown_setting_raises() -> None:
    with pytest.raises(UnsupportedFeatureError, match="nope"):
        await make_client(FakeTransport()).async_get_setting("nope")


async def test_unverified_write_is_blocked_by_default() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    with pytest.raises(UnsupportedFeatureError, match="not verified"):
        await make_client(transport).async_set_setting("local_dimming", 2)
    assert transport.commands == []


async def test_unverified_write_with_explicit_opt_in() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    client = make_client(transport)
    assert await client.async_set_setting("local_dimming", 2, allow_unverified=True) is True
    assert transport.commands == ["service call tcl_tv_display 96 i32 0 i32 2 i32 0"]


async def test_bool_setting_is_encoded_as_int() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    client = make_client(transport)
    await client.async_set_setting("night_mode", True, allow_unverified=True)
    await client.async_set_setting("night_mode", False, allow_unverified=True)
    await client.async_set_setting("night_mode", 1, allow_unverified=True)
    assert transport.commands == [
        "service call hdmi_control 10016 i32 1",
        "service call hdmi_control 10016 i32 0",
        "service call hdmi_control 10016 i32 1",
    ]


async def test_bool_setting_rejects_other_integers() -> None:
    client = make_client(FakeTransport(lambda command: parcel(1)))
    with pytest.raises(ValueError, match="boolean"):
        await client.async_set_setting("night_mode", 2, allow_unverified=True)


async def test_number_setting_rejects_bool() -> None:
    client = make_client(FakeTransport(lambda command: parcel(1)))
    with pytest.raises(ValueError, match="not a boolean"):
        await client.async_set_setting("brightness", True, allow_unverified=True)


async def test_verified_picture_mode_and_gaming_setters_match_live_commands() -> None:
    transport = FakeTransport(lambda command: parcel(1))
    client = make_client(transport)
    assert await client.async_set_setting("picture_mode", 19) is True
    assert await client.async_set_setting("vrr_mode", False) is True
    assert await client.async_set_setting("vrr_mode", True) is True
    assert await client.async_set_setting("allm_mode", False) is True
    assert transport.commands == [
        "service call tcl_tv_display 26 i32 0 i32 19 i32 2 i32 2",
        "service call tcl_tv_display 124 i32 0 i32 0 i32 2",
        "service call tcl_tv_display 124 i32 0 i32 1 i32 2",
        "service call tcl_tv_display 126 i32 0 i32 0 i32 2",
    ]


@pytest.mark.parametrize("key", ["earc_status", "hdr_mode"])
async def test_read_only_setting_cannot_be_written(key: str) -> None:
    transport = FakeTransport(lambda command: parcel(1))
    with pytest.raises(UnsupportedFeatureError, match="read-only"):
        await make_client(transport).async_set_setting(key, 1, allow_unverified=True)
    assert transport.commands == []


async def test_unknown_setting_cannot_be_written() -> None:
    with pytest.raises(UnsupportedFeatureError, match="not supported"):
        await make_client(FakeTransport()).async_set_setting("nope", 1)


async def test_enum_setting_validates_against_enum_map() -> None:
    spec = SettingSpec(
        "mode",
        "svc",
        3,
        4,
        SettingKind.ENUM,
        enum_map={0: "off", 1: "on"},
        verified=True,
    )
    profile = DeviceProfile("p", "P", (), (), {"mode": spec})
    transport = FakeTransport(lambda command: parcel(1))
    client = make_client(transport, profile=profile)
    assert await client.async_set_setting("mode", 1) is True
    assert transport.commands == ["service call svc 4 i32 1"]
    with pytest.raises(ValueError, match="one of"):
        await client.async_set_setting("mode", 5)


async def test_number_setting_without_bounds_accepts_any_int() -> None:
    spec = SettingSpec("level", "svc", 3, 4, SettingKind.NUMBER, verified=True)
    profile = DeviceProfile("p", "P", (), (), {"level": spec})
    transport = FakeTransport(lambda command: parcel(1))
    assert await make_client(transport, profile=profile).async_set_setting("level", -5) is True


# --------------------------------------------------------------------- input


async def test_select_hdmi_input_uses_encoded_passthrough_uri() -> None:
    transport = FakeTransport(lambda command: "Starting: Intent {}")
    await make_client(transport).async_select_input(HDMI1)
    uri = "content://android.media.tv/passthrough/com.tcl.tvinput%2F.TvPassThroughService%2FHW15"
    assert transport.commands == [f"am start -a android.intent.action.VIEW -d {uri}"]


async def test_select_tuner_uses_channel_uri() -> None:
    transport = FakeTransport()
    await make_client(transport).async_select_input(TUNER)
    expected = "am start -a android.intent.action.VIEW -d content://android.media.tv/channel"
    assert transport.commands == [expected]


async def test_select_unknown_tuner_is_detected_by_service_name() -> None:
    transport = FakeTransport()
    await make_client(transport, profile=None).async_select_input("x.y/.TunerInputService/HW9")
    assert transport.commands[0].endswith("content://android.media.tv/channel")


async def test_select_input_escapes_shell_metacharacters() -> None:
    transport = FakeTransport()
    await make_client(transport).async_select_input("a b;reboot $(id)`x`&|>/HW1")
    uri = transport.commands[0].rsplit("/", 1)[1]
    assert not set(" ;$()`&|>") & set(uri)
    assert "reboot" in uri


async def test_select_input_reports_activity_manager_errors() -> None:
    transport = FakeTransport(lambda command: "Error: Activity not started, unable to resolve")
    with pytest.raises(TeleQontrolError, match="could not switch input"):
        await make_client(transport).async_select_input(HDMI1)


@pytest.mark.parametrize("input_id", ["", "   "])
async def test_select_input_rejects_empty_id(input_id: str) -> None:
    transport = FakeTransport()
    with pytest.raises(ValueError, match="empty"):
        await make_client(transport).async_select_input(input_id)
    assert transport.commands == []


async def test_select_input_uses_identified_inputs() -> None:
    output = identify_output(inputs="TvInputInfo{id=com.vendor/.Hdmi/HW33}")
    transport = FakeTransport(handler_for({"getprop": output}))
    client = make_client(transport, profile=None)
    await client.async_identify()
    await client.async_select_input("com.vendor/.Hdmi/HW33")
    assert "passthrough/com.vendor%2F.Hdmi%2FHW33" in transport.commands[-1]


# ------------------------------------------------------------------- keyevent


async def test_send_keyevent() -> None:
    transport = FakeTransport()
    await make_client(transport).async_send_keyevent(66)
    assert transport.commands == ["input keyevent 66"]


@pytest.mark.parametrize("keycode", [0, -3, 0x10000, True])
async def test_send_keyevent_validates_keycode(keycode: int) -> None:
    transport = FakeTransport()
    with pytest.raises(ValueError, match="keycode"):
        await make_client(transport).async_send_keyevent(keycode)
    assert transport.commands == []


# ------------------------------------------------------------- multi-TV isolation


async def test_two_clients_are_fully_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two TVs with different power states never share locks, state or profiles."""

    async def no_wol(mac: str, broadcast_ip: str) -> None:
        return None

    monkeypatch.setattr(client_module, "async_send_wol", no_wol)
    gate = asyncio.Event()
    a_blocked = asyncio.Event()

    async def handler_a(command: str) -> str:
        if command == WAKE_CMD:
            a_blocked.set()
            await gate.wait()
            return "mWakefulness=Awake\n"
        return ""

    def handler_b(command: str) -> str:
        if "getprop" in command:
            return identify_output(client_type="OTHER-X", hardware="other")
        return poll_output("Asleep")

    transport_a = FakeTransport(handler_a)
    transport_b = FakeTransport(handler_b)
    client_a = make_client(transport_a, host=HOST_A, mac=MAC)
    client_b = make_client(transport_b, host=HOST_B, profile=None)

    assert client_a._op_lock is not client_b._op_lock
    assert client_a._transport is not client_b._transport
    assert client_a.profile is TCL_MT9653_A14_PROFILE
    assert client_b.profile is GENERIC_ANDROID_TV_PROFILE

    # A starts powering on and blocks inside its own shell call (holding A's lock).
    power_on = asyncio.create_task(client_a.async_power_on(wake_timeout=5, poll_interval=0.01))
    await asyncio.wait_for(a_blocked.wait(), 1)
    assert client_a._op_lock.locked()
    assert not client_b._op_lock.locked()

    # B is completely unaffected: it can poll, identify and power off meanwhile.
    state_b = await asyncio.wait_for(client_b.async_poll_state(), 1)
    assert state_b.power is PowerState.STANDBY
    identity_b = await asyncio.wait_for(client_b.async_identify(), 1)
    assert identity_b.client_type == "OTHER-X"
    await asyncio.wait_for(client_b.async_power_off(), 1)
    assert transport_b.commands[-1] == "input keyevent 223"

    # A reports WAKING without touching its transport, B does not.
    commands_before = list(transport_a.commands)
    state_a = await client_a.async_poll_state()
    assert state_a.power is PowerState.WAKING
    assert transport_a.commands == commands_before
    assert client_b._waking is False

    gate.set()
    assert await asyncio.wait_for(power_on, 1) is True
    assert client_a._waking is False

    # Concurrent polls of both TVs return their own, different states.
    transport_a.handler = lambda command: poll_output("Awake", 42)
    state_a, state_b = await asyncio.gather(
        client_a.async_poll_state(), client_b.async_poll_state()
    )
    assert (state_a.power, state_a.backlight) == (PowerState.ON, 42)
    assert (state_b.power, state_b.backlight) == (PowerState.STANDBY, None)

    # Profiles and caches stay per client; identifying B did not touch A or the constants.
    assert client_a.profile is TCL_MT9653_A14_PROFILE
    assert client_b.profile is GENERIC_ANDROID_TV_PROFILE
    assert client_a.identity is None
    assert client_b.identity is identity_b
    assert client_a.mac == MAC
    assert client_b.mac is None
    assert all("keyevent 223" not in c for c in transport_a.commands)


async def test_one_unreachable_tv_does_not_block_another() -> None:
    off = FakeTransport()
    off.reachable = False
    on = FakeTransport(handler_for({"mWakefulness": poll_output("Awake", 10)}))
    state_off, state_on = await asyncio.gather(
        make_client(off, host=HOST_A).async_poll_state(),
        make_client(on, host=HOST_B).async_poll_state(),
    )
    assert (state_off.power, state_off.is_reachable) == (PowerState.OFF, False)
    assert (state_on.power, state_on.is_reachable) == (PowerState.ON, True)


def test_default_adb_transports_are_independent() -> None:
    first = TclTvClient(HOST_A)
    second = TclTvClient(HOST_B)
    assert first._transport is not second._transport
    assert first._transport._lock is not second._transport._lock  # type: ignore[attr-defined]
    assert first._op_lock is not second._op_lock
