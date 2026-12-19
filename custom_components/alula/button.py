"""Button entities for Alula BAT-Connect."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AlulaConfigEntry
from .coordinator import AlulaCoordinator


@dataclass(frozen=True, kw_only=True)
class AlulaButtonDescription(ButtonEntityDescription):
    """Describes an Alula action button."""

    press_fn: Callable[[AlulaCoordinator], Awaitable[None]]


BUTTONS: tuple[AlulaButtonDescription, ...] = (
    AlulaButtonDescription(
        key="bypass_open",
        name="Bypass open zones",
        icon="mdi:shield-off",
        press_fn=lambda c: c.async_bypass_open(),
    ),
    AlulaButtonDescription(
        key="unbypass_all",
        name="Unbypass all",
        icon="mdi:shield-check",
        press_fn=lambda c: c.async_unbypass_all(),
    ),
    AlulaButtonDescription(
        key="prompt_confirm",
        name="Bypass open zones and arm",
        icon="mdi:shield-lock-open",
        press_fn=lambda c: c.async_confirm_prompt(),
    ),
    AlulaButtonDescription(
        key="prompt_cancel",
        name="Cancel arm",
        icon="mdi:close-octagon",
        press_fn=lambda c: c.async_cancel_prompt(),
    ),
    AlulaButtonDescription(
        key="arm_home_bypass",
        name="Arm stay (auto-bypass)",
        icon="mdi:shield-home",
        press_fn=lambda c: c.async_arm("home", auto_bypass=True, source="automation"),
    ),
    AlulaButtonDescription(
        key="arm_away_bypass",
        name="Arm away (auto-bypass)",
        icon="mdi:shield-lock",
        press_fn=lambda c: c.async_arm("away", auto_bypass=True, source="automation"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlulaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Alula button entities."""
    coordinator = entry.runtime_data
    async_add_entities(AlulaButton(coordinator, desc) for desc in BUTTONS)


class AlulaButton(CoordinatorEntity[AlulaCoordinator], ButtonEntity):
    """Alula panel action button."""

    entity_description: AlulaButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: AlulaCoordinator, description: AlulaButtonDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"alula_{coordinator.device_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)
