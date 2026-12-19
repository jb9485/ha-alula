"""Constants for the Alula BAT-Connect integration."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "alula"

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
]

# Config / options keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_CODE = "code"
CONF_DEVICE_ID = "device_id"
CONF_DEVICE_NAME = "device_name"
CONF_POLL_INTERVAL = "poll_interval"
CONF_LEVEL_HOME = "level_home"
CONF_LEVEL_AWAY = "level_away"
CONF_LEVEL_NIGHT = "level_night"
CONF_STAY_INSTANT = "stay_instant"
CONF_NIGHT_INSTANT = "night_instant"
CONF_PROMPT_TIMEOUT = "prompt_timeout"
CONF_NOTIFY_SERVICES = "notify_services"

# Defaults (matched to ha-alula-addon v0.3.2)
DEFAULT_DEVICE_NAME = "Alula Alarm"
DEFAULT_POLL_INTERVAL = 30
MIN_POLL_INTERVAL = 10
MAX_POLL_INTERVAL = 300
DEFAULT_PROMPT_TIMEOUT = 60
MIN_PROMPT_TIMEOUT = 15
MAX_PROMPT_TIMEOUT = 300
DEFAULT_STAY_INSTANT = False
DEFAULT_NIGHT_INSTANT = True

# Events & notifications
EVENT_AUTO_DISARM = "alula_auto_disarm"
EVENT_MOBILE_ACTION = "mobile_app_notification_action"
PROMPT_TAG = "alula_arm_prompt"
ERROR_NOTIFICATION_ID = "alula_arm_error"
ACTION_CONFIRM = "ALULA_BYPASS_AND_ARM"
ACTION_CANCEL = "ALULA_CANCEL_ARM"

# Automation code tokens accepted by alarm_control_panel.alarm_arm_*
CODE_TOKENS_BYPASS = frozenset({"BYPASS", "AUTO", "AUTO_BYPASS", "AUTOBYPASS"})
CODE_TOKENS_INSTANT = frozenset({"INSTANT", "NO_DELAY", "NODELAY"})

MODE_LABEL = {
    "home": "Stay",
    "away": "Away",
    "night": "Night (stay, instant)",
}

# Disarm bad-code rate limiting
BAD_CODE_LIMIT = 5
BAD_CODE_WINDOW = 600.0
BAD_CODE_LOCKOUT = 120.0
