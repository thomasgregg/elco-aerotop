# Gateway discovery and anonymized fixtures

ELCO Aerotop discovers BSB and Galevo gateways through Remocon's JSON API. It combines each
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

### Hybrid tank charge mode trial

On a Galevo hybrid with visible hot water, downloading diagnostics requests only
Plant Menu **6.9.3** for this check. It replaces the earlier home-screen search.
There is no extra polling. The check yields to busy gateways and respects rate limits.
It cannot change the charge mode or trigger a charge.

For [#52](https://github.com/thomasgregg/elco-aerotop/issues/52), compare
`hybrid_tank_check` with the mode shown in the ELCO app or the web portal under
**Plant menu → Other settings → Tank charge mode**. Share only this section and the
corresponding mode as you use Standard, Heat pump only or Fast. A repeat reading
when returning to Standard helps check that the value follows the selection.
Leave writes disabled if they are already disabled. No need to force a charge.

- `received` indicates a numeric value. Compare the number to the app even if options
  are missing. The report shows only recognized option labels as fixed mode names,
  never the original text. A missing permission flag leaves write access unknown.
- `missing` means the response did not contain the exact field. Other errors or
  inconsistent values are also useful to report. Keep full downloads private.
- If the check was skipped or timed out, try later when the gateway is idle.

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

Galevo publishes its other optional data before attempting web metering. This read follows
the deferred discovery schedule and contributes only the estimated factor and year. The
`metering` probe status records failures or missing full-year coverage independently of
the gateway's current heating and hot-water readings.

The export includes only selected technical fields. It masks configured credentials and
identifiers in strings and limits long arrays to 100 items. Earlier downloads and logs are
unaffected. Review them separately before sharing.

## Contributing a gateway fixture

1. Install a version that supports your controller family and restart Home Assistant.
2. Open **Settings → Devices & services → ELCO Aerotop → device**.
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
