# Gateway discovery and anonymized fixtures

The integration discovers BSB and Galevo gateways through Remocon's JSON API. It combines each
gateway's feature flags with the values it returns. Each gateway has its own Home Assistant
entry, session, and coordinator, including when two gateways share a Remocon account.
Available entities can vary by controller, firmware, and installed options. Registered
entities can recover after a missing reading.

## Captured data

Diagnostics contain selected feature flags, normalized readings, permission flags, controller
error codes and probe results. Unknown vendor fields, owner details, device and zone names,
raw snapshots, program times and the former `response_schema` inventory are omitted.

| Source | BSB | Galevo |
|---|---|---|
| Plant and zones | Core plant and zone data, optional system items | Mobile data items and zone readings |
| Weekly programs | On-demand checks only | Hot-water program in normal operation, other checks on demand |
| Controller health | Line 7000 maintenance, automated monitoring and boiler details | Menu readings and bus inventory |
| Energy | Controller totals, counters and annual records where supported | Consumption series and previous-year web metering where supported |

## Refresh timing

Each gateway has a single Home Assistant polling coordinator. The first successful poll
starts all supported groups. After setup the coordinator checks elapsed time on each poll.
A missed deadline runs once at the next opportunity. Shorter recovery intervals, a write
readback and the **Refresh** button do not count as extra hours. The default polling
interval is one hour. Reloading an entry restarts its schedule.

| Frequency | BSB | Galevo |
|---|---|---|
| Recovery after a rejected core read | Retry the complete plant and zone snapshot after 1, 5 and 15 minutes | Use the same delays for plant reads. Keep healthy zones available if only one zone fails. |
| Configured polling interval | Plant, zones, system items, plant health, live generator values, operating status and Q3, confirmed flow and return temperatures, cooling circuit 2 and fallback pressure when needed | Plant, zones, system items, plant health and EM20 status |
| Hourly | Maintenance message, automated monitoring, controller clock, stored source outlet minimum, compressor and heater counters, cumulative energy, and discovery of unsupported live batches | DHW weekly program, gateway signal, online outdoor temperature and rolling consumption reports |
| Every 24 hours | Plant, account and boiler details, raw circuit settings (700, 710, 712, 714, 720, 730), holiday level and the ten annual record groups | Plant metadata, bus inventory, hybrid tank charge mode and previous-year web metering |

Feature inventory is checked at most once per day per loaded gateway. Its first read supplies
the initial feature flags. If a batch already carries a setting alongside live values, the
integration uses that response. For example, the Galevo mobile request includes `HybridMode`
and `SavingEcologyLogic`. BSB thermostat values update with the normal poll even though their
separate raw diagnostic lines follow the settings schedule.

- **Refresh** on the device also requests the BSB circuit and holiday settings or the Galevo
  tank charge mode and DHW program. It does not force the annual reports or feature inventory.
- A command requests a [readback of the affected setting](protocol.md#how-changes-are-verified).
  The scope depends on the control. A tank charge mode change reads just that menu parameter.
  Remocon can delay further requests. An interrupted daily pass can retry on the next hourly cycle.
- The weekly program changes the active period locally at each boundary. No cloud call is
  needed for that transition. Schedule-aware edits still verify the program before writing.
- A batch keeps its last result between scheduled reads. A new response replaces the requested
  group, so omitted readings cannot be mistaken for fresh data. Other groups keep their values.

### Availability and recovery

Home Assistant publishes plant and zone readings together. Optional groups can finish later.
An unsupported reading stays absent. A supported reading can become unavailable and recover
under the same entity ID. See [entity availability](entities.md#why-an-expected-entity-may-be-absent-or-unavailable)
for permissions, disabled entities and seasonal controls.

| What happened | What to expect |
|---|---|
| One Galevo zone fails during a regular poll | That zone becomes unavailable. Fresh plant data and healthy zones remain available. |
| A BSB zone fails | The whole requested snapshot fails. Commands on either family also require every requested zone to respond. |
| The plant header is missing | Plant status and gateway connectivity are unknown. The controller error list is checked independently. |
| The error list is missing | The error count and problem sensor are unavailable. An empty list means zero errors and turns the problem sensor off. |
| A live measurement is missing | Only affected readings lose their value. A valid primary circuit flow temperature can still supply the reading if the EM20 fallback is missing. |

**Last successful update** records the last complete plant and zone refresh, even if the
values stayed the same or an optional health check failed. A partial Galevo poll, a
hot-water-only read or a tank charge mode check leaves that timestamp unchanged.
The `poll_interval_seconds` attribute reports the configured interval even during a recovery retry.

A full command readback can change the EM20 operating context before new flow measurements
arrive. The integration clears the previous EM20 menu readings and flow-based charging estimate
until the next regular poll. A tank charge mode readback only updates the menu setting.
If you press **Refresh** while daily reports are loading, a follow-up checks the settings
without downloading the annual reports again.

After a temporary core failure or partial Galevo poll, the next attempts are scheduled
after 60 seconds, 5 minutes and 15 minutes, then at the normal interval. Each wait is capped
at the configured interval. A complete refresh resets the sequence. A server-requested
pause takes precedence, including for manual refreshes. If Remocon rejects renewed
credentials, Home Assistant asks you to sign in again. See [request and retry limits](protocol.md#request-and-retry-limits).

Diagnostics include `poll_recovery` for the current gateway. `retry_count` counts the
shorter waits requested during the current recovery sequence. It returns to zero after
a complete refresh. `last_error` retains the last failure category until another error
or a reload. These fields use local state and contain no response text.

### Hybrid tank charge mode

On a Galevo hybrid with visible domestic hot water, **Tank charge mode** shows
the selection under **Plant menu → Other settings → Tank charge mode** (6.9.3).
The sensor stays available to existing dashboards and automations. If the gateway
explicitly permits changes, a dropdown under **Configuration** offers the supported
modes. Use `select.select_option` with `standard`, `heat_pump_only` or `fast` as offered.

Changing the mode sets how the system meets hot-water demand. On the reported
installation, **Fast** can use the boiler for subsequent charges and stays selected
until changed. Selecting it alone does not start a charge. An automation using Fast
temporarily should save the previous mode and restore it even if heating times out.

Both entities use the same menu request at startup, every 24 hours and on **Refresh**.
A command checks permissions and options again, submits only a changed setting and
rereads it. If confirmation fails, check the portal before trying again. A missing
or unrecognized reading makes both entities unavailable until recovery. If write
permission is withdrawn, the sensor continues reporting valid readings.

If the sensor appears without the dropdown, press **Refresh** and wait for it to
finish. Download diagnostics and look under `data.discovery.plant_menu.tank_charge_mode`.
The integration reuses the cached menu reading. Share only this section when reporting
a problem.

The report includes the current `value`, allowed `options` and `read_only` status.
If the dropdown is blocked, `write_blockers` lists the failed checks. For example,
`readOnly_missing` means the gateway did not explicitly report permission, and
`noncanonical_value` means the code is readable but cannot be sent safely.
The report omits raw menu fields, permission flags and value types.

### Schedule checks

Only Galevo needs the hot-water program during regular discovery. It also checks the program
before a schedule-aware edit. Other weekly programs are requested only when you download
diagnostics. `schedule_checks` reports whether a heating, cooling or BSB hot-water request
returned a structured response. A `received` response can be empty. It does not establish
that a particular period is active. The checks never set temperatures or replace the live program.

All checks share four seconds. A busy gateway, failed refresh, unknown controller or rate
limit can leave some or all checks out of the report. An error stops further requests.
The optional RVS61 pressure check has its own limits.

### Background readings

BSB heat pumps (`systemType: 5`, `hpSys: true`) probe the five generator measurements
as one read-only batch after the core snapshot. Until one reading is usable, the
integration retries on the slow discovery cycle (about hourly). After the first usable
sample it checks the batch after each regular poll. It skips command refreshes and
honors gateway backoff. Inspect `data.discovery.bsb_live_points` in diagnostics for the
most recent batch. A partial response replaces the previous batch, so omitted readings
cannot keep stale values alive.

Galevo plants with `data.discovery.features.hasEm20: true` also read a five-item status
batch after regular core polling. Returned items appear in `data.discovery.menu_items`
alongside gateway signal (119) and online outdoor temperature (130). Check keys `337`, `340`, `341`, `348`, and `349`.
A missing key means the item was omitted or the status read did not complete. A returned
item can still be marked unavailable or hold a value the integration cannot use.
See the [EM20 protocol notes](protocol.md#optional-read-only-discovery).

Slow controller-backed families run after the first valid core snapshot, including after
recovery from a failed first poll. A pending entry can export redacted diagnostics.
Optional reads use `deferred:background` until a result is available.

Deferred requests are serialized with core polling but release the gateway lock between probes.
The pass stops early on a connection failure, on an HTTP rate limit, or after two consecutive
gateway-level `502`–`504` responses. Isolated timeouts for the card's early BSB readings,
source outlet minimum (8430), and generator counter groups can recover independently.
A `500` from one optional endpoint is treated as
endpoint-specific and does not open the circuit. `Retry-After` postpones the next optional pass;
otherwise later discovery can recover without affecting core entity availability.

BSB annual history is queried independently of cloud metering. Gateways can expose the fixed
records while reporting `hasMetering: false`. Cumulative metering and runtime counters are
queried on BSB heat pumps independently of that flag too. Look for the returned addresses under
`data.discovery.bsb_points` and the four group outcomes under
`data.discovery.probe_status`. [Counter addresses and validation](protocol.md#bsb-generator-counters-and-metering)

The export includes only the bus-device count. The local bus inventory sensor is unchanged.

Galevo publishes its other optional data before attempting web metering. This daily read contributes only the estimated factor and year. The
`metering` probe status records failures or missing full-year coverage independently of
the gateway's current heating and hot-water readings.

The export includes only selected technical fields. It masks configured credentials and
identifiers in strings and limits long arrays to 100 items. Review diagnostic files and
logs separately before sharing.

## Adding a reading

1. Check the coordinator snapshot for the value, including fields already carried by a
   faster batch. Multiple entities can use the same field. Keep one source per gateway
   and zone, and derive local values from the cache.
2. If a read is needed, extend a compatible batch at the [documented frequency](#refresh-timing).
   For a separate request, explain the gateway constraint and schedule it in the shared
   coordinator. Keep unsupported groups out of the live cycle until confirmed. A local
   time boundary can update cached state without contacting the gateway.
3. Derive entities from `ElcoAerotopEntity`. Route explicit refreshes and commands through
   the same entry coordinator. Follow the [write policy](#entity-and-write-policy) for controls.
4. Test with synthetic responses. Check discovery, absent or invalid data, recovery and
   isolation between gateways. For new requests, update the timing table and
   [polling tests](../integration_tests/test_polling_contract.py). The tests count calls
   at startup, on normal and manual refresh, and when deadlines coincide. An entity that
   uses an existing field should leave those counts unchanged.

## Contributing a gateway fixture

1. Install a version that supports your controller family and restart Home Assistant.
2. Open **Settings → Devices & services → ELCO Heat Pumps → device**.
3. Select **Download diagnostics**.
4. Open the JSON file locally and inspect it for anything you do not want to share.
5. Attach the inspected file to a private development conversation or a GitHub issue.

Do not attach logs containing login requests, cookies, credentials, or an unredacted gateway ID.
A contributed diagnostic should be reduced to stable API examples and saved under
`tests/fixtures/` with synthetic identifiers before it is committed.

## Entity and write policy

Entities backed by an explicit feature flag are added when that capability is advertised. Other
optional entities require their source field or datapoint to be observed. An explicit BSB
out-of-service/error flag marks an existing entity unavailable; a successfully returned datapoint
without a value is represented as unknown. The integration does not invent state values or expose
whole payloads as state attributes.

BSB holiday periods come from each zone's `holidays` array. The read-only calendar accepts
`fromAsIso`/`toAsIso` and older `from`/`to` fields. The date entity and cancel button manage the
current zone holiday. Galevo uses a plant-wide `Holiday` flag and two local date drafts. The
switch submits or cancels the draft using the plant holiday endpoint. [Holiday guide](holidays.md)

Discovery does not authorize writes. A new writable field requires a separately reviewed endpoint
contract, an anonymized read/write fixture, validation against gateway-provided limits/options,
and a real-controller test proving that a fresh read retains the command. Arbitrary BSB writes are
out of scope.

Plant discovery, state polling, and commands use JSON endpoints. The browser login handshake
obtains the anti-forgery token. Mobile endpoints use a separate login token when required.
