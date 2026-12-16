"""High-level async client for a single TCL TV (no Home Assistant imports).

Every :class:`TclTvClient` is fully self-contained: it owns its transport, its
operation lock, its connection state and its device profile. Several clients can run
side by side (multi-TV) without sharing any state.
"""

from __future__ import annotations

import asyncio
import logging
import re
from types import TracebackType
from urllib.parse import quote

from ..const import DEFAULT_PORT
from .exceptions import (
    BinderTransactionError,
    TeleQontrolError,
    TvUnreachableError,
    UnsupportedFeatureError,
)
from .models import DeviceIdentity, InputSource, PowerState, TclTvState
from .parcel import (
    build_service_call,
    parse_parcel_bool,
    parse_parcel_float32,
    parse_parcel_int32,
)
from .profiles import (
    GENERIC_ANDROID_TV_PROFILE,
    DeviceProfile,
    SettingKind,
    SettingSpec,
    resolve_profile,
)
from .transport import AdbTransport, ShellTransport
from .wol import async_send_wol, normalize_mac

_LOGGER = logging.getLogger(__name__)

_SECTION_RE = re.compile(r"^@@TQ:([A-Za-z0-9_.-]+)@@[ \t\r]*$", re.MULTILINE)
_WAKEFULNESS_RE = re.compile(r"mWakefulness=(\w+)")
_LINK_ETHER_RE = re.compile(r"link/ether\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")
_INTERFACE_UP_RE = re.compile(r"\bstate UP\b")
_INPUT_ID_RE = re.compile(r"([A-Za-z][\w.]*/\.?[\w.$]+/HW(\d+))")

_MAIN_TOKEN_RE = re.compile(r"mainSessionToken:\s*(android\.os\.Binder@[0-9A-Fa-f]+)")
_SESSION_MAP_RE = re.compile(r"sessionStateMap:")
_ENTRY_INPUT_RE = re.compile(r"^\s*inputId:\s*(\S+)")
_ENTRY_TOKEN_RE = re.compile(r"^\s*sessionToken:\s*(android\.os\.Binder@[0-9A-Fa-f]+)")
_INPUT_STATE_RE = re.compile(
    r"^\s*([A-Za-z][\w.]*/\.?[\w.$]+/HW\d+):\s*info:.*?;\s*state:\s*(\d+)",
    re.MULTILINE,
)
_STREAM_MUSIC_RE = re.compile(
    r"-\s*STREAM_MUSIC:(.*?)(?=^\s*-\s*STREAM_\w+:|\Z)", re.DOTALL | re.MULTILINE
)
_MUTED_RE = re.compile(r"\bMuted:\s*(true|false)", re.IGNORECASE)
_STREAM_VOLUME_RE = re.compile(r"\bstreamVolume:\s*(\d+)")

_AWAKE_STATES = frozenset({"Awake", "Dreaming"})
_DISPLAY_SERVICE = "tcl_tv_display"
_MUSIC_STREAM = 3
_MAX_VOLUME = 100
_KEYCODE_VOLUME_UP = 24
_KEYCODE_VOLUME_DOWN = 25
_KEYCODE_VOLUME_MUTE = 164
_VOLUME_STEP_CHUNK = 20
_STREAM_MUSIC_COMMAND = "dumpsys audio | grep -A 10 'STREAM_MUSIC:'"
_WAKEFULNESS_COMMAND = "dumpsys power | grep -m1 mWakefulness="
_ZERO_MAC = "00:00:00:00:00:00"

_POLL_TIMEOUT = 10.0
_IDENTIFY_TIMEOUT = 30.0
_MIN_ATTEMPT_TIMEOUT = 1.0
_POST_KEY_GRACE = 5.0
_MAX_KEYCODE = 0xFFFF
_AM_VIEW = "am start -a android.intent.action.VIEW -d"
_PASSTHROUGH_URI = "content://android.media.tv/passthrough"
_TUNER_URI = "content://android.media.tv/channel"


def _marker(name: str) -> str:
    return f"@@TQ:{name}@@"


def _section(name: str, command: str) -> str:
    """Shell snippet that prints a delimiter line followed by ``command``'s output."""
    return f"echo {_marker(name)}; {command}"


def _split_sections(output: str) -> dict[str, str]:
    """Split delimiter-separated shell output into ``{section name: text}``."""
    matches = list(_SECTION_RE.finditer(output))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(output)
        sections[match.group(1)] = output[match.end() : end].strip()
    return sections


def parse_active_input(text: str) -> str | None:
    """Return the input ID of the main TV session from ``dumpsys tv_input`` output.

    ``mainSessionToken`` is matched against the ``sessionToken`` of the entries in
    ``sessionStateMap``. Returns None for a ``null`` token or when nothing matches.
    """
    main = _MAIN_TOKEN_RE.search(text)
    map_start = _SESSION_MAP_RE.search(text)
    if main is None or map_start is None:
        return None
    entry: dict[str, str] = {}
    for line in text[map_start.end() :].splitlines():
        input_match = _ENTRY_INPUT_RE.match(line)
        token_match = _ENTRY_TOKEN_RE.match(line)
        if input_match is not None:
            key, value = "input", input_match.group(1)
        elif token_match is not None:
            key, value = "token", token_match.group(1)
        else:
            continue
        if key in entry:
            entry = {}
        entry[key] = value
        if entry.get("token") == main.group(1) and "input" in entry:
            return entry["input"]
    return None


def parse_input_states(text: str) -> dict[str, int]:
    """Return ``{input_id: state_code}`` from the ``inputMap`` of ``dumpsys tv_input``.

    Android ``TvInputManager`` state codes: ``0`` = ``INPUT_STATE_CONNECTED``
    (active signal), ``1`` = ``INPUT_STATE_CONNECTED_STANDBY``, ``2`` =
    ``INPUT_STATE_DISCONNECTED``.
    """
    return {match.group(1): int(match.group(2)) for match in _INPUT_STATE_RE.finditer(text)}


def parse_stream_music(text: str) -> tuple[int | None, bool | None]:
    """Return ``(volume, muted)`` of ``STREAM_MUSIC`` from ``dumpsys audio`` output."""
    block = _STREAM_MUSIC_RE.search(text)
    if block is None:
        return None, None
    volume = _STREAM_VOLUME_RE.search(block.group(1))
    muted = _MUTED_RE.search(block.group(1))
    return (
        int(volume.group(1)) if volume else None,
        muted.group(1).lower() == "true" if muted else None,
    )


_IDENTIFY_SECTIONS = (
    _section("serial", "getprop ro.serialno"),
    _section("model", "getprop ro.product.model"),
    _section("product_name", "getprop ro.product.productName"),
    _section("release", "getprop ro.build.version.release"),
    _section("hardware", "getprop ro.hardware"),
    _section("client_type_product", "getprop ro.product.clientType"),
    _section("client_type_boot", "getprop ro.boot.client_type"),
    _section("client_type", "getprop persist.sys.client_type"),
    _section("client_type_ro", "getprop ro.tcl.client_type"),
    _section("eth0", "ip addr show eth0"),
    _section("wlan0", "ip addr show wlan0"),
    _section("inputs", "dumpsys tv_input"),
)
_IDENTIFY_COMMAND = "; ".join(_IDENTIFY_SECTIONS)


def _build_poll_command(profile: DeviceProfile) -> str:
    """Build the bundled single-shell poll command for ``profile``.

    Wakefulness is always read; the verified Binder getters only run while the TV is
    awake (they are pointless, and may block, in standby).
    """
    parts = [
        "W=$(" + _WAKEFULNESS_COMMAND + ")",
        f"echo {_marker('wake')}",
        'echo "$W"',
    ]
    getters = [
        _section(
            f"set_{spec.key}",
            build_service_call(spec.service, spec.getter_tx, *spec.getter_args),
        )
        for spec in profile.verified_settings()
    ]
    if profile.poll_active_input:
        getters.append(_section("input", "dumpsys tv_input"))
    if profile.poll_audio:
        getters.append(_section("audio", _STREAM_MUSIC_COMMAND))
    if profile.vrr_refresh_rate_tx is not None:
        getters.append(
            _section("vrr", build_service_call(_DISPLAY_SERVICE, profile.vrr_refresh_rate_tx))
        )
    if getters:
        parts.append('case "$W" in *Awake*|*Dreaming*) ' + "; ".join(getters) + ";; esac")
    return "; ".join(parts)


def _decode_value(spec: SettingSpec, value: int) -> int | bool:
    """Convert a raw int32 into the value type of ``spec``."""
    if spec.kind is SettingKind.BOOL:
        return value != 0
    return value


def _encode_value(spec: SettingSpec, value: int | bool) -> int:
    """Validate ``value`` against ``spec`` and convert it to the raw int32."""
    if spec.kind is SettingKind.BOOL:
        if isinstance(value, bool) or value in (0, 1):
            return int(value)
        raise ValueError(f"{spec.key} expects a boolean")
    if isinstance(value, bool):
        raise ValueError(f"{spec.key} expects an integer, not a boolean")
    low, high = spec.min_value, spec.max_value
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{spec.key} must be between {low} and {high}")
    if spec.enum_map and value not in spec.enum_map:
        raise ValueError(f"{spec.key} must be one of {sorted(spec.enum_map)}")
    return value


def _extract_mac(text: str) -> tuple[str, bool] | None:
    """Return ``(mac, interface_is_up)`` from ``ip addr show`` output."""
    match = _LINK_ETHER_RE.search(text)
    if match is None:
        return None
    mac = normalize_mac(match.group(1))
    if mac == _ZERO_MAC:
        return None
    is_up = "LOWER_UP" in text or _INTERFACE_UP_RE.search(text) is not None
    return mac, is_up


def _select_mac(sections: dict[str, str]) -> str | None:
    """Prefer an interface that is up (eth0 before wlan0), else any known MAC."""
    candidates: list[tuple[str, bool]] = []
    for name in ("eth0", "wlan0"):
        found = _extract_mac(sections.get(name, ""))
        if found is not None:
            candidates.append(found)
    for mac, is_up in candidates:
        if is_up:
            return mac
    return candidates[0][0] if candidates else None


def _parse_inputs(text: str, known: tuple[InputSource, ...]) -> tuple[InputSource, ...]:
    """Extract hardware inputs from ``dumpsys tv_input`` output."""
    known_by_id = {source.input_id: source for source in known}
    found: dict[str, tuple[int, InputSource]] = {}
    for match in _INPUT_ID_RE.finditer(text):
        input_id = match.group(1)
        if input_id in found:
            continue
        source = known_by_id.get(input_id)
        if source is None:
            if "Tuner" in input_id:
                source = InputSource(input_id, "Live TV", is_tuner=True)
            else:
                source = InputSource(input_id, f"Input HW{match.group(2)}")
        found[input_id] = (int(match.group(2)), source)
    ordered = sorted(found.values(), key=lambda item: (item[1].is_tuner, item[0]))
    return tuple(source for _, source in ordered)


def _clean(value: str | None) -> str | None:
    """Return ``value`` stripped, or None if empty."""
    if value is None:
        return None
    return value.strip() or None


class TclTvClient:
    """Async client for one TCL TV; independent of every other instance."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        mac: str | None = None,
        broadcast_ip: str = "255.255.255.255",
        transport: ShellTransport | None = None,
        profile: DeviceProfile | None = None,
        *,
        adb_key_path: str | None = None,
    ) -> None:
        """Create a client; ``transport`` defaults to a new :class:`AdbTransport`.

        If ``profile`` is given it is pinned; otherwise :meth:`async_identify` selects
        a matching profile (until then the generic profile is active).
        """
        self._host = host
        self._port = port
        self._mac = normalize_mac(mac) if mac else None
        self._broadcast_ip = broadcast_ip
        if transport is None:
            transport = AdbTransport(host, port, adb_key_path=adb_key_path)
        self._transport: ShellTransport = transport
        self._profile = profile if profile is not None else GENERIC_ANDROID_TV_PROFILE
        self._profile_pinned = profile is not None
        self._identity: DeviceIdentity | None = None
        self._op_lock = asyncio.Lock()
        self._waking = False

    @property
    def host(self) -> str:
        """Host name or IP address of the TV."""
        return self._host

    @property
    def port(self) -> int:
        """ADB port of the TV."""
        return self._port

    @property
    def mac(self) -> str | None:
        """MAC address used for Wake-on-LAN (configured or learned by identify)."""
        return self._mac

    @property
    def profile(self) -> DeviceProfile:
        """The active device profile of this client."""
        return self._profile

    @property
    def identity(self) -> DeviceIdentity | None:
        """The result of the last :meth:`async_identify`, if any."""
        return self._identity

    @property
    def is_connected(self) -> bool:
        """Whether the transport currently holds a connection."""
        return self._transport.is_connected

    async def __aenter__(self) -> TclTvClient:
        """Connect when used as an async context manager."""
        await self.async_connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the connection when leaving the context."""
        await self.async_close()

    async def async_connect(self) -> None:
        """Open the connection to the TV."""
        await self._transport.async_connect()

    async def async_close(self) -> None:
        """Close the connection to the TV."""
        await self._transport.async_close()

    async def _run(self, command: str, command_timeout: float | None = None) -> str:
        if not self._transport.is_connected:
            await self._transport.async_connect()
        return await self._transport.async_shell(command, command_timeout)

    # ------------------------------------------------------------------ identify

    async def async_identify(self) -> DeviceIdentity:
        """Read device identity and inputs; select a profile unless one is pinned."""
        output = await self._run(_IDENTIFY_COMMAND, _IDENTIFY_TIMEOUT)
        sections = _split_sections(output)
        client_type = None
        for name in ("client_type_product", "client_type_boot", "client_type", "client_type_ro"):
            client_type = _clean(sections.get(name))
            if client_type is not None:
                break
        hardware = _clean(sections.get("hardware"))
        android_version = _clean(sections.get("release"))
        profile = self._profile
        if not self._profile_pinned:
            profile = resolve_profile(client_type, hardware, android_version)
        inputs = _parse_inputs(sections.get("inputs", ""), profile.default_inputs)
        identity = DeviceIdentity(
            serial=_clean(sections.get("serial")),
            model=_clean(sections.get("product_name")) or _clean(sections.get("model")),
            client_type=client_type,
            hardware=hardware,
            android_version=android_version,
            mac=_select_mac(sections),
            inputs=inputs or profile.default_inputs,
        )
        self._profile = profile
        self._identity = identity
        if self._mac is None:
            self._mac = identity.mac
        return identity

    # ---------------------------------------------------------------------- poll

    async def async_poll_state(self) -> TclTvState:
        """Poll power state and verified settings with a single shell call.

        An unreachable TV is reported as ``PowerState.OFF`` with ``is_reachable=False``
        instead of raising. While :meth:`async_power_on` is running the TV is
        reported as ``PowerState.WAKING`` without touching the connection.
        """
        if self._waking:
            return TclTvState(power=PowerState.WAKING, is_reachable=False)
        profile = self._profile
        try:
            output = await self._run(_build_poll_command(profile), _POLL_TIMEOUT)
        except TvUnreachableError:
            return TclTvState(power=PowerState.OFF, is_reachable=False)
        sections = _split_sections(output)
        match = _WAKEFULNESS_RE.search(sections.get("wake", ""))
        wakefulness = match.group(1) if match else None
        power = PowerState.ON if wakefulness in _AWAKE_STATES else PowerState.STANDBY
        settings: dict[str, int | bool] = {}
        backlight: int | None = None
        active_input: str | None = None
        input_signal: bool | None = None
        volume: int | None = None
        is_muted: bool | None = None
        vrr_refresh_rate: float | None = None
        if power is PowerState.ON:
            input_dump = sections.get("input", "")
            active_input = parse_active_input(input_dump)
            if active_input is not None:
                input_states = parse_input_states(input_dump)
                state_code = input_states.get(active_input)
                if state_code is not None:
                    input_signal = state_code == 0
            volume, is_muted = parse_stream_music(sections.get("audio", ""))
            vrr_refresh_rate = self._parse_vrr(sections.get("vrr"))
            for spec in profile.verified_settings():
                raw = sections.get(f"set_{spec.key}")
                if raw is None:
                    continue
                try:
                    value = parse_parcel_int32(raw)
                except BinderTransactionError as err:
                    _LOGGER.debug("Could not read %s: %s", spec.key, err)
                    continue
                settings[spec.key] = _decode_value(spec, value)
                if spec.key == "backlight":
                    backlight = value
        return TclTvState(
            power=power,
            is_reachable=True,
            wakefulness=wakefulness,
            backlight=backlight,
            active_input=active_input,
            input_signal=input_signal,
            volume=volume,
            is_muted=is_muted,
            vrr_refresh_rate=vrr_refresh_rate,
            settings=settings,
        )

    @staticmethod
    def _parse_vrr(raw: str | None) -> float | None:
        if raw is None:
            return None
        try:
            return parse_parcel_float32(raw)
        except BinderTransactionError as err:
            _LOGGER.debug("Could not read VRR refresh rate: %s", err)
            return None

    # --------------------------------------------------------------------- power

    async def async_power_off(self) -> None:
        """Put the TV into (network) standby via the sleep keyevent."""
        async with self._op_lock:
            await self.async_send_keyevent(self._profile.sleep_keyevent)

    async def async_power_on(self, wake_timeout: float = 25.0, poll_interval: float = 1.5) -> bool:
        """Wake the TV: Wake-on-LAN, wait for ADB, then wakeup keyevent if needed.

        Returns True if the TV reports an awake state within the time budget.
        """
        async with self._op_lock:
            self._waking = True
            try:
                return await self._power_on(wake_timeout, poll_interval)
            finally:
                self._waking = False

    async def _power_on(self, wake_timeout: float, poll_interval: float) -> bool:
        loop = asyncio.get_running_loop()
        if self._transport.is_connected and await self._read_wakefulness_quiet() in _AWAKE_STATES:
            return True
        if self._mac is not None:
            try:
                await async_send_wol(self._mac, self._broadcast_ip)
            except OSError as err:
                _LOGGER.warning("Wake-on-LAN packet could not be sent: %s", err)
        deadline = loop.time() + wake_timeout
        reached, wakefulness = await self._wait_reachable(deadline, poll_interval)
        if not reached:
            return False
        if wakefulness in _AWAKE_STATES:
            return True
        await self.async_send_keyevent(self._profile.wakeup_keyevent)
        grace = min(max(wake_timeout, poll_interval), _POST_KEY_GRACE)
        return await self._wait_awake(loop.time() + grace, poll_interval)

    async def _read_wakefulness(self) -> str | None:
        output = await self._run(_WAKEFULNESS_COMMAND, _POLL_TIMEOUT)
        match = _WAKEFULNESS_RE.search(output)
        return match.group(1) if match else None

    async def _read_wakefulness_quiet(self) -> str | None:
        try:
            return await self._read_wakefulness()
        except TvUnreachableError:
            return None

    async def _wait_reachable(
        self, deadline: float, poll_interval: float
    ) -> tuple[bool, str | None]:
        """Reconnect until the TV answers or ``deadline`` passes."""
        loop = asyncio.get_running_loop()
        while True:
            remaining = max(deadline - loop.time(), _MIN_ATTEMPT_TIMEOUT)
            try:
                wakefulness = await asyncio.wait_for(self._read_wakefulness(), timeout=remaining)
                return True, wakefulness
            except (TvUnreachableError, TimeoutError):
                _LOGGER.debug("TV not reachable yet, retrying")
            if loop.time() >= deadline:
                return False, None
            await asyncio.sleep(min(poll_interval, max(deadline - loop.time(), 0.0)))

    async def _wait_awake(self, deadline: float, poll_interval: float) -> bool:
        """Poll the wakefulness until it is awake or ``deadline`` passes."""
        loop = asyncio.get_running_loop()
        while True:
            if await self._read_wakefulness_quiet() in _AWAKE_STATES:
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(min(poll_interval, max(deadline - loop.time(), 0.0)))

    # ------------------------------------------------------------------- control

    async def async_send_keyevent(self, keycode: int) -> None:
        """Send an Android keyevent."""
        if isinstance(keycode, bool) or not 0 < keycode <= _MAX_KEYCODE:
            raise ValueError(f"invalid keycode: {keycode!r}")
        await self._run(f"input keyevent {keycode}")

    async def async_select_input(self, input_id: str) -> None:
        """Switch to an HDMI passthrough input or the tuner."""
        if not input_id.strip():
            raise ValueError("input_id must not be empty")
        encoded = quote(input_id, safe="")
        uri = _TUNER_URI if self._is_tuner(input_id) else f"{_PASSTHROUGH_URI}/{encoded}"
        output = await self._run(f"{_AM_VIEW} {uri}")
        if "Error:" in output or "Exception" in output:
            raise TeleQontrolError(f"could not switch input: {' '.join(output.split())[:80]}")

    def _is_tuner(self, input_id: str) -> bool:
        inputs = self._identity.inputs if self._identity is not None else ()
        for source in (*inputs, *self._profile.default_inputs):
            if source.input_id == input_id:
                return source.is_tuner
        return "TunerInputService" in input_id

    # ------------------------------------------------------------------ settings

    def _spec(self, key: str) -> SettingSpec:
        spec = self._profile.settings.get(key)
        if spec is None:
            raise UnsupportedFeatureError(
                f"setting {key!r} is not supported by profile {self._profile.profile_id!r}"
            )
        return spec

    async def async_read_setting_raw(self, key: str) -> str:
        """Run the getter of ``key`` and return the raw ``service call`` output."""
        spec = self._spec(key)
        command = build_service_call(spec.service, spec.getter_tx, *spec.getter_args)
        return await self._run(command)

    async def async_get_setting(self, key: str) -> int | bool:
        """Read a setting; unverified getters may be read (reads are side-effect free)."""
        spec = self._spec(key)
        raw = await self.async_read_setting_raw(key)
        return _decode_value(spec, parse_parcel_int32(raw))

    async def async_set_setting(
        self, key: str, value: int | bool, *, allow_unverified: bool = False
    ) -> bool:
        """Write a setting and return the Binder boolean result.

        Raises:
            UnsupportedFeatureError: unknown or read-only setting, or an unverified
                setting without ``allow_unverified=True``.
            ValueError: ``value`` is outside the allowed range.
        """
        spec = self._spec(key)
        if spec.setter_tx is None:
            raise UnsupportedFeatureError(f"setting {key!r} is read-only")
        if not spec.verified and not allow_unverified:
            raise UnsupportedFeatureError(
                f"setting {key!r} is not verified on a real device yet; "
                "pass allow_unverified=True to write it anyway"
            )
        raw_value = _encode_value(spec, value)
        command = build_service_call(
            spec.service,
            spec.setter_tx,
            *spec.setter_prefix_args,
            raw_value,
            *spec.setter_suffix_args,
        )
        return parse_parcel_bool(await self._run(command))

    async def async_set_backlight(self, level: int) -> bool:
        """Set the backlight (0..100) via ``tcl_tv_display`` TX 100."""
        return await self.async_set_setting("backlight", level)

    # -------------------------------------------------------------------- volume

    async def _media_volume(self, *args: str) -> None:
        command = f"cmd media_session volume --stream {_MUSIC_STREAM} {' '.join(args)}"
        output = await self._run(command)
        if "Error" in output or "Exception" in output:
            raise TeleQontrolError(f"could not change volume: {' '.join(output.split())[:80]}")

    async def async_set_volume(self, level: int) -> None:
        """Set the music stream volume (0..100).

        Reads the current ``STREAM_MUSIC`` level and steps to ``level`` using
        batched ``input keyevent`` calls (24/25), because TCL Android 14
        silently ignores ``cmd media_session volume --set``. Falls back to
        ``cmd media_session volume --set`` only if the current level cannot be
        read.
        """
        if isinstance(level, bool) or not isinstance(level, int):
            raise ValueError("volume must be an integer")
        if not 0 <= level <= _MAX_VOLUME:
            raise ValueError(f"volume must be between 0 and {_MAX_VOLUME}")
        async with self._op_lock:
            current, _ = parse_stream_music(await self._run(_STREAM_MUSIC_COMMAND, _POLL_TIMEOUT))
            if current is None:
                await self._media_volume("--set", str(level))
                return
            delta = level - current
            if delta == 0:
                return
            keycode = _KEYCODE_VOLUME_UP if delta > 0 else _KEYCODE_VOLUME_DOWN
            remaining = abs(delta)
            while remaining > 0:
                batch = min(remaining, _VOLUME_STEP_CHUNK)
                keys = " ".join([str(keycode)] * batch)
                await self._run(f"input keyevent {keys}")
                remaining -= batch

    async def async_set_mute(self, muted: bool) -> None:
        """Mute or unmute the music stream.

        Checks the current ``STREAM_MUSIC`` mute state and sends
        ``KEYCODE_VOLUME_MUTE`` (164) when a change is needed, falling back to
        ``cmd media_session volume --adj`` if the current state is unavailable.
        """
        async with self._op_lock:
            _, current_muted = parse_stream_music(
                await self._run(_STREAM_MUSIC_COMMAND, _POLL_TIMEOUT)
            )
            if current_muted is None:
                await self._media_volume("--adj", "mute" if muted else "unmute")
                return
            if current_muted != muted:
                await self.async_send_keyevent(_KEYCODE_VOLUME_MUTE)

    async def async_mute_toggle(self) -> None:
        """Toggle mute via the volume-mute keyevent."""
        await self.async_send_keyevent(_KEYCODE_VOLUME_MUTE)
