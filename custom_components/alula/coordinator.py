"""Coordinator and command controller for Alula BAT-Connect."""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventOrigin, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    LEVEL_AWAY,
    LEVEL_DISARM,
    LEVEL_NIGHT,
    LEVEL_STAY,
    AlulaAuthError,
    AlulaClient,
    AlulaCredentialsRejected,
    AlulaError,
    PanelState,
    Zone,
)
from .const import (
    ACTION_CANCEL,
    ACTION_CONFIRM,
    BAD_CODE_LIMIT,
    BAD_CODE_LOCKOUT,
    BAD_CODE_WINDOW,
    CODE_TOKENS_BYPASS,
    CODE_TOKENS_INSTANT,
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
    ERROR_NOTIFICATION_ID,
    MAX_POLL_INTERVAL,
    MAX_PROMPT_TIMEOUT,
    MIN_POLL_INTERVAL,
    MIN_PROMPT_TIMEOUT,
    MODE_LABEL,
    PROMPT_TAG,
)
from .zones import is_placeholder

_LOGGER = logging.getLogger(__name__)
_NOTIFY_NAME = re.compile(r"^[a-z0-9_]+$")


class UserError(AlulaError):
    """An error whose text is safe and useful to show in a notification."""


def valid_pin(code: str) -> bool:
    """Return True if code is a 4-digit numeric panel PIN."""
    return bool(code) and code.isdigit() and len(code) == 4


def parse_arm_code(code: Optional[str]) -> tuple[bool, Optional[bool]]:
    """Parse optional automation tokens from an arm call's code argument.

    Returns (auto_bypass, instant_override). Digits are ignored on arm.
    """
    if not code:
        return False, None
    raw = str(code).strip()
    if not raw or raw.isdigit():
        return False, None
    bypass = False
    instant: Optional[bool] = None
    for tok in raw.replace("+", " ").replace("_", " ").replace(",", " ").split():
        t = tok.strip().upper()
        if t in CODE_TOKENS_BYPASS or t == "BYPASS":
            bypass = True
        elif t in CODE_TOKENS_INSTANT or t == "INSTANT":
            instant = True
    joined = raw.upper()
    if joined in CODE_TOKENS_BYPASS:
        bypass = True
    if joined in CODE_TOKENS_INSTANT:
        instant = True
    return bypass, instant


class AlulaCoordinator(DataUpdateCoordinator[PanelState]):
    """Manages the Alula cloud connection, WebSocket pushes, and panel commands."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.device_id: str = str(entry.data[CONF_DEVICE_ID])

        poll_interval = self._clamp_int(
            self._opt(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
            MIN_POLL_INTERVAL,
            MAX_POLL_INTERVAL,
            DEFAULT_POLL_INTERVAL,
        )
        self.poll_interval = poll_interval

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.device_id}",
            update_interval=timedelta(seconds=poll_interval),
        )

        self.client = AlulaClient(
            session=async_get_clientsession(hass),
            username=str(entry.data[CONF_USERNAME]),
            password=str(entry.data[CONF_PASSWORD]),
            update_callback=self._on_push,
        )

        self.last_poll: Optional[datetime] = None
        self._cmd_lock = asyncio.Lock()
        self._disarm_lock = asyncio.Lock()
        self._arm_tasks: set[asyncio.Task[Any]] = set()
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._prompt: Optional[dict[str, Any]] = None
        self._prompt_task: Optional[asyncio.Task[Any]] = None
        self._last_prompt_result: Optional[str] = None
        self._bad_codes: list[float] = []
        self._disarm_locked_until: float = 0.0

    # ---- config / options helpers ----------------------------------------

    def _opt(self, key: str, default: Any) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    @staticmethod
    def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
        try:
            n = int(val)
        except (TypeError, ValueError):
            return default
        return max(lo, min(hi, n))

    @property
    def device_name(self) -> str:
        return str(self._opt(CONF_DEVICE_NAME, DEFAULT_DEVICE_NAME) or DEFAULT_DEVICE_NAME)

    @property
    def code(self) -> str:
        return str(self._opt(CONF_CODE, "") or "").strip()

    @property
    def level_home(self) -> int:
        return self._clamp_int(self._opt(CONF_LEVEL_HOME, 0), 0, 8, 0)

    @property
    def level_away(self) -> int:
        return self._clamp_int(self._opt(CONF_LEVEL_AWAY, 0), 0, 8, 0)

    @property
    def level_night(self) -> int:
        return self._clamp_int(self._opt(CONF_LEVEL_NIGHT, 0), 0, 8, 0)

    @property
    def stay_instant(self) -> bool:
        return bool(self._opt(CONF_STAY_INSTANT, DEFAULT_STAY_INSTANT))

    @property
    def night_instant(self) -> bool:
        return bool(self._opt(CONF_NIGHT_INSTANT, DEFAULT_NIGHT_INSTANT))

    @property
    def prompt_timeout(self) -> int:
        return self._clamp_int(
            self._opt(CONF_PROMPT_TIMEOUT, DEFAULT_PROMPT_TIMEOUT),
            MIN_PROMPT_TIMEOUT,
            MAX_PROMPT_TIMEOUT,
            DEFAULT_PROMPT_TIMEOUT,
        )

    @property
    def notify_list(self) -> list[str]:
        raw = str(self._opt(CONF_NOTIFY_SERVICES, "") or "")
        out: list[str] = []
        for item in raw.split(","):
            s = item.strip()
            if not s:
                continue
            if s.startswith("notify."):
                s = s[len("notify.") :]
            if _NOTIFY_NAME.match(s):
                out.append(s)
            else:
                _LOGGER.warning("Ignoring invalid notify service name %r", item.strip()[:40])
        return out

    @property
    def last_poll_expiry(self) -> int:
        return int(max(300, 4 * self.poll_interval))

    @property
    def is_last_poll_fresh(self) -> bool:
        if self.last_poll is None:
            return False
        age = (datetime.now(timezone.utc) - self.last_poll).total_seconds()
        return age <= self.last_poll_expiry

    @property
    def panel(self) -> Optional[PanelState]:
        return self.data or self.client.panels.get(self.device_id)

    @property
    def device_info(self) -> DeviceInfo:
        p = self.panel
        return DeviceInfo(
            identifiers={(DOMAIN, self.device_id)},
            name=self.device_name,
            manufacturer="Alula",
            model=(p.connected_panel if p and p.connected_panel else "BAT-Connect"),
            sw_version=(p.firmware_version if p else None),
        )

    # ---- lifecycle & polling ---------------------------------------------

    async def async_start(self) -> None:
        """Initial login, panel discovery, WebSocket subscribe, and full reconcile."""
        try:
            await self.client.async_login(
                str(self.entry.data[CONF_USERNAME]),
                str(self.entry.data[CONF_PASSWORD]),
            )
            panels = await self.client.async_get_panels()
            if self.device_id not in panels:
                if not panels:
                    raise UpdateFailed("No alarm panels found on this Alula account")
                raise UpdateFailed(f"Configured panel {self.device_id} not found on account")
            await self.client.async_connect_ws()
            await self.client.async_subscribe_panel(self.device_id)
            await self.client.async_reconcile(self.device_id)
            await asyncio.sleep(1.5)
        except AlulaCredentialsRejected as err:
            raise ConfigEntryAuthFailed("Alula credentials were rejected") from err
        except (AlulaAuthError, AlulaError) as err:
            raise UpdateFailed(f"Unable to connect to Alula: {err}") from err

        self.last_poll = datetime.now(timezone.utc)
        self.async_set_updated_data(self.client.panels[self.device_id])

    async def _async_update_data(self) -> PanelState:
        """Fallback reconciliation poll (live state arrives over WebSocket push)."""
        try:
            await self.client.async_ensure_authenticated()
            await self.client.async_connect_ws()
            await self.client.async_reconcile(self.device_id)
        except AlulaCredentialsRejected as err:
            raise ConfigEntryAuthFailed("Alula credentials were rejected") from err
        except AlulaAuthError as err:
            raise UpdateFailed(f"Alula authentication failed: {err}") from err
        except AlulaError as err:
            raise UpdateFailed(f"Alula poll failed: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"Unexpected Alula poll error: {err}") from err

        self.last_poll = datetime.now(timezone.utc)
        return self.client.panels[self.device_id]

    async def _on_push(self, panel: PanelState) -> None:
        if panel.device_id == self.device_id:
            self.async_set_updated_data(panel)

    async def async_shutdown(self) -> None:
        """Cancel background tasks and close the Alula WebSocket."""
        if self._prompt_task and not self._prompt_task.done():
            self._prompt_task.cancel()
        self._prompt_task = None
        for task in list(self._arm_tasks) + list(self._bg_tasks):
            if not task.done():
                task.cancel()
        self._arm_tasks.clear()
        self._bg_tasks.clear()
        await self.client.async_close()

    # ---- arming level mapping --------------------------------------------

    def levels(self, p: PanelState) -> dict[str, int]:
        levels = {"home": LEVEL_STAY, "away": LEVEL_AWAY, "night": 0}
        names = p.arming_level_names or {}
        if names:
            derived = {"home": 0, "away": 0, "night": 0}
            for idx, label in names.items():
                try:
                    lvl = int(idx) + 1
                except (TypeError, ValueError):
                    continue
                lab = str(label or "").strip().lower()
                if lab in ("stay", "home", "arm stay", "armed stay"):
                    derived["home"] = lvl
                elif lab in ("away", "arm away", "armed away"):
                    derived["away"] = lvl
                elif lab in ("night", "arm night", "armed night"):
                    derived["night"] = lvl
            if derived["home"] or derived["away"]:
                levels = derived
        if self.level_home:
            levels["home"] = self.level_home
        if self.level_away:
            levels["away"] = self.level_away
        if self.level_night:
            levels["night"] = self.level_night
        return levels

    def night_is_stay_instant(self, p: PanelState) -> bool:
        """Night maps to Stay + no entry delay when the panel has no Night level."""
        return bool(self.night_instant and not self.levels(p)["night"])

    def resolve_mode(self, p: PanelState, mode: str) -> tuple[int, bool]:
        """Return (armingLevelValue, no_entry_delay) for home / away / night."""
        lvls = self.levels(p)
        if mode == "home":
            return lvls["home"], self.stay_instant
        if mode == "away":
            return lvls["away"], False
        if mode == "night":
            if lvls["night"]:
                return lvls["night"], False
            if self.night_is_stay_instant(p):
                return lvls["home"], True
        return 0, False

    def is_away_armed(self) -> bool:
        p = self.panel
        if p is None:
            return False
        away = self.levels(p)["away"]
        return bool(away) and p.arming_level == away

    # ---- PIN validation --------------------------------------------------

    def _saved_code(self) -> str:
        c = self.code
        return c if valid_pin(c) else ""

    def _arm_code(self) -> str:
        c = self._saved_code()
        if not c:
            raise UserError(
                "Set the 4-digit panel code in the Alula integration options "
                "to arm from Home Assistant."
            )
        return c

    def _record_bad_code(self) -> None:
        now = time.monotonic()
        self._bad_codes = [t for t in self._bad_codes if now - t < BAD_CODE_WINDOW]
        self._bad_codes.append(now)
        if len(self._bad_codes) >= BAD_CODE_LIMIT:
            self._disarm_locked_until = now + BAD_CODE_LOCKOUT
            self._bad_codes.clear()
            _LOGGER.warning(
                "Too many wrong disarm codes; HA disarm locked for %ds",
                int(BAD_CODE_LOCKOUT),
            )

    def _check_disarm_code(self, entered: Optional[str]) -> str:
        """Validate disarm PIN (constant-time compare against saved code)."""
        now = time.monotonic()
        if now < self._disarm_locked_until:
            wait_s = int(self._disarm_locked_until - now) + 1
            raise UserError(
                f"Too many wrong codes. Disarming from Home Assistant is paused "
                f"for {wait_s} s. Use the keypad or the Alula app."
            )
        entered_s = (entered or "").strip()
        if not entered_s:
            raise UserError("Disarm needs the 4-digit panel code.")
        saved = self._saved_code()
        if saved:
            if not hmac.compare_digest(entered_s.encode(), saved.encode()):
                self._record_bad_code()
                raise UserError("Wrong code. The alarm was not disarmed.")
            self._bad_codes.clear()
            return saved
        if not valid_pin(entered_s):
            self._record_bad_code()
            raise UserError("Wrong code. The alarm was not disarmed.")
        return entered_s

    # ---- notifications ---------------------------------------------------

    async def _call_service(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=False)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("HA service %s.%s failed: %s", domain, service, err)

    async def _notify_error(self, text: str) -> None:
        await self._call_service(
            "persistent_notification",
            "create",
            {"notification_id": ERROR_NOTIFICATION_ID, "title": "Alarm", "message": text},
        )

    @staticmethod
    def _safe_error(what: str, err: Exception) -> str:
        if isinstance(err, UserError):
            return f"{what} failed: {err}"
        return (
            f"{what} failed: the panel or the Alula cloud did not accept the "
            "command. See the Home Assistant log for details."
        )

    @staticmethod
    def _zname(z: Zone) -> str:
        return z.name or f"Zone {z.index + 1}"

    # ---- commands: disarm & auto-disarm ----------------------------------

    def handle_auto_disarm_event(self, event: Event) -> None:
        """Handle HA event `alula_auto_disarm` (automation context only, Away only)."""
        if event.origin != EventOrigin.local or event.context.user_id:
            _LOGGER.warning("alula_auto_disarm ignored: not fired by an automation")
            return
        task = self.hass.async_create_task(self.async_auto_disarm(), name="alula_auto_disarm")
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def async_auto_disarm(self) -> None:
        if not self.is_away_armed():
            _LOGGER.info("auto_disarm ignored: the alarm is not armed away")
            return
        code = self._saved_code()
        if not code:
            await self._notify_error(
                "Auto-disarm failed: no panel code is saved in the Alula integration."
            )
            return
        await self.async_disarm(code, source="automation", checked=True)

    async def _cancel_arms(self) -> None:
        current = asyncio.current_task()
        pending = [t for t in self._arm_tasks if t is not current and not t.done()]
        for t in pending:
            t.cancel()
        if pending:
            _LOGGER.info("Disarm cancelled %d pending arm command(s)", len(pending))
            await asyncio.wait(pending, timeout=5)

    async def async_disarm(
        self,
        entered: Optional[str],
        *,
        source: str = "manual",
        checked: bool = False,
    ) -> None:
        """Disarm the panel (has priority over pending arms and prompts)."""
        try:
            code = (entered or "") if checked else self._check_disarm_code(entered)
        except UserError as err:
            _LOGGER.warning("Disarm refused: %s", err)
            await self._notify_error(f"Disarm refused: {err}")
            await self._refresh_state()
            return
        await self._cancel_arms()
        await self._clear_prompt("disarm requested")
        async with self._disarm_lock:
            try:
                _LOGGER.info("%s disarm", source)
                resp = await self.client.async_set_arming_level(
                    self.device_id, LEVEL_DISARM, code, wait=True
                )
                reason = self.client.nak_reason(resp)
                if reason:
                    _LOGGER.error("Panel refused disarm: %s", reason)
                    await self._notify_error("Disarm failed: the panel refused the command.")
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Disarm failed: %s", err)
                await self._notify_error(self._safe_error("Disarm", err))
            finally:
                await self._refresh_state()

    async def _refresh_state(self) -> None:
        try:
            await self.client.request_panel_status(self.device_id)
            await asyncio.sleep(1)
            if self.device_id in self.client.panels:
                self.async_set_updated_data(self.client.panels[self.device_id])
        except Exception:  # noqa: BLE001
            pass

    # ---- commands: arm & prompt ------------------------------------------

    async def _open_zones_now(self) -> tuple[list[Zone], list[Zone]]:
        p = self.client.panels[self.device_id]
        top = int(p.highest_zone_index) if p.highest_zone_index is not None else 63
        try:
            await self.client.request_zone_statuses(self.device_id, 0, top)
            await asyncio.sleep(1.2)
        except AlulaError as err:
            _LOGGER.debug("zone status refresh failed: %s", err)
        p = self.client.panels[self.device_id]
        opened = [z for z in p.not_ready_zones if not is_placeholder(z.name)]
        ok = [z for z in opened if z.bypass_allowed is not False]
        bad = [z for z in opened if z.bypass_allowed is False]
        return ok, bad

    async def async_arm(
        self,
        mode: str,
        *,
        auto_bypass: bool = False,
        instant: Optional[bool] = None,
        source: str = "manual",
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._arm_tasks.add(task)
        try:
            await self._arm_locked(
                mode, auto_bypass=auto_bypass, instant=instant, source=source
            )
        except asyncio.CancelledError:
            _LOGGER.info("Arm %s cancelled (disarm requested)", mode)
        finally:
            if task is not None:
                self._arm_tasks.discard(task)

    async def _arm_locked(
        self,
        mode: str,
        *,
        auto_bypass: bool,
        instant: Optional[bool],
        source: str,
    ) -> None:
        async with self._cmd_lock:
            p = self.client.panels[self.device_id]
            level, no_delay = self.resolve_mode(p, mode)
            if instant is not None:
                no_delay = no_delay or instant
            try:
                if not level:
                    raise UserError(
                        f"Mode {MODE_LABEL.get(mode, mode)} is not available on this panel"
                    )
                code = self._arm_code()
                disarmed = p.arming_level in (None, LEVEL_DISARM)
                if disarmed:
                    ok, bad = await self._open_zones_now()
                    if (ok or bad) and not auto_bypass:
                        await self._start_prompt(mode, level, no_delay, ok, bad)
                        return
                    if bad:
                        names = ", ".join(self._zname(z) for z in bad)
                        raise UserError(f"Open zone(s) cannot be bypassed: {names}")
                    if ok:
                        _LOGGER.info(
                            "%s arm %s: bypassing %d open zone(s)", source, mode, len(ok)
                        )
                        await self._bypass_zones(ok)
                        await asyncio.sleep(1.0)
                await self._clear_prompt("armed")
                _LOGGER.info(
                    "%s arm %s (level %s, no entry delay=%s)",
                    source,
                    mode,
                    level,
                    no_delay,
                )
                resp = await self.client.async_set_arming_level(
                    self.device_id, level, code, no_entry_delay=no_delay, wait=True
                )
                reason = self.client.nak_reason(resp)
                if reason:
                    _LOGGER.error("Panel refused arming: %s", reason)
                    raise UserError(
                        "the panel refused the command (is a zone still open?)"
                    )
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Arm %s failed: %s", mode, err)
                await self._notify_error(
                    self._safe_error(f"Arm {MODE_LABEL.get(mode, mode)}", err)
                )
            finally:
                await self._refresh_state()

    @staticmethod
    def _action_ids(nonce: str) -> tuple[str, str]:
        return f"{ACTION_CONFIRM}_{nonce}", f"{ACTION_CANCEL}_{nonce}"

    @property
    def prompt_state(self) -> str:
        return "waiting" if self._prompt is not None else "idle"

    @property
    def prompt_attributes(self) -> dict[str, Any]:
        pr = self._prompt
        if pr is None:
            return {
                "mode": None,
                "open_zones": [],
                "last_result": self._last_prompt_result,
            }
        return {
            "mode": pr["mode"],
            "mode_label": MODE_LABEL.get(pr["mode"], pr["mode"]),
            "no_entry_delay": pr["no_delay"],
            "open_zones": pr["zones"],
            "cannot_bypass": pr["blocked"],
            "expires_at": pr["expires_at"],
            "message": pr["message"],
        }

    async def _start_prompt(
        self,
        mode: str,
        level: int,
        no_delay: bool,
        ok: list[Zone],
        bad: list[Zone],
    ) -> None:
        if self._prompt_task:
            self._prompt_task.cancel()
        timeout = self.prompt_timeout
        expires = datetime.now(timezone.utc) + timedelta(seconds=timeout)
        zones = [self._zname(z) for z in ok]
        blocked = [self._zname(z) for z in bad]
        nonce = secrets.token_hex(8)
        label = MODE_LABEL.get(mode, mode)
        lines = "\n".join(f"- {n}" for n in zones)
        msg = f"Arm {label} was not sent because these zones are open:\n{lines}"
        if blocked:
            msg += "\n\nThese open zones cannot be bypassed:\n" + "\n".join(
                f"- {n}" for n in blocked
            )
        msg += (
            "\n\nPress **Bypass open zones and arm** to bypass them and arm, "
            f"or **Cancel arm**. This request expires in {timeout} seconds."
        )
        self._prompt = {
            "mode": mode,
            "level": level,
            "no_delay": no_delay,
            "nonce": nonce,
            "zones": zones,
            "blocked": blocked,
            "expires_at": expires.isoformat(timespec="seconds"),
            "deadline": time.monotonic() + timeout,
            "message": msg,
        }
        _LOGGER.info(
            "Manual arm %s held: %d open zone(s); waiting %ss for confirmation",
            mode,
            len(zones) + len(blocked),
            timeout,
        )
        self.async_update_listeners()
        await self._call_service(
            "persistent_notification",
            "create",
            {"notification_id": PROMPT_TAG, "title": "Alarm: open zones", "message": msg},
        )
        short = ", ".join(zones + blocked)
        confirm_id, cancel_id = self._action_ids(nonce)
        for svc in self.notify_list:
            await self._call_service(
                "notify",
                svc,
                {
                    "title": "Alarm: open zones",
                    "message": f"Arm {label} held. Open: {short}. Bypass and arm?",
                    "data": {
                        "tag": PROMPT_TAG,
                        "timeout": timeout,
                        "priority": "high",
                        "ttl": 0,
                        "actions": [
                            {"action": confirm_id, "title": "Bypass and arm"},
                            {"action": cancel_id, "title": "Cancel"},
                        ],
                    },
                },
            )
        self._prompt_task = self.hass.async_create_task(
            self._expire_prompt(timeout), name="alula_prompt_expire"
        )

    async def _expire_prompt(self, timeout: float) -> None:
        try:
            await asyncio.sleep(timeout)
        except asyncio.CancelledError:
            return
        if self._prompt and time.monotonic() >= self._prompt["deadline"] - 0.5:
            _LOGGER.info("Arm prompt expired; not armed")
            self._prompt_task = None
            await self._clear_prompt("expired")

    def _take_prompt(self) -> Optional[dict[str, Any]]:
        pr, self._prompt = self._prompt, None
        task, self._prompt_task = self._prompt_task, None
        if task and task is not asyncio.current_task():
            task.cancel()
        return pr

    async def _clear_prompt(self, reason: str) -> None:
        if self._take_prompt() is None:
            return
        await self._dismiss_prompt(reason)

    async def _dismiss_prompt(self, reason: str) -> None:
        _LOGGER.debug("arm prompt cleared (%s)", reason)
        self._last_prompt_result = reason
        self.async_update_listeners()
        await self._call_service(
            "persistent_notification",
            "dismiss",
            {"notification_id": PROMPT_TAG},
        )
        for svc in self.notify_list:
            await self._call_service(
                "notify",
                svc,
                {"message": "clear_notification", "data": {"tag": PROMPT_TAG}},
            )

    async def async_confirm_prompt(self) -> None:
        pr = self._take_prompt()
        if pr is None or time.monotonic() > pr["deadline"]:
            _LOGGER.info("No pending arm request to confirm")
            if pr is not None:
                await self._dismiss_prompt("expired")
            return
        _LOGGER.info("Arm prompt confirmed: bypass open zones and arm %s", pr["mode"])
        await self._dismiss_prompt("confirmed")
        await self.async_arm(
            pr["mode"],
            auto_bypass=True,
            instant=pr["no_delay"] or None,
            source="confirmed",
        )

    async def async_cancel_prompt(self) -> None:
        _LOGGER.info("Arm prompt cancelled")
        await self._clear_prompt("cancelled")

    def handle_mobile_action_event(self, event: Event) -> None:
        data = event.data or {}
        action = str(data.get("action") or "")
        if not action.startswith("ALULA_"):
            return
        pr = self._prompt
        if pr is None:
            _LOGGER.info("Phone action ignored: no pending arm request")
            return
        tag = data.get("tag")
        if tag is not None and tag != PROMPT_TAG:
            _LOGGER.warning("Phone action ignored: unexpected notification tag")
            return
        confirm_id, cancel_id = self._action_ids(pr["nonce"])
        if hmac.compare_digest(action, confirm_id):
            t = self.hass.async_create_task(
                self.async_confirm_prompt(), name="alula_prompt_confirm"
            )
            self._arm_tasks.add(t)
            t.add_done_callback(self._arm_tasks.discard)
        elif hmac.compare_digest(action, cancel_id):
            _LOGGER.info("Arm prompt cancelled from phone")
            t = self.hass.async_create_task(
                self._clear_prompt("cancelled"), name="alula_prompt_cancel"
            )
            self._bg_tasks.add(t)
            t.add_done_callback(self._bg_tasks.discard)
        else:
            _LOGGER.warning("Phone action ignored: it does not match the pending request")

    # ---- commands: bypass / unbypass -------------------------------------

    async def async_bypass_open(self) -> None:
        async with self._cmd_lock:
            try:
                p = self.client.panels[self.device_id]
                if p.arming_level not in (None, LEVEL_DISARM):
                    raise UserError("Bypass only works while the system is disarmed")
                top = (
                    int(p.highest_zone_index)
                    if p.highest_zone_index is not None
                    else 63
                )
                await self.client.request_zone_statuses(self.device_id, 0, top)
                await asyncio.sleep(1.2)
                p = self.client.panels[self.device_id]
                targets = [
                    z
                    for z in p.not_ready_zones
                    if z.bypass_allowed is not False and not is_placeholder(z.name)
                ]
                if not targets:
                    _LOGGER.info("No open bypassable zones")
                    return
                await self._bypass_zones(targets)
                await self.client.request_zone_statuses(self.device_id, 0, top)
                await asyncio.sleep(1)
                self.async_set_updated_data(self.client.panels[self.device_id])
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Bypass open zones failed: %s", err)
                await self._notify_error(self._safe_error("Bypass open zones", err))

    async def _bypass_zones(self, targets: list[Zone]) -> None:
        num, _ = await self.client.async_get_bypass_user(self.device_id)
        user = int(num) if num is not None else 0
        for z in targets:
            resp = await self.client.async_set_zone_bypass(
                self.device_id, z.index, True, user_number=user, wait=True
            )
            reason = self.client.nak_reason(resp)
            if reason:
                raise AlulaError(f"Panel refused bypass of zone {z.index + 1}: {reason}")

    async def async_unbypass_all(self) -> None:
        async with self._cmd_lock:
            try:
                p = self.client.panels[self.device_id]
                if p.arming_level not in (None, LEVEL_DISARM):
                    raise UserError("Unbypass only works while the system is disarmed")
                top = (
                    int(p.highest_zone_index)
                    if p.highest_zone_index is not None
                    else 63
                )
                await self.client.request_zone_statuses(self.device_id, 0, top)
                await asyncio.sleep(1.2)
                p = self.client.panels[self.device_id]
                targets = [z for z in p._configured_zones() if z.bypassed]
                if not targets:
                    _LOGGER.info("No bypassed zones")
                    return
                num, _ = await self.client.async_get_bypass_user(self.device_id)
                user = int(num) if num is not None else 0
                for z in targets:
                    resp = await self.client.async_set_zone_bypass(
                        self.device_id, z.index, False, user_number=user, wait=True
                    )
                    reason = self.client.nak_reason(resp)
                    if reason:
                        raise AlulaError(
                            f"Panel refused unbypass of zone {z.index + 1}: {reason}"
                        )
                await self.client.request_zone_statuses(self.device_id, 0, top)
                await asyncio.sleep(1)
                self.async_set_updated_data(self.client.panels[self.device_id])
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Unbypass all failed: %s", err)
                await self._notify_error(self._safe_error("Unbypass all", err))
