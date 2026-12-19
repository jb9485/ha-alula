# Changelog

## 1.0.1

- Add high-resolution HACS / Home Assistant brand assets (`icon.png` 256×256, `icon@2x.png` 512×512, `logo.png` 256×256).
- Move third-party attribution to `NOTICE` so GitHub cleanly detects the `MIT` license.

## 1.0.0

- Initial HACS custom integration rebuilt from `jb9485/ha-alula-addon` v0.3.2.
- Runs natively inside Home Assistant Core without Supervisor add-ons or an MQTT broker.
- Preserves all v0.3.2 panel behavior: WebSocket push + fallback poll, 4-digit disarm PIN verification with rate-limiting, no-PIN arming with open-zone prompt and auto-bypass shortcuts, single "Bypass open zones" and "Unbypass all" buttons, automation-only `alula_auto_disarm` event (Away only), and `sensor.alula_alarm_last_poll` watchdog sensor.
- Adds native Home Assistant UI config flow, options flow, re-authentication flow, and redacted diagnostics.
