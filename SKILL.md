---
name: garmin-cli
description: Extract health, activity, workout, and performance data from Garmin Connect. Use when users need Garmin fitness data including sleep, HRV, weight, stress, activities, workouts, and performance metrics.
argument-hint: [command] [options]
allowed-tools: Bash
---

# garmin-cli

Extract health, activity, workout, and performance data from Garmin Connect.

## Prerequisites

- Python 3.12+
- Install: `pip install garmin-py` (or `pip install .` from a repo checkout)
- Authentication: run `garmin-cli login`, or use a saved session at `~/.garminconnect`, or set env vars `GARMIN_EMAIL` / `GARMIN_PASSWORD`. For read-only use without a login, export a Garmin Personal API key as `GARMIN_API_KEY`: it covers sleep, HRV, stress, resting HR, SpO2, weight, steps, body battery, daily summaries, activity list and summaries, VO2 max and HR zones; everything else then fails with `AUTH_MISSING` naming the key

## Agent Usage

Always use `--json` for machine-readable output; it works before or after the subcommand (`garmin-cli health sleep --days 7 --json`). The tool returns a JSON envelope on stdout with exit code 0 (success) or 1 (error). Exception: `plan preview`, `plan apply`, `plan reschedule`, and `doctor` exit 1 with an `ok: true` envelope when their result is not complete (`data[0].complete` is false for the plan commands; a failed check for `doctor`), so check `ok` and `complete`, not only the exit code.

Destructive commands (`activity delete`, `workout delete`, `workout unschedule`, `plan apply`, `plan reschedule`) never prompt under `--json` or without a terminal: pass `--confirm` (alias `--yes`/`-y`) or they fail with `INVALID_INPUT`. `plan apply -` (plan on stdin) always needs `--confirm` unless `--dry-run`.

### Success envelope

```json
{
  "ok": true,
  "command": "<group> <subcommand>",
  "date_range": null,
  "count": 7,
  "data": [...]
}
```

`date_range` is `null` for commands that are not scoped to a date range. When a command is date-scoped, it is an object with `from` and `to` ISO dates.

### Error envelope

```json
{
  "ok": false,
  "command": "<group> <subcommand>",
  "error": "Human-readable message",
  "error_code": "RATE_LIMITED"
}
```

### Error codes

| Code | Meaning | Retry? |
|------|---------|--------|
| `AUTH_MISSING` | No credentials or session found | No -- configure auth |
| `AUTH_FAILED` | Credentials or session rejected, or an unsafe or unusable Garmin home or token file | No -- fix credentials, or the path `doctor` reports |
| `MFA_REQUIRED` | Garmin sent a one-time MFA code | Ask the user for the code, then `submit_mfa_code` (MCP), or `garmin-cli login` at a terminal (CLI); `--mfa-code` only works for authenticator-app codes |
| `NOT_FOUND` | Endpoint returned 404 | No |
| `RATE_LIMITED` | 429 (or SSO 427) after 3 retries | Yes -- wait and retry |
| `SERVER_ERROR` | 5xx after 3 retries; creates (workout create/schedule, activity upload) are never retried | Reads: wait and retry. Writes: the write may have landed -- verify remote state (list/calendar) before repeating it |
| `NETWORK_ERROR` | Connection or timeout failure after 3 retries; creates (workout create/schedule, activity upload) are never retried | Reads: check connectivity, retry once. Writes: the write may have landed -- verify remote state before repeating it |
| `INVALID_INPUT` | Bad arguments or conflicting options, or another 4xx from Garmin (message names the status) | No -- fix arguments |
| `INTERRUPTED` | CLI only: Ctrl-C or end of input at a prompt (exit 130) | Only if the user wants to |
| `INTERNAL_ERROR` | Unexpected error | Maybe |

## Commands

### Diagnostics

```bash
garmin-cli --json doctor
garmin-cli --json doctor --fast  # skip the authenticated network probe
```

`doctor` checks Python, the garmin-py and garminconnect versions, configuration, token-store layout and permissions, leftover pre-3.0 `GARTH_HOME` / `~/.garth` settings (informational), the optional MCP install (mcp >=2.2.0,<3), the live session, and MCP write-surface binding. It returns one row per check with a per-check `recovery_hint`, and exits 1 if any check fails; paths are redacted and credentials are never included. With `GARMIN_EMAIL`/`GARMIN_PASSWORD` set, a missing token store or session is not a failure.

### Date range options (health/performance range commands, activity list, workout calendar)

| Option | Effect | Example |
|--------|--------|---------|
| `--date YYYY-MM-DD` | Single day | `--date 2026-03-11` |
| `--days N` | Past N days (inclusive of today) | `--days 7` |
| `--from YYYY-MM-DD --to YYYY-MM-DD` | Explicit range (both inclusive) | `--from 2026-03-01 --to 2026-03-07` |
| `--ahead N` | Next N days (workout calendar only) | `--ahead 7` |
| *(none)* | Health/performance range commands: today. `workout calendar`: the next 7 days. `activity list`: the most recent activities (up to `--limit`). | |

Max range: 90 days. Conflicting options produce `INVALID_INPUT`.

---

### Health

All health commands except `health status` accept the shared date range options. `health status` only accepts `--date` and defaults to today.

```bash
# Sleep -- fields: date, bedtime, wake_time (local ISO), duration_hours, deep_min, light_min, rem_min, awake_min, score
garmin-cli --json health sleep --days 7

# HRV -- fields: date, weekly_avg, last_night, status
garmin-cli --json health hrv --date 2026-03-11

# Weight -- fields: date, weight_kg, bmi, body_fat_pct
garmin-cli --json health weight --days 30

# Body battery -- fields: date, start_level, end_level, max_level (intraday peak); one request per 31 days
garmin-cli --json health body-battery --days 7

# Stress -- fields: date, avg_stress, max_stress
garmin-cli --json health stress --days 7

# SpO2 -- fields: date, avg_spo2, lowest_spo2
garmin-cli --json health spo2 --days 7

# Resting heart rate -- fields: date, resting_hr
garmin-cli --json health resting-hr --days 7

# Training readiness -- fields: date, score, level (morning score, else the
# day's latest), latest_score, latest_level (the day's newest recalculation)
garmin-cli --json health readiness --days 7

# Training status (single day only) -- Garmin's full training-load picture:
# fields: date, training_status, acute_load, chronic_load, acwr, acwr_status,
# load_tunnel_min/max, monthly_load_aerobic_low/high, monthly_load_anaerobic,
# aerobic_low/high_target_min/max, anaerobic_target_min/max, load_balance_status
garmin-cli --json health status --date 2026-03-11

# Steps -- fields: date, total_steps, total_distance, step_goal
garmin-cli --json health steps --days 7

# Daily summary -- fields: date, total_steps, distance_km, active_kilocalories, floors_ascended,
# floors_descended, moderate_intensity_minutes, vigorous_intensity_minutes, resting_heart_rate
# Note: one request for the whole range
garmin-cli --json health daily-summary --days 7

# Intensity minutes -- fields: date, moderate_value, vigorous_value, weekly_goal
garmin-cli --json health intensity-minutes --days 7
```

### AI coach

```bash
# Bounded recovery, load, plan, wellness, execution, data-quality, and provenance snapshot
# (data[0] is the coach_snapshot object). --baseline-days 7-90 (default 28),
# --recent-daily-days 1-9 (default 9), --sport is repeatable; 15 Garmin data requests (19 at --baseline-days 90).
garmin-cli --json coach snapshot --date 2026-03-11
```

Table output shows only the recovery signals (`signal, current_value, baseline_median, absolute_delta, state`); `--format csv` is `INVALID_INPUT`. See the `coach_snapshot` row of the MCP tool table for the full contract.

### Activities

```bash
# List recent activities -- fields: id, date, name, type, distance_km, duration_min, avg_hr, training_load
garmin-cli --json activity list --limit 10
garmin-cli --json activity list --limit 10 --type running
garmin-cli --json activity list --limit 10 --search "morning run"
garmin-cli --json activity list --from 2026-03-01 --to 2026-03-31
garmin-cli --json activity list --days 7

# Get a single activity by ID -- same fields as list
garmin-cli --json activity get 12345678901

# Sport-aware detail. Cycling rides surface power suite (avg/max/normalized,
# TSS, IF); running activities surface cadence_spm, GCT, vertical
# oscillation/ratio, stride length, training effect; pool swims surface
# SWOLF, total strokes, average stroke rate, distance per stroke. JSON
# uses a stable union schema -- every key present (null for sport-
# inapplicable). Includes a top-level `unavailable` array when any
# registry-known metric is not produced.
garmin-cli --json activity get 12345678901 --detail

# Detail + lap data in one envelope (--laps appends `laps` array).
# Pool-swim activities auto-route to per-pool-length rows.
garmin-cli --json activity get 12345678901 --detail --laps

# Lap-by-lap data (run/bike) or per-pool-length data (lap_swimming)
garmin-cli --json activity laps 12345678901

# HR time-in-zone breakdown -- fields: zone, zone_low_bpm, zone_high_bpm, seconds_in_zone, minutes_in_zone
garmin-cli --json activity zones 12345678901

# Weather for an activity -- fields: temp_c, apparent_temp_c, dew_point_c, humidity, wind_speed, wind_gust, wind_direction, wind_direction_compass, condition
# Temperatures are Celsius (Garmin sends Fahrenheit whatever the account's units). No precipitation-probability or icon-code field.
garmin-cli --json activity weather 12345678901

# Metric descriptors for an activity's detail stream -- fields: key, unit, metricsIndex
# Use to discover what metrics a watch recorded before requesting samples
garmin-cli --json activity metrics-describe 12345678901

# Raw per-sample metric time series (one row per sample, ~2000 typical)
# Columns are the watch's metric keys; use --metric (repeatable) to select
garmin-cli --json activity detail-metrics 12345678901 --metric directTimestamp --metric directHeartRate --metric directPower

# Download an activity file to disk -- fields: id, format, path, size_bytes
# --fmt: original (FIT in a ZIP, default), tcx, gpx, kml, csv. Never prints
# binary to stdout; refuses to overwrite unless --force.
garmin-cli --json activity download 12345678901 --fmt gpx --output run.gpx

# Upload an activity file (.fit / .gpx / .tcx) -- fields: file, status, activity_id
garmin-cli --json activity upload run.fit

# Delete an activity (--confirm skips the interactive prompt) -- fields: id, status
garmin-cli --json activity delete 12345678901 --confirm

# Rename an activity -- fields: id, name, status
garmin-cli --json activity rename 12345678901 "Morning tempo"

# Change an activity's sport -- fields: id, type, status
# TYPE_KEY is a typeKey from Garmin's live sport-type table; an unknown key is rejected before any write
garmin-cli --json activity set-type 12345678901 cycling
```

`--limit` defaults to 20 and must be 1-100 (`INVALID_INPUT` otherwise). `activity get --laps` with `--format csv` is rejected; use `activity laps` for lap CSV. `--type` filters by Garmin activity type key (e.g., `running`, `cycling`, `swimming`).

#### Detailed sport-specific metrics glossary

| Metric (output key) | Unit | Sport applicability | What it is |
|---------------------|------|---------------------|------------|
| `norm_power_w` | W | Cycling | Normalized Power -- weighted average that accounts for variable effort |
| `tss` | -- | Cycling | Training Stress Score (depends on FTP being set in Garmin Connect) |
| `intensity_factor` | -- | Cycling | NP / FTP ratio for the ride |
| `avg_cadence_rpm` | rpm | Cycling | Pedal cadence |
| `avg_cadence_spm` | spm | Running | Step cadence |
| `avg_ground_contact_time` | ms | Running | Time foot is in contact with the ground per stride (requires HRM-Pro/Run/Tri or RD pod) |
| `avg_vertical_oscillation` | cm | Running | Vertical "bounce" per stride |
| `avg_vertical_ratio` | % | Running | Vertical oscillation as a percentage of stride length |
| `avg_stride_length` | cm | Running | Average stride length |
| `swolf` | -- | Lap swimming | Strokes + seconds per pool length (lower is better) |
| `total_strokes` | -- | Lap swimming | Total stroke count |
| `avg_stroke_rate` | strokes/min | Lap swimming | Average stroke rate |
| `distance_per_stroke` | m | Lap swimming | Average distance covered per stroke |
| `aerobic_training_effect` | 0.0-5.0 | All sports | Aerobic load impact score |
| `anaerobic_training_effect` | 0.0-5.0 | All sports | Anaerobic load impact score |
| `training_effect_label` | -- | All sports | Garmin's primary-benefit label (e.g. `TEMPO`, `VO2MAX`, `RECOVERY`) |
| `training_load` | -- | All sports | Per-activity training load (EPOC-based); feeds acute/chronic load |
| `workout_id` | -- | All sports | Structured workout this activity executed (null if unplanned) — links plan to execution |
| `vo2max` | mL/kg/min | Run, Bike | Sport-specific vO2max estimate |
| `recovery_time_h` | h | Run, Bike | Recommended recovery hours after the activity |

#### Capability manifest

`activity_get(detail=True)` returns an `unavailable` array (omitted when empty) describing why a metric isn't in the response:

| Reason | Meaning | What an LLM agent should do |
|--------|---------|-----------------------------|
| `not_applicable_to_sport` | The metric doesn't apply to this sport (e.g. SWOLF on a bike ride) | Skip this metric for cross-sport rollups |
| `absent_in_response` | The metric applies to this sport but isn't in the payload (typically: missing FTP/LTHR profile, hardware that doesn't track it, or recent firmware change) | Mention the gap; do not infer a value |

Multisport parents (triathlon, duathlon) union per-child manifests with `leg_index` (0-based) attached to each entry.

### Workouts

```bash
# List saved workouts -- fields: id, name, sport, duration_min, description
garmin-cli --json workout list --limit 10

# Get workout detail -- fields: id, name, sport, duration_min, description, steps_summary, steps[]
garmin-cli --json workout get 12345678901

# Workout calendar (planned workouts + races/events) -- fields: date, id, workout_id,
# workout_schedule_id, name, type, duration_min, description, item_type, is_race,
# primary_event, event_time, location
# item_type distinguishes workouts from events; is_race/primary_event flag target races
garmin-cli --json workout calendar --ahead 7
garmin-cli --json workout calendar --from 2026-03-01 --to 2026-03-14
garmin-cli --json workout calendar --days 7
garmin-cli --json workout calendar --date 2026-04-01

# Create a workout from JSON file -- fields: id, name, sport, duration_min, status
garmin-cli --json workout create workout.json

# Validate and preview the Garmin payload without saving (no login needed for create)
# -- data[0]: dry_run (true), wire_payload
garmin-cli --json workout create workout.json --dry-run

# Create from stdin (pipe from LLM output)
echo '{"name":"Easy Run","sport":"running","steps":[{"type":"warmup","duration":{"type":"time","value":300},"target":{"type":"no.target"}}]}' | garmin-cli --json workout create --stdin

# Create from YAML file
garmin-cli --json workout create workout.yaml

# Update an existing workout (partial -- only fields provided are changed)
garmin-cli --json workout update 12345678901 changes.json
garmin-cli --json workout update 12345678901 changes.json --dry-run  # merged payload, no write

# Delete a workout (--confirm skips interactive prompt)
garmin-cli --json workout delete 12345678901 --confirm

# Schedule a workout to a calendar date
garmin-cli --json workout schedule 12345678901 2026-04-01

# Remove a calendar entry (keeps the workout); SCHEDULE_ID is the workout_schedule_id
# from schedule or calendar, not the workout id -- fields: id, status
garmin-cli --json workout unschedule 987654 --confirm

# Send a workout to a watch (arrives on its next sync); --device defaults to the only
# device that takes workouts of this sport (several: the error lists them); --dry-run resolves only
garmin-cli --json workout send 12345678901 --device 3412345678 --confirm
```

`workout get` includes a `steps` array with structured step data (step_order, step_type, duration_type, duration_value, target_type, target_value_low, target_value_high) and a `steps_summary` string.

`workout create` / `workout update` output fields: `id, name, sport, duration_min, status`

`workout delete` output fields: `id, status`

`workout schedule` output fields: `workout_schedule_id, date, status` (`status` is `scheduled`, or `no_op` when that workout is already on the date; a date holding a different workout fails with `INVALID_INPUT` unless `--allow-multiple`; logged activities on the date are ignored; `workout_schedule_id` is null when Garmin returns no id and the date cannot be re-read)

`workout send` output fields: `workout_id, workout_name, device_id, display_name, status` (`sent`, or `dry_run`). The workout is read first (missing: `NOT_FOUND`, dry-run included); a device qualifies when `workout_capable` and its flag for the workout's sport is not false (a run never goes to an Edge). An unregistered device is `NOT_FOUND`, an ambiguous or unqualified one `INVALID_INPUT`. A send is never retried after a 5xx or timeout, since each accepted send queues another copy; that error says the workout may already be queued, so check the device before resending.

### Training plans

The CLI side of the MCP training-plan tools (same code; `--json` `data[0]` is the tool's result object, see the `training_plan_*` rows of the MCP tool table below).

```bash
# Live diff of a plan file (the training_plan_preview `plan` object, JSON or YAML; '-' = stdin). No writes.
garmin-cli --json plan preview plan.json

# Apply it (Garmin writes). --dry-run equals plan preview; --confirm (--yes/-y) is required with --json,
# without a terminal, or with the plan on stdin ('-') unless --dry-run.
garmin-cli --json plan apply plan.yaml --confirm

# Move one schedule; refused with a conflict if it is no longer on --expected-date or the new date is taken
garmin-cli --json plan reschedule --schedule-id 987654 --new-date 2026-07-12 --expected-date 2026-07-10 --confirm

# Planned vs actual (default: last 7 days; max 28 days; --detail targets adds target comparisons)
garmin-cli --json plan reconcile --from 2026-07-01 --to 2026-07-14 [--detail targets] [--max-activities N]
```

An invalid plan is `INVALID_INPUT` before any Garmin call. `plan preview` prints `complete`, `operations`, `errors`, `conflicts`, and `summary`; `plan apply` and `plan reschedule` print `complete`, `outcome`, `operations`, `errors`, and `conflicts` (table: operations, then conflicts and errors). All three exit 1 with the `ok: true` envelope when `complete` is false; CSV is `INVALID_INPUT` for them. `plan reconcile` table/CSV fields: `date, state, planned, workout_id, activity_id, sport, match, targets`.

---

## Workout JSON Schema Reference

The simplified input schema for `workout create` and `workout update`. All fields use human-readable string keys — no numeric IDs needed. The schema is closed: an unknown or misspelled key at any level (top-level, step, duration, or target) fails validation with a message naming the key and the allowed keys. An update must include at least one of `name`, `sport`, `description`, or `steps`; `description` is capped at 1024 characters. Updating `steps` without `sport` keeps the workout's stored sport, including Garmin sub-sports such as `trail_running` that this schema cannot set. `steps` describes one segment: updating `steps` on a stored workout with several segments fails with `INVALID_INPUT` (other fields can still be updated). Check `write_compatible` from `workout get` first; when it is false, `write_incompatibilities` lists what a rewrite would lose (for example `multiple_segments`, `unsupported_step_note` for steps that carry notes, `unsupported_skip_last_rest` for a repeat that skips its last rest, or `unsupported_exercise` for steps with exercise or weight data).

### Top-level structure

```json
{
  "name": "string (required on create, max 256 chars)",
  "sport": "string (required on create, see sport types)",
  "description": "string (optional)",
  "steps": [ "...step objects (required on create, non-empty)" ]
}
```

### Sport types

| Key | Description |
|-----|-------------|
| `running` | Running / jogging |
| `cycling` | Road / mountain cycling |
| `swimming` | Pool / open water swimming |
| `cardio_training` | Gym cardio / fitness equipment |
| `multi_sport` | Triathlon / duathlon |
| `other` | Any other sport |

`walking`, `hiking` and `fitness_equipment` are rejected with `INVALID_INPUT`: Garmin has no such workout sports and stored them as swimming, yoga and cardio training when tried live on 2026-12-26. Use `other` for a walk or hike, and `cardio_training` instead of `fitness_equipment`. `multi_sport` sends the catalog id, but Garmin rejected a `multi_sport` create with `INVALID_INPUT` when tried live on 2026-12-25.

### Step types

| Type | Purpose | Example |
|------|---------|---------|
| `warmup` | Warm-up period | `{"type":"warmup","duration":{"type":"time","value":600},"target":{"type":"heart.rate.zone","zone":1}}` |
| `interval` | High-intensity work | `{"type":"interval","duration":{"type":"distance","value":400},"target":{"type":"speed.zone","min":3.5,"max":4.0}}` |
| `recovery` | Low-intensity recovery | `{"type":"recovery","duration":{"type":"time","value":90},"target":{"type":"no.target"}}` |
| `rest` | Complete rest | `{"type":"rest","duration":{"type":"time","value":60}}` |
| `cooldown` | Cool-down | `{"type":"cooldown","duration":{"type":"time","value":300},"target":{"type":"open"}}` |
| `repeat` | Repeat group N times | `{"type":"repeat","count":4,"steps":[...]}` |

Max nesting: 2 levels (no repeats inside repeats).

### Duration types

| Type | Value unit | Example |
|------|-----------|---------|
| `time` | seconds | `{"type":"time","value":600}` — 600 = 10 min |
| `distance` | meters | `{"type":"distance","value":1000}` — 1000 = 1 km |

### Target types

| Type | Fields | Example |
|------|--------|---------|
| `no.target` | *(none)* | `{"type":"no.target"}` |
| `open` | *(none)*; alias of `no.target` (Garmin has no open target) | `{"type":"open"}` |
| `heart.rate.zone` | `zone` (1-5), or `min`, `max` (custom bpm range, at most 250) | `{"type":"heart.rate.zone","zone":3}`, `{"type":"heart.rate.zone","min":145,"max":155}` |
| `speed.zone` | `min`, `max` (m/s) | `{"type":"speed.zone","min":3.33,"max":4.17}` |
| `power.zone` | `zone` (1-7), or `min`, `max` (custom watt range, at most 2500) | `{"type":"power.zone","zone":4}`, `{"type":"power.zone","min":240,"max":260}` |
| `cadence.zone` | `min`, `max` (full steps/min for running, e.g. 170-180) | `{"type":"cadence.zone","min":170,"max":180}` |

A heart-rate or power target uses either `zone` or `min`/`max`, never both. Zone numbers follow the athlete's own Garmin zones; `performance zones` lists their bpm and watt bounds.

### Pace/speed reference (running)

| Pace (min/km) | Speed (m/s) | Use |
|---------------|-------------|-----|
| 7:00 | 2.38 | Easy / recovery |
| 6:00 | 2.78 | Easy / base |
| 5:30 | 3.03 | Tempo |
| 5:00 | 3.33 | Threshold |
| 4:30 | 3.70 | Interval / VO2max |
| 4:00 | 4.17 | Fast interval |
| 3:30 | 4.76 | Sprint |

Formula: `speed_ms = 1000 / (pace_min * 60)`

---

## Complete Workout Examples

### Easy 30-minute run

```json
{
  "name": "Easy 30min Run",
  "sport": "running",
  "description": "Recovery run at easy pace",
  "steps": [
    {"type":"warmup","duration":{"type":"time","value":300},"target":{"type":"heart.rate.zone","zone":1}},
    {"type":"interval","duration":{"type":"time","value":1500},"target":{"type":"heart.rate.zone","zone":2}},
    {"type":"cooldown","duration":{"type":"time","value":300},"target":{"type":"heart.rate.zone","zone":1}}
  ]
}
```

### 5x1km intervals

```json
{
  "name": "5x1km Intervals",
  "sport": "running",
  "description": "VO2max interval session",
  "steps": [
    {"type":"warmup","duration":{"type":"time","value":600},"target":{"type":"heart.rate.zone","zone":1}},
    {
      "type":"repeat","count":5,
      "steps": [
        {"type":"interval","duration":{"type":"distance","value":1000},"target":{"type":"speed.zone","min":3.70,"max":4.17}},
        {"type":"recovery","duration":{"type":"time","value":120},"target":{"type":"no.target"}}
      ]
    },
    {"type":"cooldown","duration":{"type":"time","value":600},"target":{"type":"heart.rate.zone","zone":1}}
  ]
}
```

### Cycling power workout

```json
{
  "name": "Sweet Spot Cycling",
  "sport": "cycling",
  "description": "Sweet spot intervals at power zone 3-4",
  "steps": [
    {"type":"warmup","duration":{"type":"time","value":600},"target":{"type":"power.zone","zone":2}},
    {
      "type":"repeat","count":3,
      "steps": [
        {"type":"interval","duration":{"type":"time","value":600},"target":{"type":"power.zone","zone":4}},
        {"type":"recovery","duration":{"type":"time","value":300},"target":{"type":"power.zone","zone":1}}
      ]
    },
    {"type":"cooldown","duration":{"type":"time","value":300},"target":{"type":"open"}}
  ]
}
```

---

## Workflow for LLM agents

```
1. Check auth:      garmin-cli --json login status
2. Create workout:  echo '<json>' | garmin-cli --json workout create --stdin
3. Parse response:  extract "id" from response data[0]
4. Schedule:        garmin-cli --json workout schedule <id> 2026-04-01
5. Verify:          garmin-cli --json workout calendar --from 2026-04-01 --to 2026-04-01
```

---

### Write-specific error codes

| Code | Context | Meaning |
|------|---------|---------|
| `INVALID_INPUT` | `workout create/update` | JSON schema validation failed — check required fields and enum values |
| `INVALID_INPUT` | `workout schedule` | Invalid workout id; the date already holds a different workout (pick another date or pass `--allow-multiple`); or this workout is already on the date but Garmin returned no schedule id (check `workout calendar`; `--allow-multiple` does not override this) |
| `NOT_FOUND` | `workout update/delete/schedule` | Workout ID does not exist |
| `AUTH_FAILED` | Any write command | Session expired (401) or insufficient permissions (403) — re-login |

### Performance

```bash
# Thresholds -- fields: sport, lt_hr_bpm, lt_pace, ftp_watts, weight_kg
garmin-cli --json performance thresholds

# VO2 max -- fields: date, vo2max, sport
garmin-cli --json performance vo2max
garmin-cli --json performance vo2max --date 2026-03-11

# HR and power zone tables -- fields: kind (heart_rate|power), sport, zone, low, high, unit (bpm|W)
# high is the next zone's floor (exclusive); the top HR zone ends at max HR, the top power zone's high is null
garmin-cli --json performance zones

# Race predictions -- fields: race_type, predicted_time_seconds, distance_meters
garmin-cli --json performance race-predictions

# Endurance score -- fields: date, overall_score, endurance_classification
# Note: one API call per day — large ranges may be slow
garmin-cli --json performance endurance-score --days 7

# Hill score -- fields: date, overall_score, endurance_score, strength_score
# Note: one API call per day — large ranges may be slow
garmin-cli --json performance hill-score --days 7

# FTP history -- fields: date, sport, ftp_watts (--sport cycling|running, default cycling)
garmin-cli --json performance ftp-history --days 30

# Heat/altitude acclimation -- fields: date, heat_acclimation_pct, heat_trend,
# altitude_acclimation (meters), altitude_trend, current_altitude
garmin-cli --json performance acclimation --days 7

# Cycling ability -- fields: date, aerobic_endurance, aerobic_capacity, anaerobic_capacity,
# profile_type, aerobic_endurance_feedback, aerobic_capacity_feedback, anaerobic_capacity_feedback
garmin-cli --json performance cycling-ability --days 7

# Power curve (best average power per duration) -- fields: duration_s, power_w, activity_id,
# activity_date (--sport cycling|rowing; Garmin rejects running)
garmin-cli --json performance power-curve --days 90

# Fastest splits per standard distance -- fields: distance_m, time_s, activity_id, activity_date
# (--sport running|cycling, --bests 1-10 efforts per distance)
garmin-cli --json performance fastest-splits --days 90 --bests 3

# Personal records (all-time PRs) -- fields: type_id, label, value, activity_type,
# date, activity_id, activity_name. Labels: fastest_1km_s...fastest_marathon_s,
# longest_run_m, longest_ride_m, total_ascent_m, max_avg_power_20min_w,
# most_steps_day/week/month, longest_goal_streak_days; unmapped typeIds (11, swim
# records 16-22) have label null. Units per suffix: _s seconds, _m meters, _w watts
garmin-cli --json performance personal-records
```

### Devices

```bash
# List registered devices -- fields: device_id, display_name, device_type, last_sync_time, workout_capable
garmin-cli --json device list
```

## Patterns for agents

### Login and check authentication

```bash
# Interactive login (saves session to ~/.garminconnect)
garmin-cli login

# Non-interactive login (for scripting): password from GARMIN_PASSWORD or piped stdin,
# MFA code from --mfa-code or GARMIN_MFA_CODE (--password is deprecated)
printf '%s\n' "$GARMIN_PW" | garmin-cli --json login --email user@example.com --password-stdin

# Check if a session is active
garmin-cli --json login status

# Log out: delete the saved token file
garmin-cli --json login logout
```

Under `--json` or `--format csv`, or with a non-terminal stdin, `login` never prompts: missing credentials fail with `AUTH_MISSING`, and an MFA challenge without a code fails with `MFA_REQUIRED` (exit 1). Every login starts a new challenge, so `--mfa-code` only works for a code valid for it (authenticator app); for emailed or SMS codes, have the user run `garmin-cli login` in a terminal. `--password-stdin` with an empty line fails with `AUTH_MISSING`. `login logout` returns `{"logged_out": true|false}` (exit 0 when nothing existed); it refuses symlinks. Stop a running MCP server before logging out: it keeps its loaded session and may save refreshed tokens again. Login failures from network errors (`NETWORK_ERROR`) or Garmin 5xx (`SERVER_ERROR`) are not credential problems; retry later instead of asking for a new password.

`login status` returns `{"ok": true, ..., "data": [{"authenticated": true, "garmin_home": "..."}]}` when a session is present and `"authenticated": false` when it is missing or Garmin rejects it (exit `0` in both cases). When the session cannot be checked it exits `1` with an error envelope instead: `RATE_LIMITED`, `SERVER_ERROR`, or `NETWORK_ERROR` when Garmin throttles, fails, or is unreachable (the session may still be fine; retry later), and `AUTH_FAILED` when the Garmin home path is unusable.

After login, verify the session is usable:

```bash
garmin-cli --json health status
```

If this returns `ok: true`, the session is valid. If `AUTH_MISSING` or `AUTH_FAILED`, run `garmin-cli login` first.

### Parse JSON output

```python
import json
import subprocess

result = subprocess.run(
    ["garmin-cli", "--json", "health", "sleep", "--days", "7"],
    capture_output=True, text=True
)
envelope = json.loads(result.stdout)
if envelope["ok"]:
    for row in envelope["data"]:
        print(row["date"], row["score"])
else:
    print(f"Error: {envelope['error_code']} - {envelope['error']}")
```

### Rate limiting

Garmin Connect enforces rate limits. The CLI retries 3 times with backoff (2s, 4s, 8s) for 429/5xx and connection/timeout failures (creates retry only on 429). If you still get `RATE_LIMITED`, wait 30-60 seconds before retrying. Space sequential calls by at least 1 second.

### CSV output

Use `--format csv` instead of `--json` when piping to data tools:

```bash
garmin-cli --format csv health sleep --days 30 > sleep.csv
```

## Output format reference

| Flag | Format | Stdout content |
|------|--------|---------------|
| *(default)* | Table | Human-readable table |
| `--json` | JSON | Envelope with `ok`, `command`, `count`, `data`, `date_range` |
| `--format csv` | CSV | Header row + data rows |
| `--format json` | JSON | Same as `--json` |

---

## MCP Server (Alternative)

For Claude Code/Desktop integration via MCP protocol instead of shell commands (`pip install "garmin-py[mcp]"`, then `claude mcp add --transport stdio garmin -- garmin-cli mcp-server`). Installation, client setup, HTTP transports and the bearer token, read-only mode, the write audit log, file access, resources, URI templates, and prompts are described in the [README MCP Server section](README.md#mcp-server). The tool contracts follow.

### Available tools

Read tools plus write tools for workouts (`workout_create`, `workout_schedule`, `workout_update`, `workout_delete`, `workout_unschedule`, `workout_send_to_device`) and activities (`activity_download`, `activity_upload`, `activity_delete`, `activity_rename`, `activity_set_type`) are exposed. AI-coaching tools add bounded snapshots, plan reconciliation, read-only preview, and stateless application. Mutating write tools carry the SDK `destructive_hint` annotation; workout create and update accept `dry_run=True` for a no-write preview. The activity file tools are confined to `GARMIN_MCP_FILE_ROOT` (default `~/Downloads/garmin-py`, created 0700 on first download; a custom value must be an absolute path); the CLI `activity download` / `activity upload` commands are not.

| Tool | Parameters | Returns |
|------|-----------|---------|
| `health_sleep` | `start_date?` or `days?`, `end_date?` | `{count, rows}` |
| `health_hrv` | `start_date?` or `days?`, `end_date?` | `{count, rows}` |
| `health_weight` | `start_date?` or `days?`, `end_date?` | `{count, rows}` |
| `health_daily_summary` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — `date`, `total_steps`, `distance_km`, `active_kilocalories`, `floors_ascended`, `floors_descended`, `moderate_intensity_minutes`, `vigorous_intensity_minutes`, `resting_heart_rate` (one request for the whole range) |
| `health_steps` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — steps, distance, step goal (native range API; one request per 28 days) |
| `health_intensity_minutes` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — moderate/vigorous minutes, weekly goal (native range API; one request per 31 days) |
| `health_body_battery` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — `date`, `start_level`, `end_level`, `max_level` (intraday peak); one request per 31 days |
| `health_stress` | `start_date?` or `days?`, `end_date?` | `{count, rows}` |
| `health_spo2` | `start_date?` or `days?`, `end_date?` | `{count, rows}` |
| `health_resting_hr` | `start_date?` or `days?`, `end_date?` | `{count, rows}` (one request for the whole range, plus one when it has no value for the last date) |
| `health_readiness` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — one row per day: `score`/`level` are the morning (`AFTER_WAKEUP_RESET`) score, else the day's latest; `latest_score`/`latest_level` are the day's newest recalculation (one request for the whole range) |
| `health_training_status` | `date` | `{count, rows}` — training status plus acute/chronic load, ACWR, load tunnel, monthly load-focus buckets and targets, load-balance status |
| `activity_list` | `limit?`, `offset?`, `activity_type?`, `search?`, `start_date?`, `end_date?` | `{count, rows, truncated, next_offset?}` — newest first; `truncated` is true when a full page came back, then pass `next_offset` as `offset` (the pre-3.0 `start` argument is rejected). `start_date`/`end_date` (YYYY-MM-DD) must be provided together; `activity_type` is a Garmin typeKey (e.g. `running`, `cycling`) |
| `activity_get` | `activity_id`, `detail?` | `{count, rows, children?, unavailable?}` — `detail=true` projects sport-aware metrics (running dynamics, cycling power, swim aggregates, training response) under a stable union schema and adds an `unavailable[]` capability manifest when non-empty |
| `activity_weather` | `activity_id` | `{count, rows}` — `temp_c`, `apparent_temp_c`, `dew_point_c` in Celsius |
| `activity_laps` | `activity_id`, `offset?` | `{count, rows, total, truncated, next_offset?}` — at most 100 per-lap rows (run/bike) or per-pool-length rows (lap_swimming). Use `offset=next_offset` to continue. Auto-routes pool swim to typed_splits backend method. Multisport parents fan out to each child leg's laps with a 0-based `leg_index` stamped on every row |
| `activity_hr_zones` | `activity_id` | `{count, rows}` — one row per HR zone with `zone`, `zone_low_bpm`, `zone_high_bpm`, `seconds_in_zone`, `minutes_in_zone` |
| `activity_metrics_describe` | `activity_id` | `{count, rows}` — descriptors for the metric stream: `key`, `unit`, `metricsIndex`. Use to discover what metrics a watch recorded for a specific activity |
| `activity_detail_metrics` | `activity_id`, `metrics?`, `max_samples?` | `{count, rows, samples_total, samples_returned, stride}` — deterministic whole-stream stride sample keyed by metric key. `max_samples` defaults to 0 (auto: sample cap sized to the column count under a ~2400-cell budget, clamped to 100..1000) or an explicit 100..5000. Rows are timestamp-aligned, so fetch all needed channels in one call; lower `max_samples` rather than splitting channels across calls. Pass `metrics` as a comma-separated key list (from `activity_metrics_describe`) to reduce columns |
| `workout_list` | `limit?` | `{count, rows}` |
| `workout_get` | `workout_id` | `{count, rows}` |
| `workout_calendar` | `start_date`, `end_date` | `{count, rows}` — scheduled workouts plus races/events. Rows retain compatibility `id` and add `workout_id` for template/activity joins plus `workout_schedule_id` for unscheduling. Includes Garmin Coach (adaptive plan) sessions that Garmin's calendar pages omit. |
| `workout_create` | `workout`, `dry_run?` | `{count, rows}` — `ok: true, action: "created", workout_id` on success; `ok: true, dry_run: true, wire_payload, validation_report` on dry-run; `ok: false, error_code: "INVALID_INPUT", errors` on validation failure. Dry-run skips all Garmin contact. |
| `workout_schedule` | `workout_id`, `date`, `allow_multiple?` | `{count, rows}` — `ok: true, action: "scheduled", workout_id, workout_schedule_id, date` (`workout_schedule_id` may be null when Garmin returns none); `action: "no_op"` without writing when the workout is already scheduled that day. A date holding a different workout is refused (`INVALID_INPUT`) unless `allow_multiple=true`; the same workout already on the date without a schedule id is always refused; logged activities do not count. **Destructive.** |
| `workout_update` | `workout_id`, `workout`, `dry_run?` | `{count, rows}` — `ok: true, action: "updated", workout_id` on success; dry-run returns the merged wire payload (one Garmin read, no write). Merge semantics preserve `workoutId`/`ownerId`/`createdDate`/`atpPlanId`. **Destructive.** |
| `workout_delete` | `workout_id` | `{count, rows}` — `ok: true, action: "deleted", workout_id`. **Destructive.** |
| `workout_unschedule` | `schedule_id` | `{count, rows}` — `ok: true, action: "unscheduled", schedule_id`. Removes a calendar entry (the workout template is preserved); `schedule_id` is the `workout_schedule_id` returned by `workout_schedule`, not the workout id. **Destructive.** |
| `workout_send_to_device` | `workout_id`, `device_id?`, `dry_run?` | `{count, rows}` — `ok: true, action: "sent", workout_id, workout_name, device_id, display_name`; dry-run reads the workout (missing: `NOT_FOUND`) and returns `dry_run: true` with the resolved device, sending nothing. Without `device_id` the only device that takes workouts of the workout's sport is used; several fail with an error listing their ids and names. A 5xx or timeout error says the workout may already be queued. Delivered on the device's next sync; each send queues another copy (`idempotent_hint: false`). **Destructive.** |
| `coach_snapshot` | `date?`, `baseline_days?`, `recent_daily_days?`, `include_extended_daily_baselines?`, `sports?` | Bounded recovery baselines, activity-derived weekly load, current Garmin training status, upcoming plan (today plus six days), wellness rows (readiness, SpO2, steps, weight), execution, data quality, and request provenance. `date` defaults to today in the athlete's Garmin profile timezone. Default cost is 15 Garmin data calls and at most 19 (90-day baseline; session check, timezone lookup and retries are not counted); `recent_daily_days` accepts 1-9. With only a Personal API key, sections the key does not cover are listed in `unavailable` with reason `requires_session` and `complete` is false. A terminal 429 preserves fetched sections with `complete=false`, `aborted=true`. **Read-only.** |
| `training_plan_reconcile` | `start_date`, `end_date`, `detail?`, `max_activities?` | Planned-versus-actual entries with exact/inferred/ambiguous match state and request provenance. Range max 28 days; activity cap max 100. `detail="targets"` compares HR, pace, power, and cadence for matched running/cycling activities (power zone numbers resolve to watts from the workout sport's zone table, shown as `resolved_band`; stream-based scores carry `scope: "whole_activity"`) using zones/laps first and at most 10 streams per call (1000 samples each) only when needed; per-target coverage and quality distinguish missing sensors as `insufficient_data`. **Read-only.** |
| `training_plan_preview` | `plan` | Strict validation (one entry per date, canonical YYYY-MM-DD) plus a live, normalized `create_template`/`schedule`/`keep`/`move`/`replace`/`unschedule` diff; conflicts report `source_schedule_changed` or `destination_occupied` (an occupant the plan itself vacates through another entry's verified source or a removal is not a conflict, so swaps, chained shifts, and removal plus replacement on one date are allowed). Already-applied moves and removals preview as `keep`/`no_op`. A calendar read that Garmin could not complete is an error, never a diff. Performs no write. **Read-only.** |
| `training_plan_apply` | `plan` | Revalidates and rereads live state, writes destinations first, removes sources last (an entry's own same-date `replace_schedule_id` source is deleted only after its replacement is scheduled; a schedule the plan vacates for another entry's destination is removed just before that destination is written), and reports per-operation state plus `complete`, `no_op`, `compensated`, `partial`, or `unknown`. Compensation only touches identifiers returned by this call's own writes: it removes new schedules first, then reschedules removed sources, each verified by its new id, workout, and date (a restore Garmin returns no id for must show up as exactly one new row, or it is `unknown`) (`restore_source` operations report the old `schedule_id` and the new `restored_schedule_id`). Restored schedules get new ids, so re-run `training_plan_preview` and rebuild the plan before retrying a compensated apply. No `confirm` parameter exists; client approval must precede invocation. **Destructive.** |
| `training_plan_reschedule` | `schedule_id`, `new_date`, `expected_date` | Verifies the expected source date, returns a `destination_occupied` conflict without writing when the new date already holds a different workout, schedules/verifies the destination before source removal, and compensates a failed move when possible. A calendar read that Garmin could not complete fails the call with nothing written when it comes before the write; after the write, the move still completes when Garmin returned the new schedule's id and the calendar shows it (unless the read was rate-limited or the session is gone), and is otherwise reported as `compensated` or `unknown`. **Destructive.** |
| `activity_download` | `activity_id`, `fmt?` (`original`\|`tcx`\|`gpx`\|`kml`\|`csv`), `output_path?`, `overwrite?` | `{count, rows}` — `ok: true, action: "downloaded", activity_id, format, path, size_bytes`. Writes the file inside `GARMIN_MCP_FILE_ROOT` (default `activity_<id><ext>` in `~/Downloads/garmin-py`); relative `output_path` is under the root, and escapes, `..`, or any symlinked path component are rejected; raw bytes are never returned. Refuses to overwrite an existing file unless `overwrite=true`. **Destructive** (overwrite can replace a file). |
| `activity_upload` | `file_path` (.fit/.gpx/.tcx, inside `GARMIN_MCP_FILE_ROOT`; relative paths are under the root) | `{count, rows}` — `ok: true, action: "uploaded", status, activity_id`; a missing, outside-root, symlinked, or non-file path returns `File not available under GARMIN_MCP_FILE_ROOT`. `status` is `rejected` when Garmin declines the import (e.g. duplicate); `activity_id` is then null. |
| `activity_delete` | `activity_id` | `{count, rows}` — `ok: true, action: "deleted", activity_id`. **Destructive.** |
| `activity_rename` | `activity_id`, `name` | `{count, rows}` — `ok: true, action: "renamed", activity_id, name`. **Destructive** (replaces the stored title). |
| `activity_set_type` | `activity_id`, `type_key` | `{count, rows}` — `ok: true, action: "type-updated", activity_id, type`. `type_key` is resolved against Garmin's live sport-type table; unknown keys are rejected before any write. **Destructive** (replaces the sport classification). |
| `performance_race_predictions` | *(none)* | `{count, rows}` — predicted times for 5K, 10K, half marathon, marathon |
| `performance_endurance_score` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — endurance score and classification (one API call per day) |
| `performance_hill_score` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — hill score, endurance score, strength score (one API call per day) |
| `performance_thresholds` | *(none)* | `{count, rows}` |
| `performance_vo2max` | `date?` | `{count, rows}` |
| `performance_zones` | *(none)* | `{count, rows}` — one row per HR or power zone: `kind`, `sport`, `zone`, `low`, `high` (max HR for the top HR zone, null for the top power zone), `unit` |
| `performance_personal_records` | *(none)* | `{count, rows}` — all-time PRs with human-readable `label` (null for unmapped typeIds) |
| `performance_ftp_history` | `start_date?` or `days?`, `end_date?`, `sport?` (`cycling`\|`running`) | `{count, rows}` — daily `date`, `sport`, `ftp_watts` |
| `performance_acclimation` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — daily heat acclimation %, acclimated altitude (m), trend labels, current altitude |
| `performance_cycling_ability` | `start_date?` or `days?`, `end_date?` | `{count, rows}` — daily aerobic endurance / aerobic capacity / anaerobic capacity scores, `profile_type`, and Garmin feedback keys |
| `performance_power_curve` | `start_date?` or `days?`, `end_date?`, `sport?` (`cycling`\|`rowing`) | `{count, rows}` — `duration_s`, `power_w`, and the `activity_id`/`activity_date` that set it |
| `performance_fastest_splits` | `start_date?` or `days?`, `end_date?`, `sport?` (`running`\|`cycling`), `bests_per_distance?` (1-10) | `{count, rows}` — `distance_m`, `time_s`, `activity_id`, `activity_date` |
| `device_list` | *(none)* | `{count, rows}` — registered devices with type and last sync |
| `login_status` | *(none)* | `{authenticated, garmin_home, personal_api_key, error_code?, detail?}` — `error_code` (`RATE_LIMITED` / `SERVER_ERROR` / `NETWORK_ERROR`) is set when Garmin could not be asked, so `authenticated: false` does not mean logged out; when the session is missing or rejected, no credentials are set and `personal_api_key` is true, `detail` lists the reads that still work through the user's Personal API key |
| `server_doctor` | `fast?` | `{count, rows}` — non-raising Python, package-version, config, token-store, session, Personal API key, and MCP write-surface diagnostics. `fast=true` skips the network probes. **Read-only.** |
| `submit_mfa_code` | `mfa_code` | `{authenticated, garmin_home}` — completes a login that failed with `MFA_REQUIRED`; ask the user for the one-time code Garmin sent them. Codes are single-use: on failure, retry the original tool call to trigger a fresh code |
| `report_snapshot` | `kind` (`morning`\|`evening`\|`weekly`), `date?` | `{kind, date_range, sections, unavailable?}` — one composite call that fans out the day's (or week's) reads server-side. `sections` maps section name → rows (same shapes as the per-domain tools). Sections with no data are empty and listed in `unavailable` with a `reason` (`not_found`\|`no_data`, or `requires_session` when only a Personal API key is configured and it does not cover the section). `date` (YYYY-MM-DD) defaults to today in the athlete's Garmin profile timezone (not the server host's); `weekly` covers the anchor day and the six prior days. |

Dates use `YYYY-MM-DD` format. Max primitive date range: 90 days. Health and performance range tools take `start_date` or `days` (1-90, not both); `end_date` defaults to today in the athlete's Garmin profile timezone. `workout_create`, `workout_update`, `training_plan_preview`, and `training_plan_apply` publish typed input schemas: a wrong type or unknown key fails as a ToolError naming the field path before the tool runs, while rule violations (zone limits, one entry per date) still return the `INVALID_INPUT` result. `mcp-server --read-only` (or `GARMIN_MCP_READ_ONLY=1`) leaves out every write tool. Garmin failures surface as MCP ToolError text (prefixed by the SDK with `Error executing tool <name>: `; parse from the first `{`) containing a JSON object with `error_code`, `category`, `message`, `recovery_hint`, and `retry_after_seconds` so clients can branch without parsing prose. The retry delay is populated for `RATE_LIMITED` and `null` otherwise.

#### AI-coaching tool sequence

Use `coach_snapshot` for evidence and `training_plan_reconcile(detail="summary")` for adherence. Keep coaching judgments in the AI host: the server reports neutral deltas, sample counts, Garmin status values, and missing-data state. If a plan change is requested, call `training_plan_preview`, present its live diff to the user, and invoke `training_plan_apply` only after the MCP client obtains human approval. Reapplying an already completed plan is a no-op when the calendar or normalized inline workout is equivalent.

The training-plan schema is closed: unknown fields fail validation. Each entry has a stable `entry_id`, a date, and exactly one of `workout_id` or an inline simplified `workout`; moves, replacements, and removals also require the source schedule ID and expected source date. Preview and apply are stateless and always treat live Garmin calendar state as authoritative.

#### `report_snapshot` section composition

Use `report_snapshot` to build a recurring morning/evening/weekly report in a single tool call instead of orchestrating a dozen individual reads. Each `kind` returns a fixed set of sections:

| `kind` | Sections |
|--------|----------|
| `morning` | `sleep`, `hrv` (last night), `readiness`, `body_battery`, `planned_today` |
| `evening` | `steps`, `intensity_minutes`, `stress`, `body_battery`, `activities_today`, `planned_tomorrow` |
| `weekly` | `sleep`, `hrv`, `stress`, `steps`, `resting_hr`, `body_battery` (7-day), `activities`, `endurance_score`, `race_predictions` |

Because the section set is fixed, a report can never silently drop a metric: an absent metric is an empty section plus an `unavailable` entry, so the agent can state the gap rather than infer a value. Auth, rate-limit, and server/network failures fail the whole call (the snapshot would be untrustworthy); only per-day "no data" gaps degrade to `unavailable`.

`date_range` reports the anchor day (or the 7-day window for `weekly`). The `evening` `planned_tomorrow` section deliberately holds the day *after* the anchor and so falls outside `date_range` — it is a forward-looking section, not part of the reported window.

Latency note: `weekly` (and the `endurance-score`/`hill-score` reads generally) fan out one upstream request per day; snapshot sections and per-day requests run on bounded thread pools (`GARMIN_CLI_FETCH_CONCURRENCY`, default `4`), so a weekly snapshot takes a few seconds. `GARMIN_CLI_DAILY_CALL_DELAY` (seconds, default `0.5`) still throttles how fast per-day requests are submitted — tune it down if your MCP client times out, up (or set concurrency to `1`) to be gentler on Garmin's rate limits.

`activity_get(detail=true)` may carry an `unavailable[]` array (omitted when empty) annotating registry-known metrics with `not_applicable_to_sport` (the metric isn't meaningful for the sport) or `absent_in_response` (the metric applies but the upstream payload didn't include it). Multisport parents union per-child manifests with a 0-based `leg_index` attached. `activity_laps`, `activity_hr_zones`, and `activity_metrics_describe` do not carry the manifest; use `activity_get(detail=true)` for sport-applicability checks.

There is no separate swim-lengths tool: `activity_laps` returns pool lengths for `lap_swimming`.

SKILL.md remains the default and simpler integration method. Use MCP when you want native tool semantics without shell command parsing.
