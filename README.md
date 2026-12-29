<p align="center">
  <img src="https://raw.githubusercontent.com/thomasgregg/elco-aerotop/main/custom_components/elco_aerotop/brand/icon@2x.png" width="160" alt="ELCO Heat Pumps icon">
</p>

<h1 align="center">ELCO Heat Pumps for Home Assistant</h1>

<p align="center">
  Monitor and control ELCO AEROTOP, AQUATOP and hybrid heat pumps via Remocon NET. Includes the <strong>ELCO Heat Pump</strong> dashboard card.
</p>

<p align="center">
  <a href="https://github.com/thomasgregg/elco-aerotop/actions/workflows/validate.yml"><img src="https://github.com/thomasgregg/elco-aerotop/actions/workflows/validate.yml/badge.svg" alt="Validation status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/thomasgregg/elco-aerotop" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Marketplace-Listed-41BDF5" alt="Listed in the Home Assistant Marketplace">
</p>

<details>
<summary><strong>Contents</strong></summary>

- [Overview](#overview)
- [Included dashboard card](#included-dashboard-card)
- [Installation](#installation)
- [Home Assistant setup](#home-assistant-setup)
- [Options and data updates](#options-and-data-updates)
- [Compatibility](#compatibility)
- [What you can do](#what-you-can-do)
- [Entities](#entities)
- [Other dashboard layouts](#other-dashboard-layouts)
- [Annual performance](#annual-performance)
- [Holidays](#holidays)
- [Troubleshooting](#troubleshooting)
- [Diagnostics and privacy](#diagnostics-and-privacy)
- [Documentation](#documentation)
- [Development](#development)
- [Support and contributions](#support-and-contributions)
- [Disclaimer](#disclaimer)

</details>

## Overview

Monitor your ELCO heat pump and control heating and hot water in Home Assistant.
The integration polls Remocon NET over the internet and requires a Remocon account.
You can use BSB and Galevo gateways together.

## Included dashboard card

See the heat pump, heating circuit and hot-water tank together. Tap **Heating circuit** or **Hot water** to open the corresponding Home Assistant controls.

![Flow card showing an active heating circuit at 43.3 °C, a 23.0 °C room target in Automatic mode and the hot-water output off](docs/images/elco-flow-card.png)

On **Galevo EM20**, the card automatically shows **Charging (estimated)** when the temperature readings indicate hot-water charging. If a valve diverts heat to the tank, an optional [priority setting](docs/flow-card.md#hot-water-priority) adjusts the displayed flow direction.

On supported **Galevo hybrids** without a charging signal, the card shows the [tank charge mode](docs/flow-card.md#tank-charge-mode) under **Hot water**. Tap the mode to open its selector when the gateway allows changes. **Fast** describes the selected setting. The boiler can still be off.

On both **BSB and Galevo**, the card leaves [Supply target](docs/flow-card.md#when-a-reading-appears) blank during confirmed heating circuit standby. The measured supply temperature stays visible.

[Card setup and controls](docs/flow-card.md) · [Colors, symbols and operating states](docs/flow-card.md#colors-and-operating-states)

## Installation

### Option 1: Marketplace (recommended)

[![Open ELCO Heat Pumps in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=thomasgregg&repository=elco-aerotop&category=integration)

1. Use the button above or go to **Settings → Marketplace** and search for **ELCO Heat Pumps**.
2. Select **Install** and confirm.
3. Restart Home Assistant if prompted.
4. Continue with [Home Assistant setup](#home-assistant-setup).

### Option 2: Manual installation

1. Download `elco_aerotop.zip` from the chosen [GitHub release](https://github.com/thomasgregg/elco-aerotop/releases)
   or check out the Git branch you want to install.
2. Extract the contents of `elco_aerotop.zip` into the directory below, or copy the
   complete `custom_components/elco_aerotop` directory from the repository.

   ```text
   <home-assistant-config>/custom_components/elco_aerotop
   ```

3. Verify that `manifest.json` is directly inside `custom_components/elco_aerotop`.
4. Restart Home Assistant.
5. Continue with [Home Assistant setup](#home-assistant-setup).

## Home Assistant setup

If setup doesn’t open automatically, go to **Settings → Devices & services → Add integration**
and search for **ELCO Heat Pumps**. Enter your Remocon account details and submit the form.

| Field | Required | Default | Description |
|---|:---:|---|---|
| Email | Yes | — | Email address used to sign in to Remocon.net. |
| Password | Yes | — | Remocon.net account password. |
| Remocon.net URL | No | `https://www.remocon-net.remotethermo.com` | Service base URL. Keep the default unless the plant uses another branded Remocon endpoint. |
| Gateway ID | No | — | Enter the gateway ID or paste the plant dashboard URL. Leave blank for account discovery. |

After sign-in, Home Assistant selects the gateway automatically if only one is available.
If several are available, choose one and repeat setup for each additional gateway.
Setup rejects unsupported controller families.

The device name includes the gateway ID so you can tell multiple heat pumps apart.
If Remocon omits the model, Home Assistant shows **Heat Pump / BSB** or **Heat Pump / Galevo**.

When you paste a plant dashboard URL, the integration extracts the gateway ID and discards
browser navigation parameters.

### Add the dashboard card

Choose **Edit dashboard → Add card → ELCO Heat Pump**. The card matches the entities
for your gateway and heating circuit automatically. For a ground-source installation
such as the AQUATOP S, choose **Edit card → Diagram appearance → Heat pump symbol → Ground heat**.

The card and editor follow your Home Assistant profile language. They support English,
French and German and use English for other languages. See the [card guide](docs/flow-card.md)
for maintenance messages, temperature differences and display options.

## Options and data updates

Open **Settings → Devices & services → ELCO Heat Pumps → Configure** for the gateway you want to change.
Home Assistant reloads that gateway when you save the options.

The **polling interval** defaults to one hour (3,600 seconds). You can set it from 60 to 3,600 seconds.
Shorter intervals make it easier to catch brief defrost cycles but increase traffic to Remocon.

Galevo offers two optional settings. Both are off by default.

- [Schedule-aware editing](docs/entities.md#schedule-aware-hot-water-target-opt-in) lets you change the hot-water target for the active period. During a reduced period, for example, you edit the economy target. With this option off, **Time Based** mode edits scheduled comfort.
- On **EM20** systems, the [experimental estimate](docs/entities.md#estimated-charging-trial) uses tank temperature as well as flow. The [flow estimate](docs/entities.md#default-flow-estimate) works automatically when both required readings are available.

### When readings update

| When | What updates |
|---|---|
| Configured interval | Temperatures, heating and hot-water controls, operating status and warnings |
| Hourly | Galevo hot-water program and consumption reports, BSB maintenance, runtime and energy counters |
| Every 24 hours | Tank charge mode, separate BSB settings, equipment details and annual records |
| **Refresh** on the device | Current readings, supported controller settings and the Galevo hot-water program |
| After a change in Home Assistant | The affected setting is read back for confirmation |

If you change **Tank charge mode** in Remocon, press **Refresh** to see it sooner.
This leaves the hourly and daily schedules in place. Home Assistant retries temporarily
unavailable readings automatically. [Refresh timing and recovery](docs/discovery.md#refresh-timing)

## Compatibility

The integration supports Remocon.net gateways with BSB or Galevo controllers. Check the
controller family because installations with the same heat pump model can use different
controllers. The gateway's reported capabilities determine the available features.

The integration selects the read protocol from `data.plant.systemType` in Remocon's
`Features` response. In Home Assistant diagnostics, look for `data.discovery.system_type`.

| Supported controller | `systemType` |
|---|---|
| BSB | `5` |
| Galevo | `3` |

Remocon's browser dashboard routes are separate from these JSON reads. Use the reported
`systemType` to identify the integration's controller family, even if the portal opens
`/R2/Plant/Index/` or a manually entered `/R2/BsbPlantDashboard/Index/` URL returns 404.
Supported features can vary with gateway firmware, connected probes, and installed options.
See the [Remocon read protocol](docs/protocol.md#reading-state).

### Field reports

These examples show what owners verified on their installations. Features depend on the
gateway, controller and connected equipment.

| ELCO model | What owners verified |
|---|---|
| AEROTOP SPK and SPLIT | [SPK readings](https://github.com/thomasgregg/elco-aerotop/issues/6#issuecomment-7225071254) and [SPLIT monitoring and controls](https://github.com/thomasgregg/elco-aerotop/issues/1#issuecomment-7154338554) |
| AQUATOP S | [Thermostat targets and mode changes](https://github.com/thomasgregg/elco-aerotop/issues/9#issuecomment-7384498991), [dashboard card](https://github.com/thomasgregg/elco-aerotop/issues/16#issuecomment-7547260917) and [source temperature readings on the S11](https://github.com/thomasgregg/elco-aerotop/issues/2#issuecomment-6792821726) |
| AEROTOP Hybrid Flex | [Heating, hot-water schedule, target and energy readings](https://github.com/thomasgregg/elco-aerotop/issues/42#issuecomment-8037826884), [tank charge mode changes in both directions](https://github.com/thomasgregg/elco-aerotop/issues/52#issuecomment-8068806743) and [desktop card controls](https://github.com/thomasgregg/elco-aerotop/issues/54#issuecomment-8091014359) |

Standalone boilers and other Remocon products are unverified.

When reporting a working or non-working model, include the exact heat pump model, gateway type,
reported `systemType` if available, firmware version if known, number of heating zones, and which
entities were returned. Do not post credentials, gateway IDs, serial numbers, authentication
tokens, cookies, or unredacted payloads.

## What you can do

| Feature | BSB (`systemType: 5`) | Galevo (`systemType: 3`) |
|---|---|---|
| **Room heating and cooling** | A thermostat per supported zone. Cooling controls follow the controller's cooling-active flag. | A thermostat per supported zone. The selected plant mode determines whether the thermostat controls heating or cooling. |
| **Zone temperature targets** | Adjust comfort and reduced temperatures in the active season. | Adjust comfort and reduced temperatures in the active season. |
| **Domestic hot water** | Native water heater with Off, On, and Eco where offered, plus comfort and reduced targets. | Native water heater with Disabled, Time Based, and Always active. Eco (GREEN) is shown read-only when active. Adjust scheduled comfort and economy in Time Based mode, or the always-active target in Always active mode. |
| **Tank charge mode** | — | On [hybrid systems](docs/discovery.md#hybrid-tank-charge-mode), view the mode and choose Standard, Heat pump only or Fast when permitted. |
| **Whole-system mode** | — | Select from the plant's offered modes, such as Summer, Winter, Heating Only, Cooling, Cooling Only, and Off. |
| **Holidays** | View holidays in a read-only zone calendar. Start, extend, or cancel the current holiday. Zone 1 offers Reduced or Frost protection. | Enter plant-wide start and end dates. Use the Holiday switch to submit or cancel the period. |
| **Heating configuration** | Frost-protection temperature, heating-curve slope, and summer/winter limit. | Heating and cooling flow temperatures and offsets, plus automatic thermoregulation. |
| **Quiet mode and hot-water boost** | — | Dedicated on/off switches. |
| **Live generator readings** | Heat output, evaporator heat absorption and electrical input (kW), instantaneous COP, and water flow (L/min) when supplied. | See EM20 status and energy history below. |
| **Generator counters** | Optional compressor and backup-heater runtime in hours and start counts, cumulative heat and input energy, and accumulated performance factor when the gateway supplies them. | See EM20 status and energy history below. |
| **Heat-pump operating status** | [Controller status (8006) and domestic hot-water output Q3 (8820)](docs/entities.md#bsb-operating-status), when supplied. Both follow the normal polling interval and manual Refresh. Home Assistant Recorder provides entity history when enabled. | With an EM20 energy manager, shows heat-pump mode (including sampled defrost), [estimated hot-water charging](docs/entities.md#default-flow-estimate), electric backup heater status, heat-pump flow and outside air temperatures, and a fallback for heating-circuit flow temperature. |
| **Energy history** | Optional annual history for energy used and delivered, cooling, and performance factor. | Heating, hot-water, and cooling consumption for four periods, plus an estimated seasonal performance factor (SPF) for the previous calendar year when Remocon provides complete metering data. |
| **Weekly programs** | Check schedule responses on diagnostic download. | The hot-water program drives the active target. Diagnostics can check heating and cooling schedules. |
| **Controller diagnostics** | Controller faults, maintenance, appliance health, and supported BSB datapoints. | Controller faults, bus device inventory, gateway signal level, and supported Remocon data items. |

Both families provide current readings such as temperatures, pressure, flow, heat demand, and
operating state, plus a manual refresh button. The gateway and installed probes determine which
rows and readings apply. A dash means the feature is unavailable on that controller
family. See the [complete entity guide](docs/entities.md) and the
[changelog](CHANGELOG.md).

Before making a change, the integration checks the current settings, permissions and allowed
values. It preserves related settings and reads back the result. [How changes are verified](docs/protocol.md#how-changes-are-verified)

## Entities

Each gateway appears as a separate device in Home Assistant. The integration discovers
available readings and controls from your controller, connected equipment and permissions.
Optional readings appear as the gateway supplies them.

Open the device’s **Entities** list to enable optional diagnostics. If you see a reading
without a control, the gateway may allow monitoring only. Check the [entity reference](docs/entities.md)
for supported controls, default settings and [availability](docs/entities.md#why-an-expected-entity-may-be-absent-or-unavailable).

## Other dashboard layouts

The integration's entities also work with standard Home Assistant cards. Two optional YAML examples provide a starting point for your own dashboard.

- **Native Home Assistant layout** uses built-in thermostat, hot-water, history and status cards for BSB or Galevo.
- **BSB Heating layout** adds a hot-water graph, heating activity timelines and maintenance tiles using additional community cards.

[Dashboard examples, YAML and setup instructions](docs/dashboard.md)

## Annual performance

Galevo's **Estimated SPF – previous calendar year** uses Remocon's estimated heat production
and electricity consumption for space heating and hot water. It appears after Remocon provides
matching monthly data for a complete January–December period. BSB's **Yearly performance factor**
comes from the controller and can be enabled under Diagnostics. The
[energy-history reference](docs/entities.md#energy-history-entities) explains the calculation,
supported periods, and availability. See [BSB generator counters and metering](docs/entities.md#bsb-generator-counters-and-metering)
for the optional cumulative readings.

## Holidays

Holiday controls follow the controller family.

- **BSB** shows each zone’s holiday periods in a read-only calendar. Use **Holiday until**
  to set the final day and **Cancel holiday** to end the holiday early. Zone 1 lets you
  choose Reduced or Frost protection.
- **Galevo** uses **Pending holiday start**, **Pending holiday end**, and a **Holiday** switch.
  Set both dates, then turn on the switch to send the draft. The controller's reported flag
  drives the switch state. Turning it off requests cancellation.

On BSB, setting a final day starts a new holiday now or changes the current holiday's inclusive final day,
and changes the zone to Automatic mode just like Remocon. Cancelling the holiday does not restore
the mode that was active beforehand. Reduced and Frost protection use different controller
setpoints and do not mean that heating is completely off.

For both workflows, including the BSB calendar and its dashboard example, see
[Holiday periods in Home Assistant](docs/holidays.md).

## Troubleshooting

### The integration does not appear in Home Assistant

- Confirm the directory is exactly `config/custom_components/elco_aerotop`.
- Confirm `manifest.json` is inside that directory.
- For a manual installation, restart Home Assistant after copying the files.
- Refresh the browser and search for **ELCO Heat Pumps** again.

### Authentication fails

- Sign in to the Remocon.net website with the same email and password.
- Check that the configured base URL is correct for the account.
- Re-enter credentials from **Settings → Devices & services** if Home Assistant reports that the
  integration needs attention.

### A setting won’t change

- Check the comfort and reduced targets. Heating comfort must be at or above reduced, while
  cooling comfort must be at or below reduced.
- On Galevo, check the current plant mode. Use the thermostat or the matching season's reduced
  temperature control for a zone setpoint.
- Test a small change and verify it in the official Remocon application or on the controller.
- Allow a few moments for the gateway and cloud to synchronize.
- Restore the original value if the system behaves unexpectedly.
- Include the Home Assistant error and a redacted diagnostic file when opening an issue.

### Enable debug logging

Add the following to `configuration.yaml`, restart Home Assistant, reproduce the problem, and then
download the logs:

```yaml
logger:
  default: warning
  logs:
    custom_components.elco_aerotop: debug
```

Remove the override after troubleshooting. Debug logs help trace failed requests,
retries and uncertain command outcomes. Review logs before sharing them.

## Diagnostics and privacy

Normal logs flag problems such as a zone losing contact. For missing readings or
controls, start with **Download diagnostics**. Use [debug logging](#enable-debug-logging)
only when you need to trace a request.

The device’s [diagnostic entities](docs/entities.md#diagnostics-enabled-by-default) show
gateway connectivity, firmware, plant status and equipment details when available.
**Last successful update** records the last complete refresh of the plant and its zones,
even if the values stayed the same.

Choose **Download diagnostics** on the integration entry to review readings, supported
features, read-only flags, endpoint status and the [entity review](docs/entities.md#review-unconfirmed-entities).
The export omits raw responses, account details, zone labels, holiday dates and weekly
time windows.

Downloading diagnostics can check whether the gateway responds to weekly program requests.
The checks share a four-second budget and skip busy or rate-limited gateways. The separate
[RVS61 pressure check](docs/protocol.md#rvs61-pressure-diagnostics) still runs only on eligible
installations. See [gateway discovery](docs/discovery.md) for what each check returns.

Remocon credentials are stored in the Home Assistant config entry and are only sent to the
configured Remocon service. Each entry uses its own cookie session, preventing authentication
cookies from being shared between configured accounts.

The export includes system characteristics and temperatures. Review it and remove any
personal information before sharing. Only reviewed, anonymized exports can become test fixtures.

## Documentation

| Guide | What you’ll find |
|---|---|
| [Flow card](docs/flow-card.md) | Set up the diagram and interpret colors, symbols and charging estimates. |
| [Dashboard examples](docs/dashboard.md) | Build a dashboard with native cards or the BSB Heating layout. |
| [Entities and controls](docs/entities.md) | Look up readings, permissions, default settings and availability. |
| [Holidays](docs/holidays.md) | Set dates, cancel a holiday and display the BSB calendar. |
| [Gateway discovery](docs/discovery.md) | Check when readings update and how the integration handles missing data. |
| [Remocon protocol](docs/protocol.md) | Review API requests, command verification and retry rules. |

## Development

The project is managed with [uv](https://docs.astral.sh/uv/) (requires Python 3.12 or newer):

```bash
uv sync --group dev
```

Run all local checks:

```bash
uv run --locked pytest tests
uv run --locked ruff check .
uv run --locked ruff format --check .
# Run the following with Python 3.14.2+ and the locked Home Assistant dependencies
uv run --locked pytest integration_tests
uv run --locked ty check
```

Enable the pre-push check once per clone:

```bash
git config --local core.hooksPath .githooks
```

If you already use custom Git hooks, have your existing pre-push hook delegate to
`.githooks/pre-push` with Git's ref updates on standard input. The hook runs the locked
Home Assistant integration tests with Python 3.14.2+ (3.14 series) on each distinct commit
being pushed. It tests a temporary copy of the committed files, so your working changes
stay separate. A test failure or missing dependency stops the push.

GitHub Actions validates pull requests, pushes to `main`, and `v*` tags. It also runs
Home Assistant hassfest and Marketplace repository validation. GitHub web and API updates
bypass local Git hooks.

## Support and contributions

- Use [GitHub Issues](https://github.com/thomasgregg/elco-aerotop/issues) for reproducible defects
  and compatibility reports.
- Testing reports for write controls, holiday calendars, and schedule discovery are especially
  welcome. Please say exactly what was tested, what the ELCO controller or official application
  showed before and after, and whether Home Assistant matched it.
- Pull requests should include tests for parser changes and every new write payload.

## Disclaimer

This is an unofficial community project and is not affiliated with or endorsed by ELCO, Ariston
Group, or the Remocon.net service. Remocon.net is a cloud service with an undocumented internal API;
upstream changes can break the integration without notice. Use write controls at your own risk.

Licensed under the [MIT License](LICENSE).
