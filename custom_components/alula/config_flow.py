"""Config and options flow for Alula BAT-Connect."""
from __future__ import annotations

import logging
from typing import Any, Optional

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    AlulaAuthError,
    AlulaClient,
    AlulaCredentialsRejected,
    AlulaError,
    PanelState,
)
from .const import (
    CONF_CODE,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_LEVEL_AWAY,
    CONF_LEVEL_HOME,
    CONF_LEVEL_NIGHT,
    CONF_NIGHT_INSTANT,
    CONF_NOTIFY_SERVICES,
    CONF_PASSWORD,
    CONF_POLL_INTERVAL,
    CONF_PROMPT_TIMEOUT,
    CONF_STAY_INSTANT,
    CONF_USERNAME,
    DEFAULT_DEVICE_NAME,
    DEFAULT_NIGHT_INSTANT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PROMPT_TIMEOUT,
    DEFAULT_STAY_INSTANT,
    DOMAIN,
    MAX_POLL_INTERVAL,
    MAX_PROMPT_TIMEOUT,
    MIN_POLL_INTERVAL,
    MIN_PROMPT_TIMEOUT,
)
from .coordinator import valid_pin

_LOGGER = logging.getLogger(__name__)


async def _validate_login(
    hass, username: str, password: str
) -> dict[str, PanelState]:
    client = AlulaClient(
        session=async_get_clientsession(hass),
        username=username,
        password=password,
    )
    try:
        await client.async_login(username, password)
        return await client.async_get_panels()
    finally:
        await client.async_close()


class AlulaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Alula BAT-Connect."""

    VERSION = 1

    def __init__(self) -> None:
        self._user_input: dict[str, Any] = {}
        self._panels: dict[str, PanelState] = {}
        self._reauth_entry: Optional[ConfigEntry] = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AlulaOptionsFlow()

    async def async_step_user(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            username = str(user_input[CONF_USERNAME]).strip()
            password = str(user_input[CONF_PASSWORD])
            code = str(user_input.get(CONF_CODE, "") or "").strip()
            device_name = (
                str(user_input.get(CONF_DEVICE_NAME, DEFAULT_DEVICE_NAME) or "").strip()
                or DEFAULT_DEVICE_NAME
            )

            if code and not valid_pin(code):
                errors[CONF_CODE] = "invalid_pin"
            else:
                try:
                    panels = await _validate_login(self.hass, username, password)
                except AlulaCredentialsRejected:
                    errors["base"] = "invalid_auth"
                except (AlulaAuthError, AlulaError):
                    errors["base"] = "cannot_connect"
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error validating Alula login")
                    errors["base"] = "unknown"
                else:
                    if not panels:
                        errors["base"] = "no_panels"
                    else:
                        self._user_input = {
                            CONF_USERNAME: username,
                            CONF_PASSWORD: password,
                            CONF_CODE: code,
                            CONF_DEVICE_NAME: device_name,
                        }
                        self._panels = panels
                        if len(panels) == 1:
                            device_id = next(iter(panels))
                            return await self._create_panel_entry(device_id)
                        return await self.async_step_panel()

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL)
                ),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_CODE, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_DEVICE_NAME, default=DEFAULT_DEVICE_NAME): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_panel(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self._create_panel_entry(str(user_input[CONF_DEVICE_ID]))

        options = [
            {
                "value": dev_id,
                "label": f"{p.name or dev_id} ({p.connected_panel or 'Alula'})",
            }
            for dev_id, p in self._panels.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE_ID): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(step_id="panel", data_schema=schema)

    async def _create_panel_entry(self, device_id: str) -> ConfigFlowResult:
        await self.async_set_unique_id(device_id)
        self._abort_if_unique_id_configured()
        data = dict(self._user_input)
        data[CONF_DEVICE_ID] = device_id
        title = data.get(CONF_DEVICE_NAME) or DEFAULT_DEVICE_NAME
        return self.async_create_entry(title=title, data=data)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None
        default_user = self._reauth_entry.data.get(CONF_USERNAME, "")

        if user_input is not None:
            username = str(user_input[CONF_USERNAME]).strip()
            password = str(user_input[CONF_PASSWORD])
            try:
                await _validate_login(self.hass, username, password)
            except AlulaCredentialsRejected:
                errors["base"] = "invalid_auth"
            except (AlulaAuthError, AlulaError):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Alula reauth")
                errors["base"] = "unknown"
            else:
                new_data = dict(self._reauth_entry.data)
                new_data[CONF_USERNAME] = username
                new_data[CONF_PASSWORD] = password
                self.hass.config_entries.async_update_entry(
                    self._reauth_entry, data=new_data
                )
                await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=default_user): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL)
                ),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=schema, errors=errors
        )


class AlulaOptionsFlow(OptionsFlow):
    """Handle options for Alula BAT-Connect."""

    def _current(self, key: str, default: Any) -> Any:
        if key in self.config_entry.options:
            return self.config_entry.options[key]
        return self.config_entry.data.get(key, default)

    async def async_step_init(
        self, user_input: Optional[dict[str, Any]] = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            code = str(user_input.get(CONF_CODE, "") or "").strip()
            if code and not valid_pin(code):
                errors[CONF_CODE] = "invalid_pin"
            else:
                cleaned = dict(user_input)
                cleaned[CONF_CODE] = code
                for int_key in (
                    CONF_POLL_INTERVAL,
                    CONF_LEVEL_HOME,
                    CONF_LEVEL_AWAY,
                    CONF_LEVEL_NIGHT,
                    CONF_PROMPT_TIMEOUT,
                ):
                    cleaned[int_key] = int(cleaned[int_key])
                return self.async_create_entry(title="", data=cleaned)

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_CODE, default=self._current(CONF_CODE, "")
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional(
                    CONF_POLL_INTERVAL,
                    default=self._current(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_POLL_INTERVAL,
                        max=MAX_POLL_INTERVAL,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_LEVEL_HOME, default=self._current(CONF_LEVEL_HOME, 0)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=8, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_LEVEL_AWAY, default=self._current(CONF_LEVEL_AWAY, 0)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=8, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_LEVEL_NIGHT, default=self._current(CONF_LEVEL_NIGHT, 0)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=8, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_STAY_INSTANT,
                    default=self._current(CONF_STAY_INSTANT, DEFAULT_STAY_INSTANT),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_NIGHT_INSTANT,
                    default=self._current(CONF_NIGHT_INSTANT, DEFAULT_NIGHT_INSTANT),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_PROMPT_TIMEOUT,
                    default=self._current(CONF_PROMPT_TIMEOUT, DEFAULT_PROMPT_TIMEOUT),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_PROMPT_TIMEOUT,
                        max=MAX_PROMPT_TIMEOUT,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_NOTIFY_SERVICES,
                    default=self._current(CONF_NOTIFY_SERVICES, ""),
                ): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
