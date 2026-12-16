"""Lightweight Home Assistant stubs for offline tests.

The real ``homeassistant`` package is far too heavy for CI. This module registers
small but behaviourally faithful replacements in ``sys.modules`` (config entries, flow
manager, data update coordinator, entity base classes, ...) so the integration code can
be exercised end to end. :func:`install` is called from ``tests/ha/conftest.py`` only,
hence the protocol-core tests (``tests/api``) keep running without any HA import.

Deliberate simplifications: no debouncer (``async_request_refresh`` refreshes at once),
no timers (tests read ``coordinator.update_interval`` instead), no entity/device
registry (entities are collected in ``hass.platform_entities``).
"""

from __future__ import annotations

import asyncio
import enum
import importlib
import os
import sys
import types
import uuid
from collections.abc import Callable, Coroutine, Mapping
from types import MappingProxyType
from typing import Any, TypedDict, TypeVar

import voluptuous as vol

_T = TypeVar("_T")
UNDEFINED: Any = object()

# --------------------------------------------------------------------- exceptions


class HomeAssistantError(Exception):
    """Base error carrying translation metadata like the real one."""

    def __init__(
        self,
        *args: Any,
        translation_domain: str | None = None,
        translation_key: str | None = None,
        translation_placeholders: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class ServiceValidationError(HomeAssistantError):
    """Invalid service call data."""


class ConfigEntryError(HomeAssistantError):
    """Setup error."""


class ConfigEntryNotReady(ConfigEntryError):
    """Setup should be retried later."""


class ConfigEntryAuthFailed(ConfigEntryError):
    """Credentials rejected."""


class UpdateFailed(Exception):
    """Raised by coordinators when an update failed."""


class UnknownEntry(KeyError):
    """Unknown config entry."""


class AbortFlow(Exception):
    """Abort the running flow."""

    def __init__(self, reason: str, description_placeholders: Mapping[str, str] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.description_placeholders = description_placeholders


class InvalidData(Exception):
    """Form input rejected by the step schema."""


# -------------------------------------------------------------------------- core


def callback(func: Callable[..., Any]) -> Callable[..., Any]:
    """Mark a function as event-loop safe (identity in the stub)."""
    return func


class _Config:
    def __init__(self, config_dir: str) -> None:
        self.config_dir = config_dir

    def path(self, *parts: str) -> str:
        return os.path.join(self.config_dir, *parts)


class ServiceNotFound(HomeAssistantError):
    """Called a service that is not registered."""


class ServiceCall:
    """Data of one service invocation (``hass`` like in recent Home Assistant)."""

    def __init__(
        self, hass: HomeAssistant, domain: str, service: str, data: Mapping[str, Any]
    ) -> None:
        self.hass = hass
        self.domain = domain
        self.service = service
        self.data: Mapping[str, Any] = MappingProxyType(dict(data))


class ServiceRegistry:
    """``hass.services``: register, remove and call domain actions."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._services: dict[str, dict[str, tuple[Callable[..., Any], vol.Schema | None]]] = {}
        self.register_calls = 0

    def async_register(
        self,
        domain: str,
        service: str,
        service_func: Callable[[ServiceCall], Coroutine[Any, Any, None]],
        schema: vol.Schema | None = None,
    ) -> None:
        self.register_calls += 1
        self._services.setdefault(domain, {})[service] = (service_func, schema)

    def async_remove(self, domain: str, service: str) -> None:
        self._services.get(domain, {}).pop(service, None)
        if not self._services.get(domain):
            self._services.pop(domain, None)

    def has_service(self, domain: str, service: str) -> bool:
        return service in self._services.get(domain, {})

    def async_services_for_domain(self, domain: str) -> list[str]:
        return sorted(self._services.get(domain, {}))

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: Mapping[str, Any] | None = None,
        blocking: bool = False,
    ) -> None:
        try:
            func, schema = self._services[domain][service]
        except KeyError:
            raise ServiceNotFound(f"{domain}.{service}") from None
        data = dict(service_data or {})
        if schema is not None:
            data = schema(data)  # raises vol.Invalid like the real service helper
        await func(ServiceCall(self._hass, domain, service, data))


class DeviceEntry:
    """Device registry entry (only what the integration resolves)."""

    def __init__(self, device_id: str, config_entries: set[str], identifiers: set[Any]) -> None:
        self.id = device_id
        self.config_entries = config_entries
        self.identifiers = identifiers


class DeviceRegistry:
    """Minimal ``DeviceRegistry``: ``device_id -> config_entries`` resolution."""

    def __init__(self) -> None:
        self.devices: dict[str, DeviceEntry] = {}

    def async_get_or_create(
        self, *, config_entry_id: str, identifiers: set[tuple[str, str]], **_kwargs: Any
    ) -> DeviceEntry:
        for device in self.devices.values():
            if device.identifiers & identifiers:
                device.config_entries.add(config_entry_id)
                return device
        device = DeviceEntry(uuid.uuid4().hex, {config_entry_id}, set(identifiers))
        self.devices[device.id] = device
        return device

    def async_get(self, device_id: str) -> DeviceEntry | None:
        return self.devices.get(device_id)


REDACTED = "**REDACTED**"


def async_redact_data[T](data: _T, to_redact: Any) -> _T:
    """Replace the values of ``to_redact`` keys at any depth (like the real helper)."""
    if not isinstance(data, (dict, MappingProxyType)):
        if isinstance(data, list):
            return [async_redact_data(item, to_redact) for item in data]  # type: ignore[return-value]
        return data
    redacted: dict[Any, Any] = dict(data)
    for key, value in redacted.items():
        if key in to_redact:
            redacted[key] = REDACTED
        elif isinstance(value, (dict, MappingProxyType, list)):
            redacted[key] = async_redact_data(value, to_redact)
    return redacted  # type: ignore[return-value]


class ConfigEntryState(enum.StrEnum):
    """Subset of the real state machine."""

    NOT_LOADED = "not_loaded"
    LOADED = "loaded"
    SETUP_RETRY = "setup_retry"
    SETUP_ERROR = "setup_error"


class ConfigEntry[T]:
    """Config entry with immutable data/options and the typed ``runtime_data``."""

    runtime_data: _T

    def __init__(
        self,
        *,
        domain: str,
        title: str,
        data: Mapping[str, Any],
        options: Mapping[str, Any] | None = None,
        unique_id: str | None = None,
        entry_id: str | None = None,
        source: str = "user",
    ) -> None:
        self.entry_id = entry_id or uuid.uuid4().hex
        self.domain = domain
        self.title = title
        self.data: Mapping[str, Any] = MappingProxyType(dict(data))
        self.options: Mapping[str, Any] = MappingProxyType(dict(options or {}))
        self.unique_id = unique_id
        self.source = source
        self.state = ConfigEntryState.NOT_LOADED
        self.update_listeners: list[Callable[..., Coroutine[Any, Any, None]]] = []
        self._on_unload: list[Callable[[], Any]] = []

    def add_update_listener(self, listener: Callable[..., Coroutine[Any, Any, None]]) -> Callable:
        self.update_listeners.append(listener)

        def remove() -> None:
            if listener in self.update_listeners:
                self.update_listeners.remove(listener)

        return remove

    def async_on_unload(self, func: Callable[[], Any]) -> None:
        self._on_unload.append(func)

    async def run_unload_callbacks(self) -> None:
        callbacks, self._on_unload = self._on_unload, []
        for func in callbacks:
            result = func()
            if asyncio.iscoroutine(result):
                await result


class _EntityAdder:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry[Any], platform: str) -> None:
        self._hass = hass
        self._entry = entry
        self._platform = platform

    def __call__(self, new_entities: list[Entity], update_before_add: bool = False) -> None:
        bucket = self._hass.platform_entities.setdefault((self._entry.entry_id, self._platform), [])
        for entity in new_entities:
            entity.hass = self._hass
            entity.platform_name = self._platform
            bucket.append(entity)
            self._hass.async_create_task(entity.async_added_to_hass())


class ConfigEntries:
    """Config entry manager including a simplified setup/unload/reload cycle."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._entries: dict[str, ConfigEntry[Any]] = {}
        self._reload_locks: dict[str, asyncio.Lock] = {}
        self.flow = FlowManager(hass)
        self.options = OptionsFlowManager(hass)

    def async_add(self, entry: ConfigEntry[Any]) -> None:
        self._entries[entry.entry_id] = entry

    def async_entries(self, domain: str | None = None) -> list[ConfigEntry[Any]]:
        return [e for e in self._entries.values() if domain is None or e.domain == domain]

    def async_get_known_entry(self, entry_id: str) -> ConfigEntry[Any]:
        try:
            return self._entries[entry_id]
        except KeyError:
            raise UnknownEntry(entry_id) from None

    def async_update_entry(
        self,
        entry: ConfigEntry[Any],
        *,
        data: Mapping[str, Any] = UNDEFINED,
        options: Mapping[str, Any] = UNDEFINED,
        title: str = UNDEFINED,
        unique_id: str | None = UNDEFINED,
    ) -> bool:
        changed = False
        if data is not UNDEFINED and dict(data) != dict(entry.data):
            entry.data = MappingProxyType(dict(data))
            changed = True
        if options is not UNDEFINED and dict(options) != dict(entry.options):
            entry.options = MappingProxyType(dict(options))
            changed = True
        if title is not UNDEFINED and title != entry.title:
            entry.title = title
            changed = True
        if unique_id is not UNDEFINED and unique_id != entry.unique_id:
            entry.unique_id = unique_id
            changed = True
        if changed:
            for listener in list(entry.update_listeners):
                self.hass.async_create_task(listener(self.hass, entry))
        return changed

    def _integration(self, entry: ConfigEntry[Any]) -> types.ModuleType:
        return importlib.import_module(f"custom_components.{entry.domain}")

    async def async_setup(self, entry_id: str) -> bool:
        entry = self.async_get_known_entry(entry_id)
        integration = self._integration(entry)
        try:
            ok = await integration.async_setup_entry(self.hass, entry)
        except ConfigEntryNotReady:
            entry.state = ConfigEntryState.SETUP_RETRY
            return False
        except Exception:
            entry.state = ConfigEntryState.SETUP_ERROR
            raise
        entry.state = ConfigEntryState.LOADED if ok else ConfigEntryState.SETUP_ERROR
        return bool(ok)

    async def async_forward_entry_setups(
        self, entry: ConfigEntry[Any], platforms: list[str]
    ) -> None:
        for platform in platforms:
            module = importlib.import_module(f"custom_components.{entry.domain}.{platform}")
            adder = _EntityAdder(self.hass, entry, platform)
            await module.async_setup_entry(self.hass, entry, adder)

    async def async_unload_platforms(self, entry: ConfigEntry[Any], platforms: list[str]) -> bool:
        for platform in platforms:
            for entity in self.hass.platform_entities.pop((entry.entry_id, platform), []):
                await entity.async_will_remove_from_hass()
        return True

    async def async_unload(self, entry_id: str) -> bool:
        entry = self.async_get_known_entry(entry_id)
        if entry.state is not ConfigEntryState.LOADED:
            return True
        ok = await self._integration(entry).async_unload_entry(self.hass, entry)
        if ok:
            await entry.run_unload_callbacks()
            entry.state = ConfigEntryState.NOT_LOADED
        return bool(ok)

    async def async_reload(self, entry_id: str) -> bool:
        """Unload and set up again; reloads of one entry never run concurrently."""
        lock = self._reload_locks.setdefault(entry_id, asyncio.Lock())
        async with lock:
            await self.async_unload(entry_id)
            return await self.async_setup(entry_id)

    def async_schedule_reload(self, entry: ConfigEntry[Any]) -> None:
        """Reload ``entry`` in the background if it is currently loaded."""
        if entry.state is ConfigEntryState.LOADED:
            self.hass.async_create_task(self.async_reload(entry.entry_id))


class HomeAssistant:
    """Minimal core object."""

    def __init__(self, config_dir: str) -> None:
        self.config = _Config(config_dir)
        self.data: dict[str, Any] = {}
        self.platform_entities: dict[tuple[str, str], list[Entity]] = {}
        self.executor_jobs: list[str] = []
        self._tasks: list[asyncio.Future[Any]] = []
        self.config_entries = ConfigEntries(self)
        self.services = ServiceRegistry(self)
        self.device_registry = DeviceRegistry()

    async def async_add_executor_job(self, target: Callable[..., _T], *args: Any) -> _T:
        self.executor_jobs.append(getattr(target, "__name__", repr(target)))
        return target(*args)

    def async_create_task(self, coro: Coroutine[Any, Any, _T]) -> asyncio.Future[_T]:
        task = asyncio.ensure_future(coro)
        self._tasks.append(task)
        return task

    async def async_block_till_done(self) -> None:
        while self._tasks:
            tasks, self._tasks = self._tasks, []
            await asyncio.gather(*tasks)

    def entities(self, entry: ConfigEntry[Any], platform: str) -> list[Any]:
        """Test helper: entities of ``platform`` created for ``entry``."""
        return self.platform_entities.get((entry.entry_id, platform), [])


# -------------------------------------------------------------------- entities


class EntityCategory(enum.StrEnum):
    CONFIG = "config"
    DIAGNOSTIC = "diagnostic"


class DeviceInfo(TypedDict, total=False):
    """Device description (a plain dict, like the real TypedDict)."""

    identifiers: set[tuple[str, str]]
    connections: set[tuple[str, str]]
    name: str
    manufacturer: str
    model: str | None
    sw_version: str | None
    hw_version: str | None


class Entity:
    """Entity base with the ``_attr_*`` convention of the real class."""

    _attr_has_entity_name = False
    _attr_name: Any = UNDEFINED
    _attr_unique_id: str | None = None
    _attr_device_info: DeviceInfo | None = None
    _attr_translation_key: str | None = None
    _attr_entity_category: EntityCategory | None = None
    _attr_device_class: Any = None
    _attr_available = True
    hass: HomeAssistant | None = None
    platform_name: str | None = None
    state_writes = 0

    @property
    def unique_id(self) -> str | None:
        return self._attr_unique_id

    @property
    def device_info(self) -> DeviceInfo | None:
        return self._attr_device_info

    @property
    def has_entity_name(self) -> bool:
        return self._attr_has_entity_name

    @property
    def name(self) -> Any:
        return self._attr_name

    @property
    def translation_key(self) -> str | None:
        return self._attr_translation_key

    @property
    def entity_category(self) -> EntityCategory | None:
        return self._attr_entity_category

    @property
    def device_class(self) -> Any:
        return self._attr_device_class

    @property
    def available(self) -> bool:
        return self._attr_available

    def async_write_ha_state(self) -> None:
        self.state_writes += 1

    async def async_added_to_hass(self) -> None:
        """Entity was added."""

    async def async_will_remove_from_hass(self) -> None:
        """Entity is about to be removed."""


# -------------------------------------------------------------------- coordinator


class DataUpdateCoordinator[T]:
    """Coordinator without timers/debouncer; refreshes run synchronously on request."""

    def __init__(
        self,
        hass: HomeAssistant,
        logger: Any,
        *,
        config_entry: ConfigEntry[Any] | None = None,
        name: str,
        update_interval: Any = None,
        update_method: Any = None,
        setup_method: Any = None,
        request_refresh_debouncer: Any = None,
        always_update: bool = True,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.config_entry = config_entry
        self.name = name
        self.update_interval = update_interval
        self.data: Any = None
        self.last_update_success = True
        self.last_exception: BaseException | None = None
        self.refresh_count = 0
        self.shutdown_called = False
        self._listeners: list[Callable[[], None]] = []

    def async_add_listener(
        self, update_callback: Callable[[], None], context: Any = None
    ) -> Callable[[], None]:
        self._listeners.append(update_callback)

        def remove() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return remove

    def async_update_listeners(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()

    async def _async_update_data(self) -> _T:
        raise NotImplementedError

    async def async_refresh(self) -> None:
        self.refresh_count += 1
        try:
            self.data = await self._async_update_data()
            self.last_update_success = True
            self.last_exception = None
        except Exception as err:
            self.last_update_success = False
            self.last_exception = err
        self.async_update_listeners()

    async def async_request_refresh(self) -> None:
        await self.async_refresh()

    async def async_config_entry_first_refresh(self) -> None:
        await self.async_refresh()
        if not self.last_update_success:
            raise ConfigEntryNotReady(str(self.last_exception)) from self.last_exception

    def async_set_updated_data(self, data: _T) -> None:
        self.data = data
        self.last_update_success = True
        self.async_update_listeners()

    async def async_shutdown(self) -> None:
        self.shutdown_called = True
        self._listeners.clear()


_CoordT = TypeVar("_CoordT", bound=DataUpdateCoordinator[Any])


class CoordinatorEntity[CoordT: DataUpdateCoordinator[Any]](Entity):
    """Entity that mirrors a coordinator."""

    def __init__(self, coordinator: _CoordT, context: Any = None) -> None:
        self.coordinator = coordinator
        self._remove_listener: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    async def async_added_to_hass(self) -> None:
        self._remove_listener = self.coordinator.async_add_listener(self._handle_coordinator_update)

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()


# --------------------------------------------------------------------- platforms


class MediaPlayerState(enum.StrEnum):
    OFF = "off"
    ON = "on"
    IDLE = "idle"
    PLAYING = "playing"


class MediaPlayerDeviceClass(enum.StrEnum):
    TV = "tv"
    SPEAKER = "speaker"


class MediaPlayerEntityFeature(enum.IntFlag):
    VOLUME_SET = 4
    VOLUME_MUTE = 8
    TURN_ON = 128
    TURN_OFF = 256
    VOLUME_STEP = 1024
    SELECT_SOURCE = 2048


class MediaPlayerEntity(Entity):
    _attr_supported_features = MediaPlayerEntityFeature(0)

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        return self._attr_supported_features


class NumberMode(enum.StrEnum):
    AUTO = "auto"
    BOX = "box"
    SLIDER = "slider"


class NumberEntity(Entity):
    _attr_native_min_value: float = 0.0
    _attr_native_max_value: float = 100.0
    _attr_native_step: float | None = None
    _attr_native_unit_of_measurement: str | None = None
    _attr_mode = NumberMode.AUTO

    @property
    def native_min_value(self) -> float:
        return self._attr_native_min_value

    @property
    def native_max_value(self) -> float:
        return self._attr_native_max_value

    @property
    def native_step(self) -> float | None:
        return self._attr_native_step

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._attr_native_unit_of_measurement

    @property
    def mode(self) -> NumberMode:
        return self._attr_mode


class SelectEntity(Entity):
    _attr_options: list[str] = []  # noqa: RUF012
    _attr_current_option: str | None = None

    @property
    def options(self) -> list[str]:
        return self._attr_options

    @property
    def current_option(self) -> str | None:
        return self._attr_current_option


class SensorDeviceClass(enum.StrEnum):
    ENUM = "enum"
    FREQUENCY = "frequency"


class SensorStateClass(enum.StrEnum):
    MEASUREMENT = "measurement"


class SensorEntity(Entity):
    _attr_native_value: Any = None
    _attr_native_unit_of_measurement: str | None = None
    _attr_state_class: SensorStateClass | None = None
    _attr_suggested_display_precision: int | None = None
    _attr_options: list[str] | None = None

    @property
    def state_class(self) -> SensorStateClass | None:
        return self._attr_state_class

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._attr_native_unit_of_measurement

    @property
    def suggested_display_precision(self) -> int | None:
        return self._attr_suggested_display_precision

    @property
    def options(self) -> list[str] | None:
        return self._attr_options


class BinarySensorDeviceClass(enum.StrEnum):
    CONNECTIVITY = "connectivity"


class BinarySensorEntity(Entity):
    _attr_is_on: bool | None = None


class SwitchEntity(Entity):
    _attr_is_on: bool | None = None

    async def async_turn_on(self, **kwargs: Any) -> None:
        raise NotImplementedError

    async def async_turn_off(self, **kwargs: Any) -> None:
        raise NotImplementedError


class ButtonEntity(Entity):
    async def async_press(self) -> None:
        raise NotImplementedError


# -------------------------------------------------------------------------- flows


class FlowResultType(enum.StrEnum):
    FORM = "form"
    CREATE_ENTRY = "create_entry"
    ABORT = "abort"


ConfigFlowResult = dict[str, Any]


class FlowHandler:
    """Shared flow helpers returning plain result dicts."""

    VERSION = 1
    hass: HomeAssistant
    handler: str
    flow_id: str
    context: dict[str, Any]
    cur_step: dict[str, Any] | None = None

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: vol.Schema | None = None,
        errors: dict[str, str] | None = None,
        description_placeholders: Mapping[str, str] | None = None,
        last_step: bool | None = None,
    ) -> ConfigFlowResult:
        return {
            "type": FlowResultType.FORM,
            "flow_id": self.flow_id,
            "handler": self.handler,
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors,
            "description_placeholders": description_placeholders,
        }

    def async_abort(
        self, *, reason: str, description_placeholders: Mapping[str, str] | None = None
    ) -> ConfigFlowResult:
        return {
            "type": FlowResultType.ABORT,
            "flow_id": self.flow_id,
            "handler": self.handler,
            "reason": reason,
            "description_placeholders": description_placeholders,
        }


class ConfigFlow(FlowHandler):
    """Config flow base; subclasses register themselves by ``domain``."""

    HANDLERS: dict[str, type[ConfigFlow]] = {}  # noqa: RUF012
    domain: str
    _unique_id: str | None = None

    def __init_subclass__(cls, *, domain: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if domain is not None:
            cls.domain = domain
            ConfigFlow.HANDLERS[domain] = cls

    @property
    def unique_id(self) -> str | None:
        return self._unique_id

    async def async_set_unique_id(
        self, unique_id: str | None = None, *, raise_on_progress: bool = True
    ) -> ConfigEntry[Any] | None:
        self._unique_id = unique_id
        for entry in self.hass.config_entries.async_entries(self.domain):
            if unique_id is not None and entry.unique_id == unique_id:
                return entry
        return None

    def _abort_if_unique_id_configured(
        self,
        updates: Mapping[str, Any] | None = None,
        reload_on_update: bool = True,
        *,
        error: str = "already_configured",
    ) -> None:
        for entry in self.hass.config_entries.async_entries(self.domain):
            if entry.unique_id != self._unique_id:
                continue
            if updates is not None:
                changed = self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, **updates}
                )
                if changed and reload_on_update:
                    self.hass.config_entries.async_schedule_reload(entry)
            raise AbortFlow(error)

    def _get_reconfigure_entry(self) -> ConfigEntry[Any]:
        if self.context.get("source") != "reconfigure":
            raise ValueError("not a reconfigure flow")
        return self.hass.config_entries.async_get_known_entry(self.context["entry_id"])

    def async_create_entry(
        self,
        *,
        title: str,
        data: Mapping[str, Any],
        description: str | None = None,
        description_placeholders: Mapping[str, str] | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> ConfigFlowResult:
        return {
            "type": FlowResultType.CREATE_ENTRY,
            "flow_id": self.flow_id,
            "handler": self.handler,
            "title": title,
            "data": dict(data),
            "options": dict(options) if options else {},
        }

    def async_update_reload_and_abort(
        self,
        entry: ConfigEntry[Any],
        *,
        unique_id: str | None = UNDEFINED,
        title: str = UNDEFINED,
        data: Mapping[str, Any] = UNDEFINED,
        data_updates: Mapping[str, Any] = UNDEFINED,
        options: Mapping[str, Any] = UNDEFINED,
        reason: str | None = None,
        reload_even_if_entry_is_unchanged: bool = True,
    ) -> ConfigFlowResult:
        if data_updates is not UNDEFINED:
            if data is not UNDEFINED:
                raise ValueError("data and data_updates are mutually exclusive")
            data = {**entry.data, **data_updates}
        changed = self.hass.config_entries.async_update_entry(
            entry, unique_id=unique_id, title=title, data=data, options=options
        )
        if changed or reload_even_if_entry_is_unchanged:
            self.hass.config_entries.async_schedule_reload(entry)
        return self.async_abort(reason=reason or "reconfigure_successful")

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry[Any]) -> OptionsFlow:
        raise NotImplementedError


class OptionsFlow(FlowHandler):
    """Options flow; ``config_entry`` is resolved through ``handler`` like in HA."""

    @property
    def config_entry(self) -> ConfigEntry[Any]:
        return self.hass.config_entries.async_get_known_entry(self.handler)

    def async_create_entry(
        self, *, title: str | None = None, data: Mapping[str, Any], description: str | None = None
    ) -> ConfigFlowResult:
        return {
            "type": FlowResultType.CREATE_ENTRY,
            "flow_id": self.flow_id,
            "handler": self.handler,
            "title": title,
            "data": dict(data),
        }


class _BaseFlowManager:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._flows: dict[str, FlowHandler] = {}

    def _register(self, flow: FlowHandler, handler: str, context: dict[str, Any]) -> None:
        flow.hass = self.hass
        flow.handler = handler
        flow.flow_id = uuid.uuid4().hex
        flow.context = context

    async def async_configure(
        self, flow_id: str, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        flow = self._flows[flow_id]
        assert flow.cur_step is not None
        schema = flow.cur_step["data_schema"]
        if user_input is not None and schema is not None:
            try:
                user_input = schema(user_input)
            except vol.Invalid as err:
                raise InvalidData(str(err)) from err
        return await self._handle(flow, flow.cur_step["step_id"], user_input)

    async def _handle(
        self, flow: FlowHandler, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        try:
            result = await getattr(flow, f"async_step_{step_id}")(user_input)
        except AbortFlow as err:
            result = flow.async_abort(
                reason=err.reason, description_placeholders=err.description_placeholders
            )
        if result["type"] is FlowResultType.FORM:
            flow.cur_step = result
            self._flows[flow.flow_id] = flow
        else:
            self._flows.pop(flow.flow_id, None)
            if result["type"] is FlowResultType.CREATE_ENTRY:
                self._finish(flow, result)
        return result

    def _finish(self, flow: FlowHandler, result: ConfigFlowResult) -> None:
        raise NotImplementedError


class FlowManager(_BaseFlowManager):
    """``hass.config_entries.flow``."""

    async def async_init(
        self,
        handler: str,
        *,
        context: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        if handler not in ConfigFlow.HANDLERS:
            importlib.import_module(f"custom_components.{handler}.config_flow")
        flow = ConfigFlow.HANDLERS[handler]()
        ctx = dict(context or {})
        ctx.setdefault("source", "user")
        self._register(flow, handler, ctx)
        return await self._handle(flow, ctx["source"], data)

    def _finish(self, flow: FlowHandler, result: ConfigFlowResult) -> None:
        assert isinstance(flow, ConfigFlow)
        entry: ConfigEntry[Any] = ConfigEntry(
            domain=flow.handler,
            title=result["title"],
            data=result["data"],
            options=result["options"],
            unique_id=flow.unique_id,
            source=flow.context["source"],
        )
        self.hass.config_entries.async_add(entry)
        result["result"] = entry


class OptionsFlowManager(_BaseFlowManager):
    """``hass.config_entries.options``."""

    async def async_init(self, handler: str) -> ConfigFlowResult:
        entry = self.hass.config_entries.async_get_known_entry(handler)
        flow = ConfigFlow.HANDLERS[entry.domain].async_get_options_flow(entry)
        self._register(flow, handler, {"source": "init"})
        return await self._handle(flow, "init", None)

    def _finish(self, flow: FlowHandler, result: ConfigFlowResult) -> None:
        entry = self.hass.config_entries.async_get_known_entry(flow.handler)
        self.hass.config_entries.async_update_entry(entry, options=result["data"])
        result["result"] = True


# ------------------------------------------------------------------- installation


def _module(name: str, **attrs: Any) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]  # behave like a package
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


def install() -> None:
    """Register the stubs in ``sys.modules`` (replacing any real homeassistant)."""
    for name in [n for n in sys.modules if n == "homeassistant" or n.startswith("homeassistant.")]:
        del sys.modules[name]
    modules = [
        _module("homeassistant"),
        _module(
            "homeassistant.const",
            CONF_HOST="host",
            CONF_PORT="port",
            CONF_NAME="name",
            PERCENTAGE="%",
        ),
        _module(
            "homeassistant.core",
            HomeAssistant=HomeAssistant,
            ServiceCall=ServiceCall,
            callback=callback,
        ),
        _module(
            "homeassistant.exceptions",
            HomeAssistantError=HomeAssistantError,
            ServiceValidationError=ServiceValidationError,
            ConfigEntryError=ConfigEntryError,
            ConfigEntryNotReady=ConfigEntryNotReady,
            ConfigEntryAuthFailed=ConfigEntryAuthFailed,
        ),
        _module(
            "homeassistant.config_entries",
            ConfigEntry=ConfigEntry,
            ConfigEntryState=ConfigEntryState,
            ConfigFlow=ConfigFlow,
            ConfigFlowResult=ConfigFlowResult,
            OptionsFlow=OptionsFlow,
        ),
        _module(
            "homeassistant.data_entry_flow",
            AbortFlow=AbortFlow,
            FlowResultType=FlowResultType,
            InvalidData=InvalidData,
        ),
        _module("homeassistant.helpers"),
        _module(
            "homeassistant.helpers.update_coordinator",
            DataUpdateCoordinator=DataUpdateCoordinator,
            CoordinatorEntity=CoordinatorEntity,
            UpdateFailed=UpdateFailed,
        ),
        _module(
            "homeassistant.helpers.device_registry",
            DeviceInfo=DeviceInfo,
            DeviceEntry=DeviceEntry,
            DeviceRegistry=DeviceRegistry,
            async_get=lambda hass: hass.device_registry,
            CONNECTION_NETWORK_MAC="mac",
        ),
        _module("homeassistant.helpers.entity", Entity=Entity, EntityCategory=EntityCategory),
        _module("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=Callable),
        _module("homeassistant.components"),
        _module("homeassistant.components.diagnostics", async_redact_data=async_redact_data),
        _module(
            "homeassistant.components.media_player",
            MediaPlayerEntity=MediaPlayerEntity,
            MediaPlayerEntityFeature=MediaPlayerEntityFeature,
            MediaPlayerDeviceClass=MediaPlayerDeviceClass,
            MediaPlayerState=MediaPlayerState,
        ),
        _module(
            "homeassistant.components.number",
            NumberEntity=NumberEntity,
            NumberMode=NumberMode,
        ),
        _module("homeassistant.components.select", SelectEntity=SelectEntity),
        _module(
            "homeassistant.components.sensor",
            SensorEntity=SensorEntity,
            SensorDeviceClass=SensorDeviceClass,
            SensorStateClass=SensorStateClass,
        ),
        _module(
            "homeassistant.components.binary_sensor",
            BinarySensorEntity=BinarySensorEntity,
            BinarySensorDeviceClass=BinarySensorDeviceClass,
        ),
        _module("homeassistant.components.switch", SwitchEntity=SwitchEntity),
        _module("homeassistant.components.button", ButtonEntity=ButtonEntity),
    ]
    for module in modules:
        sys.modules[module.__name__] = module
