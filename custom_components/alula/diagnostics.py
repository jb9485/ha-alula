"""Diagnostics support for Alula BAT-Connect."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import AlulaConfigEntry
from .const import CONF_CODE, CONF_PASSWORD, CONF_USERNAME

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_CODE,
    "access_token",
    "refresh_token",
    "pin",
    "serial",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AlulaConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator = entry.runtime_data
    panel = coordinator.panel
    panel_summary: dict[str, Any] = {}
    if panel is not None:
        panel_summary = {
            "connected_panel": panel.connected_panel,
            "firmware_version": panel.firmware_version,
            "arming_level": panel.arming_level,
            "arming_level_names": panel.arming_level_names,
            "level_mapping": coordinator.levels(panel),
            "ready": panel.ready,
            "alarm": panel.alarm,
            "tamper": panel.tamper,
            "ac_failure": panel.ac_failure,
            "low_battery": panel.low_battery,
            "interactive_enabled": panel.interactive_enabled,
            "zone_count": len(panel.zones),
            "highest_zone_index": panel.highest_zone_index,
        }
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "last_poll": coordinator.last_poll.isoformat() if coordinator.last_poll else None,
        "last_poll_fresh": coordinator.is_last_poll_fresh,
        "prompt_state": coordinator.prompt_state,
        "panel": panel_summary,
    }
