# Alula BAT-Connect for Home Assistant (HACS)

[![Validate](https://github.com/jb9485/ha-alula/actions/workflows/validate.yml/badge.svg)](https://github.com/jb9485/ha-alula/actions/workflows/validate.yml)

Native Home Assistant custom integration for [Alula](https://www.alula.com/) BAT-Connect alarm panels (DSC PowerSeries, Honeywell Vista, etc.) — installable via **HACS** with no Supervisor add-on or MQTT broker required.

Uses the same `api.alula.net` cloud API and WebSocket command path as the Alula Security mobile app (and dealer-branded white labels such as Cove). Arm and disarm go through `changeArmingLevelUsingCode` (or `partitionArmingLevelChange` on ConnectFlex panels), zone bypass goes through `writeMfd zoneBypass` / `zoneUnbypass`, and live state arrives over WebSocket pushes with a lightweight fallback reconciliation poll.

> **Tested on DSC PowerSeries panels**; other panel families may need level-override tuning in Options.
>
> Independent interoperability project. Not affiliated with, endorsed by, or supported by Alula. A security system is safety-critical — put your account on **test mode** with your monitoring company before your first live arm, disarm, or bypass test.

## Installation (HACS)

1. Open **HACS** in Home Assistant.
2. Open the **⋮** menu (top right) → **Custom repositories**.
3. Add `https://github.com/jb9485/ha-alula` with category **Integration**, then click **Add**.
4. Find **Alula BAT-Connect** in HACS and click **Download**.
5. Restart Home Assistant.
6. Go to **Settings → Devices & services → Add integration → Alula BAT-Connect** and sign in with your Alula Security app credentials and (optionally) your 4-digit panel user code.

## Entities

| Entity | Purpose |
|---|---|
| `alarm_control_panel.alula_alarm` | Arm Home / Away / Night and Disarm. Arming needs no code (uses the saved 4-digit code) and handles open zones. **Disarm requires the 4-digit panel code**, checked against the saved code with rate-limiting. |
| `binary_sensor.*` (one per zone) | Open / closed state for every named, installed zone (placeholder `zone N` slots are skipped). |
| Panel status binary sensors | Ready to arm, Alarm, Tamper, **AC failure**, Low battery, Remote arming enabled (informational only — does **not** block commands). |
| `button.*_bypass_open_zones` | Single button to bypass every currently open, bypassable zone (refused while armed). |
| `button.*_unbypass_all` | Clear every bypassed zone (refused while armed; DSC also clears bypasses on disarm). |
| `sensor.*_bypassed_zones` | Human-readable list of currently bypassed zones. |
| `sensor.*_arm_prompt` | `waiting` while a manual arm is held because zones are open; `idle` otherwise. |
| `button.*_bypass_open_zones_and_arm` / `button.*_cancel_arm` | Confirm or cancel a held open-zone arm prompt. |
| `button.*_arm_stay_auto_bypass` / `button.*_arm_away_auto_bypass` | Automation shortcuts: bypass open bypassable zones and arm immediately without prompting. |
| `sensor.alula_alarm_last_poll` | UTC timestamp of the last successful poll (diagnostic). Becomes `unavailable` if polling stalls (`max(300s, 4 × poll_interval)`), for watchdog automations. |

## Open-zone arming & automations

- **Manual arm with open zones:** Pressing Arm Home / Away / Night on the alarm panel card while zones are open holds the arm, creates a persistent notification (and optional actionable `mobile_app_*` notification), and waits up to `prompt_timeout` seconds for **Bypass open zones and arm** or **Cancel arm**.
- **Automation arm with auto-bypass:** Either press `button.*_arm_away_auto_bypass` / `button.*_arm_stay_auto_bypass`, or call `alarm_control_panel.alarm_arm_away` / `alarm_arm_home` with `code: BYPASS` (or `BYPASS_INSTANT`).
- **Automation-only disarm (`alula_auto_disarm`):** Fire the local Home Assistant event `alula_auto_disarm` from an automation's `event:` action (no user in context). It disarms using the saved 4-digit code **only while armed Away** — it will never disarm Stay or Night.

```yaml
# Example arrival automation action
action: event
event: alula_auto_disarm
```

## Options

All settings can be changed at any time under **Settings → Devices & services → Alula BAT-Connect → Configure**:

| Option | Meaning |
|---|---|
| `code` | 4-digit panel user code (used for arming; disarm entries must match it) |
| `poll_interval` | Fallback reconciliation poll in seconds (default `30`, range `10–300`; live updates are WebSocket push) |
| `level_home` / `level_away` / `level_night` | Override panel arming-level byte codes (`0` = auto) |
| `stay_instant` | Arm Home / Stay always with no entry delay (default `false`) |
| `night_instant` | Map Arm Night to Stay with no entry delay when the panel has no Night level (default `true`) |
| `prompt_timeout` | Seconds a manual open-zone arm prompt waits before expiring (default `60`) |
| `notify_services` | Optional comma-separated `mobile_app_*` notify services for actionable prompts |

## Disclaimer

Use at your own risk on your own account and equipment. This is not a replacement for the official Alula Security app. Keep the official app installed and do not rely solely on this integration for life-safety.
