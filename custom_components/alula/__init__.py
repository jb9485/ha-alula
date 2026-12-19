"""The Alula BAT-Connect integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, EVENT_AUTO_DISARM, EVENT_MOBILE_ACTION, PLATFORMS
from .coordinator import AlulaCoordinator

type AlulaConfigEntry = ConfigEntry[AlulaCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: AlulaConfigEntry) -> bool:
    """Set up Alula BAT-Connect from a config entry."""
    coordinator = AlulaCoordinator(hass, entry)
    await coordinator.async_start()

    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_AUTO_DISARM, coordinator.handle_auto_disarm_event)
    )
    entry.async_on_unload(
        hass.bus.async_listen(EVENT_MOBILE_ACTION, coordinator.handle_mobile_action_event)
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: AlulaConfigEntry) -> None:
    """Reload the integration when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AlulaConfigEntry) -> bool:
    """Unload an Alula BAT-Connect config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: AlulaCoordinator = entry.runtime_data
        await coordinator.async_shutdown()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok
