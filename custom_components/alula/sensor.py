"""Sensor entities for Alula BAT-Connect."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AlulaConfigEntry
from .coordinator import AlulaCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlulaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Alula sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            AlulaBypassedZonesSensor(coordinator),
            AlulaArmPromptSensor(coordinator),
            AlulaLastPollSensor(coordinator),
        ]
    )


class AlulaBypassedZonesSensor(CoordinatorEntity[AlulaCoordinator], SensorEntity):
    """Human-readable list of currently bypassed zones."""

    _attr_has_entity_name = True
    _attr_name = "Bypassed zones"
    _attr_icon = "mdi:shield-off-outline"

    def __init__(self, coordinator: AlulaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"alula_{coordinator.device_id}_bypassed"
        self._attr_device_info = coordinator.device_info

    def _bypassed(self) -> list:
        p = self.coordinator.panel
        if p is None:
            return []
        return [z for z in p._configured_zones() if z.bypassed]

    @property
    def native_value(self) -> str:
        bypassed = self._bypassed()
        return ", ".join(z.name or f"zone {z.index + 1}" for z in bypassed) or "none"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        bypassed = self._bypassed()
        return {
            "zones": [
                {"index": z.index, "number": z.index + 1, "name": z.name}
                for z in bypassed
            ]
        }


class AlulaArmPromptSensor(CoordinatorEntity[AlulaCoordinator], SensorEntity):
    """Tracks whether a manual arm is held waiting for open-zone confirmation."""

    _attr_has_entity_name = True
    _attr_name = "Arm prompt"
    _attr_icon = "mdi:shield-alert-outline"

    def __init__(self, coordinator: AlulaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"alula_{coordinator.device_id}_arm_prompt"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> str:
        return self.coordinator.prompt_state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.prompt_attributes


class AlulaLastPollSensor(CoordinatorEntity[AlulaCoordinator], SensorEntity):
    """UTC timestamp of the last successful Alula poll (for watchdog automations)."""

    _attr_has_entity_name = True
    _attr_name = "Last poll"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:cloud-check-outline"

    def __init__(self, coordinator: AlulaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"alula_{coordinator.device_id}_last_poll"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.is_last_poll_fresh

    @property
    def native_value(self) -> Optional[datetime]:
        return self.coordinator.last_poll
