# ELCO Heat Pump flow card

## Add the Flow card

After [installing ELCO Heat Pumps](../README.md#installation), choose
**Edit dashboard → Add card → ELCO Heat Pump**. Select the ELCO device if
you have multiple gateways and choose the heating circuit if more than one is available.
The editor matches entities for that device and circuit automatically. Under **Equipment to show**,
choose the full diagram, heating only or hot water only. **Automatic** follows the Home
Assistant light or dark theme. The card works without a separate dashboard resource or YAML.

The card, editor and dialogs follow each viewer’s Home Assistant profile language. French regional profiles such as `fr-FR` and `fr-CH` use the French labels. Unsupported languages fall back to English. The temperature unit and number format follow your Home Assistant settings.

On BSB gateways the card uses the numeric controller status (line 8006) to recognize operating states across languages. The sensor retains the gateway’s original text and exposes the number as `status_code`. An unrecognized code leaves the expected water route hidden.

To contribute a language, add a file beside `translations/en.json` in the integration and a matching entry in `CARD_MESSAGES` in the bundled card. Use the English keys and preserve placeholders such as `{zone}`. The catalog tests check new languages automatically.

## Read the Flow card

![Compressor on, colored supply and return pipes to the house, and a gray hot-water coil with Q3 off](images/elco-flow-card.png)

In the screenshot, the compressor is on and the heating circuit is active. The orange supply and turquoise return trace the expected route through the house. The heat pump reports 43.4 °C supply and 35.3 °C return, a difference of 8.1 K. The circuit supply is 43.3 °C. Its room target is 23.0 °C in Automatic mode. The hot-water output (Q3) is off, so the tank coil is gray. The tank is at 47.8 °C with a comfort target of 48.0 °C.

The room target belongs to the selected heating zone. When its thermostat reports a mode, the card shows it beside the temperature, for example **Room target 20.0 °C · Comfort**. The other supported modes are Reduced, Automatic and Protection. If the Galevo desired-temperature sensor is missing, the thermostat provides its stored comfort setpoint. The card labels that value **Comfort** even during a reduced period.

The card automatically shows measured circuit supply for the primary circuit. For another zone, you can assign a measured supply sensor in the card editor.

On Galevo, **Eco**, **HC/HP** or **HC/HP 40 °C** replaces the automatic tank target while that mode is active. The 40 °C is part of the mode name. The measured tank temperature and charging status stay in place. Tap the mode for its Home Assistant details. Tap **Hot water** to open the water heater.

In other Galevo modes the card prefers the read-only **Domestic hot water effective target temperature**. For example, the tank target may show 40 °C at night while opening the water heater still shows the editable comfort setting of 53 °C. Use the economy control to change the night setting. When the effective sensor is present but unavailable, the card shows **N/A**. Without that sensor the card uses the stored target, comfort number or water-heater target in that order. Explicit selections always take priority.

To edit the same target from the native Galevo water heater, enable
[schedule-aware editing](entities.md#schedule-aware-hot-water-target-opt-in).
This setting works independently of the tank priority and charging options.

### When a reading appears

A reading with no source leaves a blank space so the other values stay in place. For example, a gateway without a return sensor cannot show Return or calculate ΔT. **Heating circuit → Supply** is the measured water temperature. **Supply target** is the water temperature requested for that circuit.

**Why is Supply target blank?** Some gateways keep reporting a target long after the circuit stops requesting heat. On Galevo and BSB, the card leaves that line blank when heating activity and demand are both explicitly off. The space stays reserved. The measured supply and room target stay in place, and the sensor keeps its reported value for history and automations.

The target returns when either signal turns on. If heating activity or demand is missing or invalid, the card keeps its usual display. Cooling being off alone cannot confirm standby. The card also keeps its usual display during cooling, defrost, faults and stale or offline periods.

| Heating circuit reading | What the card shows |
|---|---|
| Supply target in confirmed standby | A blank line, even if the gateway still sends a value. |
| A source is missing or has never been confirmed on BSB | A blank space for that reading. Supply and target are matched independently. |
| A confirmed or manually selected source temporarily has no usable value | **N/A** until a value returns, except for the target hidden in standby. |
| The circuit requests heat or is heating | Available readings, including the target when **Show target temperatures** is on. |

The editor’s **Show target temperatures** switch controls all target rows. Under **Temperature sources**, selecting a sensor assigns it explicitly. Clearing the selection restores automatic matching.

On the **Heat pump** panel, Supply and Return are generator measurements. ΔT is their difference and needs both readings. After startup, the **Updated** time can appear before these measurements arrive. BSB gateways publish the heat-pump and maintenance readings as each request finishes. A controller can mark its heat-pump target out of service while idle. In that case the target shows **N/A** even when Supply and Return have temperatures.

On BSB gateways, automatic matching leaves a reading blank until the gateway confirms support. The integration checks on each regular poll, even if the gateway keeps returning **N/A**.

### Colors and operating states

Read the coil inside each symbol first. It shows what that part of the system reports. Then look at the pipes **between** the symbols. They show an expected route only when the operating signals identify one destination.

| What you see | What it means |
|---|---|
| Orange supply and turquoise return | Inside each highlighted coil, orange blends smoothly into turquoise from inlet to outlet. The gradient illustrates supply and return. It uses the same colors across themes, regardless of the measured temperature. On an identified route, the external supply and return pipes each take their respective color. The pump’s supply and return labels retain their color cues even when idle. |
| Colored coil inside the house | The selected heating circuit reports active. It can remain active while the heat pump is idle. |
| Colored coil inside the tank | The controller has switched on its hot-water output (Q3), or the selected charging estimate is on. The subtitle identifies the source. Neither signal confirms the physical valve position or water flow. |
| Gray connecting pipes | The card has no single expected route to draw, or route display is disabled. Gray alone does not establish that water has stopped moving. |
| Spinning fan or rising highlight | The controller reports compressor operation, or the heat-pump running signal is on. **Ground heat** shows a soft highlight rising along three fixed curves below a level ground line. Both symbols use the same operating signal. |

With current, consistent readings, normal heating operation and **Show expected water path** enabled, the full diagram behaves as follows.

| Heat pump | Heating circuit active | Hot-water signal | Colored coils | Connecting pipes and arrows |
|---|---|---|---|---|
| Running | Yes | Off | House | Supply to house and return to pump |
| Running | No | On | Tank | Supply to tank and return to pump |
| Running | Yes | On | House and tank | Gray by default. See [Hot-water priority](#hot-water-priority). |
| Running | No | Off | Neither | Gray. Neither destination is indicated. |
| Idle | Yes | Off | House | Gray. The circuit still reports active. |
| Idle | No | On | Tank | Gray. The tank signal alone does not establish pump operation. |

**Pump status.** **Compressor on** means the controller explicitly reports compressor operation. **Running** means the running signal is on. **Idle** can come from a controller reporting standby or no request, or from the running signal being off. When neither source establishes operation, the card displays the available controller text or **Unknown**.

**Circuit and tank status.** The circuit reads **Active** when its activity signal is on. **Demand** means there is a heat request without confirmed circuit activity. **Standby** requires both activity and demand to be off. Other unresolved combinations read **Unknown**. The tank shows **Output on (Q3)**, **Output off (Q3)** or **Output unknown (Q3)** according to the controller’s output command. An unavailable temperature reads **N/A**.

**Galevo EM20 charging estimate.** The integration enables [Estimated DHW charging](entities.md#default-flow-estimate) by default when the required readings are available. The card automatically selects it if the same device has no enabled Q3 entity. The tank reads **Charging (estimated)**, **Idle (estimated)** or **Unknown (estimated)**. The source also appears under **Operating status sources** in the editor. An explicit selection takes priority. Clearing it restores automatic matching. If the selected source temporarily goes unavailable, the card keeps that source, shows its unknown status and clears the connecting pipes. The weekly Comfort/Reduced period does not indicate charging.

When the card uses the charging estimate, all route arrows require a recognized heating mode. On an EM20, the pump may still run during `timeguard` or `standby`. The running signal alone cannot identify the destination. The card keeps the pump and coil indications visible and leaves the connecting pipes gray in these modes or when the operating mode is missing. A controller with a direct Q3 output can still show a route without a separate mode sensor.

When **Controller error** is on, the card hides inferred EM20 arrows. The running indicator and the tank estimate still reflect their own readings. Direct Q3 systems continue to use their controller signals.

When **Last successful update** is mapped, inferred arrows expire after 2.5 polling intervals, up to 150 minutes. For example, a five-minute interval gives a limit of 12 minutes and 30 seconds. A shorter **Maximum reading age** takes precedence. An unavailable or future update timestamp suppresses these arrows. This check also runs with the header hidden.

### Tank charge mode

On supported Galevo hybrids, **Hot water** shows **Standard**, **Heat pump only** or **Fast** when the card has neither a Q3 source nor a charging estimate. A manually selected status source also takes precedence. If a selected source becomes unavailable, the card keeps its unknown status.

The mode describes how the system will meet a hot-water demand. **Fast** stays selected until changed. It does not mean the tank is charging or the boiler is running. The mode never changes the flow arrows.

Tap the mode to open Home Assistant’s **Tank charge mode** selector. If the gateway only reports the setting or the selector is unavailable, the mode appears as plain text. Tap the **Hot water** heading to open the water heater. If the device has no tank status or mode source, the line stays blank.

**Checking boiler activity.** If the ELCO device exposes [Flame on](entities.md#operational-binary-sensors), compare it with the boiler or Remocon during normal operation. A short burner cycle can fall between hourly polls. Press **Refresh** and wait for the readings to update. The card does not infer a burner start from the selected mode.

### Hot-water priority

Leave **Prefer hot water during estimated charging** off unless your installer or hydraulic diagram confirms that the valve diverts heat to the tank during charging. With it on, the connecting arrows point to the tank when the pump is running, the circuit is active and the charging estimate is on. The circuit still reads **Active** and the tank still says **Charging (estimated)**. The setting affects only the diagram.

On Galevo EM20, the switch appears under **Diagram appearance** when the card can match the estimate, heat pump mode, running state, heating activity and update timestamp to the same device without an enabled Q3. The YAML option is `dhw_priority: true`. Selecting a different device in the editor clears it.

If the switch is missing, check **Operating status sources** for disabled sensors or overrides from another device. The card and editor share one Home Assistant lookup. If the registry returns an incomplete list, they retry after one second. If it stays incomplete, the card shows a mapping error and retries on a dashboard update after 30 seconds. This does not poll Remocon.

If all required sources are present, open the dashboard in a fresh tab. Check **Settings → Dashboards → Resources** for a duplicate copy of the card. The first copy loaded in a tab defines its editor.

The extra arrow requires a heating mode and a recent successful update within the limit described above. Missing or conflicting inputs, a reported fault, cooling or defrost prevent the extra arrow.

**Special or missing signals.** Cooling, defrost and fault suppress the expected heating route and the house-coil highlight. The hot-water signal can still highlight the tank coil. Either heat pump symbol can animate during cooling or defrost if operation is reported. The symbol is still when the pump is idle or reports a fault. Conflicting compressor and running signals produce **Unknown** in normal operation. An unrecognized controller state or operating mode, or an unknown destination signal, also suppresses the route.

**Offline or stale data.** A disconnected Home Assistant client or an explicitly offline gateway changes the status labels to **Offline**. If a freshness source is configured, an invalid timestamp, one more than a minute in the future or one older than the configured maximum (150 minutes by default) gives **Stale**. Both states clear the coils and routes and stop the symbol animation. Disabling animations or enabling reduced motion freezes movement while preserving the operating colors.

### Maintenance

On BSB gateways with maintenance sensors, the **Maintenance** row appears in the heat pump panel in all three layouts. The row always has a chevron. Active maintenance messages appear in bold amber. Tap the row to open the Home Assistant dialog with each controller code beside its reported priority. You can also open it in fullscreen and close it to return to the enlarged diagram. The card uses the integration’s existing BSB line 7000 readings without extra polling.

| What the row shows | What the controller reported |
|---|---|
| **None required** | Both maintenance codes are zero. |
| **1 message** or **2 messages** in amber | One or both codes are positive. Each confirmed message counts, even when the other code is unavailable. Tap the row for the full readings. |
| **Unknown** | At least one code is missing or unreadable, and neither code confirms a message. |
| **Offline** or **Stale** | The card’s connection or freshness check applies. The dialog shows **N/A** for the readings until current data is available. |

Under **Edit card → Readings and maintenance**, **Show maintenance status** and **Show temperature difference (ΔT)** are independent. If the selected gateway has no matching maintenance entities, the card omits the row.

## Adjust heating and hot water

Tap **Heating circuit ›** to open the selected zone’s thermostat, or **Hot water ›** to open the water-heater controls. A chevron appears when the corresponding control is available. Tap a temperature reading to inspect its source entity. **Difference ΔT** is calculated on the card. Tap **Supply** or **Return** to inspect either measurement.

Use the four-corner **Enlarge** button to open the live diagram in a larger dialog. Select **×** to return to the dashboard. Under **Header and controls**, you can hide the enlarge button or choose whether to show the outdoor temperature, last update and refresh button. Enlarge is on by default.

## Configure the card

Choose the device, heating circuit (when available), and equipment at the top. Expand **Diagram appearance** for colors, text size, the pump symbol, the water path, and animations. **Header and controls** contains the top-bar settings. **Readings and maintenance** controls the target temperatures, ΔT, and maintenance row.

| Editor setting | Choices and defaults |
|---|---|
| Equipment to show | **Heating circuit and hot water** is the default. Choose **Heating circuit only** or **Hot water only** for a single branch. Each card follows one selected heating circuit. |
| Color scheme | **Original** (default) uses a light background with dark blue-gray equipment panels, as pictured above. **Automatic** follows the current Home Assistant light or dark setting. **Light** and **Dark** keep the chosen appearance when Home Assistant switches modes. |
| Text size | **Standard** is the default. **Compact** reduces the text size within the same diagram. |
| Heat pump symbol | Under **Diagram appearance**, choose **Fan** (default) or **Ground heat** (**Erdwärme** in German). Choose Ground heat for a borehole, horizontal collector or groundwater system. Both symbols use the same ring size, line width and theme color in every layout. |
| Header and controls | **Show outdoor temperature** and **Show enlarge button** are on by default. **Show last updated** and **Show refresh button** are off by default. Refresh requests new readings through the selected gateway’s refresh button. |
| Temperatures | Target temperatures and **Difference ΔT** are visible by default. Each can be hidden independently. ΔT is heat-pump supply minus return. |
| Maintenance | **Show maintenance status** is on by default for gateways with matching entities. Toggle it independently of **Show temperature difference (ΔT)**. |
| Water path and motion | **Show expected water path** and **Enable animations** are on by default. Turn off the path to leave the external pipes gray while retaining coil status. Turn off animations for a stationary diagram. |

On a **Sections** dashboard, the recommended size is **Full width × Fit to content**. This lets the diagram scale with the available width. For a fixed allocation, the card offers 12 columns × 5 rows, or 8 rows at full width.

Under **Temperature sources** or **Operating status sources**, select an entity to override an automatic match. Clear that field to restore automatic matching. **Show last updated** displays the integration’s last successful update. To enable **Stale** detection, separately select **Last successful sample timestamp** under **Operating status sources**, then set **Maximum reading age** to allow for your polling interval. The default is 150 minutes.

For a missing or unexpected reading, expand its source section to inspect the matched entity and its value. When using estimated charging, check **Heat pump operating mode** if the pump runs but no arrows appear.
