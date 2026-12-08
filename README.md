# Appliance Price Planner

A Home Assistant custom integration that finds the **cheapest time to run a washing
machine or dishwasher program** inside a time window you choose (for example
22:00 → 07:00), using Nord Pool spot prices.

If the appliance is monitored by **WashData** (v0.6+), the planner uses each program's
*learned power curve*. A 60 °C wash that draws 2 kW while heating the water is placed so
that the **heating part** lands in the cheapest quarter-hours, not just the average price.

## Requirements

* Nord Pool (HACS `custom-components/nordpool`) sensor with `raw_today` / `raw_tomorrow`
  attributes, e.g. `sensor.nordpool_kwh_fi_eur_3_10_0255`. 15-minute and 60-minute
  prices both work.
* Optional: WashData (`ha_washdata`) for program power curves.

## Install (Home Assistant OS)

1. Copy the folder `custom_components/appliance_price_planner` into `/config/custom_components/`
   (using the *File editor*, *Studio Code Server* or *Samba share* add-on).
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Appliance Price Planner**.
4. Fill in:
   * **Name**, e.g. *Washing machine*
   * **Electricity price sensor**: `sensor.nordpool_kwh_fi_eur_3_10_0255`
   * **WashData device**: your washer (leave empty for a dishwasher without WashData)
   * **Earliest start / Latest finish**: your default window
   * **Search step**: how often a start time is tested (5 min is fine)
5. Add the integration again for the dishwasher if you want one for each machine.

## Entities (per appliance)

| Entity | Purpose |
|---|---|
| `select.…_program` | WashData programs + **Manual** |
| `time.…_earliest_start` | Window start (change it from the dashboard) |
| `time.…_latest_finish` | Program must be **finished** by this time. Earlier than start = next day |
| `number.…_manual_program_length` / `…_manual_program_energy` | Used when program = Manual |
| `sensor.…_best_start` / `…_best_finish` | Cheapest start and finish time |
| `sensor.…_start_delay` | Minutes from now to best start (for the machine's delay-start setting) |
| `sensor.…_estimated_cost` | Cost of the program at the best time |
| `sensor.…_cost_if_started_at_earliest` | Cost if started at window start (or now) |
| `sensor.…_savings` | Difference between the two |
| `sensor.…_program_energy` | Energy used in the calculation |
| `binary_sensor.…_start_now` | **On** during the best start slot, for automations |

`sensor.…_best_start` attributes: `status`, `window_start`, `window_end`,
`prices_known_until`, `prices_complete`, `start_delay_text` ("6 h 15 min"),
`finish_delay_h` (for machines with a "finish in X h" setting), `alternatives` (top 3
start times at least 30 min apart).

**Status values:** `ok`, `no_fit` (the window is too short or the prices are not known far
enough ahead), `no_prices`, `program_not_found`, `program_not_learned` (WashData has no
power curve for the program yet), `no_load`.

Nord Pool publishes tomorrow's prices around 14:00 Finnish time. Before that,
`prices_complete` is `false` and the plan only uses the hours already known. The plan is
recalculated every minute and updates by itself when the new prices arrive.

## Automation examples

Notify when it is time to start:

```yaml
alias: Washing machine – start now
triggers:
  - trigger: state
    entity_id: binary_sensor.washing_machine_start_now
    to: "on"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "Start the washing machine"
      message: >
        Program {{ states('select.washing_machine_program') }} –
        estimated cost {{ states('sensor.washing_machine_estimated_cost') }} €
        (saves {{ states('sensor.washing_machine_savings') }} €)
```

Tell you which delay to set when you load the machine in the evening:

```yaml
alias: Washing machine – delay hint
triggers:
  - trigger: time
    at: "21:30:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: >
        Best start {{ as_timestamp(states('sensor.washing_machine_best_start')) | timestamp_custom('%H:%M') }},
        set delay {{ state_attr('sensor.washing_machine_best_start','start_delay_text') }}
        (finish in {{ state_attr('sensor.washing_machine_best_start','finish_delay_h') | round(0, 'ceil') }} h).
```

## One-off calculation (action with response)

```yaml
action: appliance_price_planner.find_best_start
data:
  price_entity: sensor.nordpool_kwh_fi_eur_3_10_0255
  program_entity: sensor.washing_machine_profile_cotton_60_count   # a WashData program sensor
  # or: duration_minutes: 150 and energy_kwh: 1.1
  earliest_start: "18:00"
  latest_finish: "07:00"
response_variable: plan
```

## How the calculation works

1. The program becomes a power curve with one value per minute. It comes from WashData's
   `power_profile` (scaled to the program's average kWh) or, for Manual, from a flat
   kWh ÷ length.
2. Every start time in the window is tested, one per search step. Each one must finish
   before *Latest finish*.
3. Cost = Σ (energy in each minute × price of that minute). The cheapest start wins.
