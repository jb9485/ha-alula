"""Alarm control panel entity for Alula BAT-Connect."""
from __future__ import annotations

from typing import Any, Optional

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AlulaConfigEntry
from .api import LEVEL_DISARM
from .coordinator import AlulaCoordinator, parse_arm_code


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlulaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Alula alarm control panel entity."""
    async_add_entities([AlulaAlarmControlPanel(entry.runtime_data)])


class AlulaAlarmControlPanel(
    CoordinatorEntity[AlulaCoordinator], AlarmControlPanelEntity
):
    """Alula BAT-Connect alarm control panel."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = False

    def __init__(self, coordinator: AlulaCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"alula_{coordinator.device_id}_panel"
        self._attr_device_info = coordinator.device_info

    @property
    def supported_features(self) -> AlarmControlPanelEntityFeature:
        p = self.coordinator.panel
        if p is None:
            return (
                AlarmControlPanelEntityFeature.ARM_HOME
                | AlarmControlPanelEntityFeature.ARM_AWAY
            )
        lvls = self.coordinator.levels(p)
        features = AlarmControlPanelEntityFeature(0)
        if lvls["home"]:
            features |= AlarmControlPanelEntityFeature.ARM_HOME
        if lvls["away"]:
            features |= AlarmControlPanelEntityFeature.ARM_AWAY
        if lvls["night"] or self.coordinator.night_is_stay_instant(p):
            features |= AlarmControlPanelEntityFeature.ARM_NIGHT
        return features

    @property
    def alarm_state(self) -> Optional[AlarmControlPanelState]:
        p = self.coordinator.panel
        if p is None:
            return None
        if p.alarm:
            return AlarmControlPanelState.TRIGGERED
        if p.in_entry_delay:
            return AlarmControlPanelState.PENDING
        if p.in_exit_delay:
            return AlarmControlPanelState.ARMING
        lvl = p.arming_level
        if lvl == LEVEL_DISARM:
            return AlarmControlPanelState.DISARMED
        lvls = self.coordinator.levels(p)
        if (
            lvl == lvls["home"]
            and p.arming_no_delay
            and not self.coordinator.stay_instant
            and self.coordinator.night_is_stay_instant(p)
        ):
            return AlarmControlPanelState.ARMED_NIGHT
        for mode, state in (
            ("away", AlarmControlPanelState.ARMED_AWAY),
            ("home", AlarmControlPanelState.ARMED_HOME),
            ("night", AlarmControlPanelState.ARMED_NIGHT),
        ):
            if lvls[mode] and lvl == lvls[mode]:
                return state
        if lvl and lvl > LEVEL_DISARM:
            return AlarmControlPanelState.ARMED_CUSTOM_BYPASS
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        p = self.coordinator.panel
        if p is None:
            return {}
        return {
            "arming_level": p.arming_level,
            "arming_level_names": p.arming_level_names,
            "level_mapping": self.coordinator.levels(p),
            "ready_to_arm": p.ready,
            "remote_arming_enabled": p.interactive_enabled,
            "interactive_service_selected": p.interactive_service_selected,
            "last_armed_at": p.last_armed_at,
            "last_disarmed_at": p.last_disarmed_at,
        }

    async def async_alarm_disarm(self, code: Optional[str] = None) -> None:
        await self.coordinator.async_disarm(code, source="manual")

    async def async_alarm_arm_home(self, code: Optional[str] = None) -> None:
        bypass, instant = parse_arm_code(code)
        await self.coordinator.async_arm(
            "home",
            auto_bypass=bypass,
            instant=instant,
            source="automation" if bypass else "manual",
        )

    async def async_alarm_arm_away(self, code: Optional[str] = None) -> None:
        bypass, instant = parse_arm_code(code)
        await self.coordinator.async_arm(
            "away",
            auto_bypass=bypass,
            instant=instant,
            source="automation" if bypass else "manual",
        )

    async def async_alarm_arm_night(self, code: Optional[str] = None) -> None:
        bypass, instant = parse_arm_code(code)
        await self.coordinator.async_arm(
            "night",
            auto_bypass=bypass,
            instant=instant,
            source="automation" if bypass else "manual",
        )
