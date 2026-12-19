"""Binary sensor entities for Alula BAT-Connect (panel status and zones)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AlulaConfigEntry
from .api import PanelState, Zone
from .coordinator import AlulaCoordinator
from .zones import device_class as zone_device_class_str, is_placeholder

_ZONE_DC_MAP: dict[str, BinarySensorDeviceClass] = {
    "motion": BinarySensorDeviceClass.MOTION,
    "window": BinarySensorDeviceClass.WINDOW,
    "carbon_monoxide": BinarySensorDeviceClass.CO,
    "smoke": BinarySensorDeviceClass.SMOKE,
    "moisture": BinarySensorDeviceClass.MOISTURE,
    "safety": BinarySensorDeviceClass.SAFETY,
    "tamper": BinarySensorDeviceClass.TAMPER,
    "door": BinarySensorDeviceClass.DOOR,
    "garage_door": BinarySensorDeviceClass.GARAGE_DOOR,
    "opening": BinarySensorDeviceClass.OPENING,
}


@dataclass(frozen=True, kw_only=True)
class AlulaStatusBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an Alula panel status binary sensor."""

    value_fn: Callable[[PanelState], Optional[bool]]


STATUS_SENSORS: tuple[AlulaStatusBinarySensorDescription, ...] = (
    AlulaStatusBinarySensorDescription(
        key="ready",
        name="Ready to arm",
        value_fn=lambda p: p.ready,
    ),
    AlulaStatusBinarySensorDescription(
        key="alarm",
        name="Alarm",
        device_class=BinarySensorDeviceClass.SAFETY,
        value_fn=lambda p: p.alarm,
    ),
    AlulaStatusBinarySensorDescription(
        key="tamper",
        name="Tamper",
        device_class=BinarySensorDeviceClass.TAMPER,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda p: p.tamper,
    ),
    AlulaStatusBinarySensorDescription(
        key="ac_failure",
        name="AC failure",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda p: p.ac_failure,
    ),
    AlulaStatusBinarySensorDescription(
        key="low_battery",
        name="Low battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda p: p.low_battery,
    ),
    AlulaStatusBinarySensorDescription(
        key="remote_arming",
        name="Remote arming enabled",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda p: p.interactive_enabled,
    ),
)


def _eligible_zones(p: Optional[PanelState]) -> list[Zone]:
    if p is None:
        return []
    out: list[Zone] = []
    for idx, z in sorted(p.zones.items()):
        if p.highest_zone_index is not None and idx > p.highest_zone_index:
            continue
        if z.installed is False:
            continue
        if is_placeholder(z.name):
            continue
        out.append(z)
    return out


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlulaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Alula panel status and zone binary sensors."""
    coordinator = entry.runtime_data
    added_zones: set[int] = set()

    entities: list[BinarySensorEntity] = [
        AlulaStatusBinarySensor(coordinator, desc) for desc in STATUS_SENSORS
    ]
    for z in _eligible_zones(coordinator.panel):
        added_zones.add(z.index)
        entities.append(AlulaZoneBinarySensor(coordinator, z.index))
    async_add_entities(entities)

    @callback
    def _async_check_new_zones() -> None:
        new_entities: list[BinarySensorEntity] = []
        for z in _eligible_zones(coordinator.panel):
            if z.index not in added_zones:
                added_zones.add(z.index)
                new_entities.append(AlulaZoneBinarySensor(coordinator, z.index))
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_async_check_new_zones))


class AlulaStatusBinarySensor(
    CoordinatorEntity[AlulaCoordinator], BinarySensorEntity
):
    """Panel-level status binary sensor."""

    entity_description: AlulaStatusBinarySensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AlulaCoordinator,
        description: AlulaStatusBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"alula_{coordinator.device_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> Optional[bool]:
        p = self.coordinator.panel
        if p is None:
            return None
        return self.entity_description.value_fn(p)


class AlulaZoneBinarySensor(
    CoordinatorEntity[AlulaCoordinator], BinarySensorEntity
):
    """Per-zone open/closed binary sensor."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AlulaCoordinator, zone_index: int) -> None:
        super().__init__(coordinator)
        self._zone_index = zone_index
        self._attr_unique_id = f"alula_{coordinator.device_id}_z{zone_index}"
        self._attr_device_info = coordinator.device_info

    def _zone(self) -> Optional[Zone]:
        p = self.coordinator.panel
        return p.zones.get(self._zone_index) if p else None

    @property
    def name(self) -> str:
        z = self._zone()
        if z and z.name:
            return z.name
        return f"Zone {self._zone_index + 1}"

    @property
    def device_class(self) -> BinarySensorDeviceClass:
        z = self._zone()
        dc_str = zone_device_class_str(z.name if z else None, z.ui_type if z else None)
        return _ZONE_DC_MAP.get(dc_str, BinarySensorDeviceClass.OPENING)

    @property
    def is_on(self) -> Optional[bool]:
        z = self._zone()
        return z.open if z is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        z = self._zone()
        if z is None:
            return {}
        return {
            "zone_index": z.index,
            "panel_zone_number": z.index + 1,
            "bypassed": z.bypassed,
            "alarm": z.alarm,
            "tamper": z.tamper,
            "low_battery": z.low_battery,
            "trouble": z.trouble,
            "bypass_allowed": z.bypass_allowed,
            "device_type": z.device_type,
        }
