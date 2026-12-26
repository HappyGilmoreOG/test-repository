# PLC setup for Plant Monitor (Allen-Bradley)

Plant Monitor reads tags over EtherNet/IP. It never writes. Most machines already have what it needs.
Where they don't, a few rungs in the PLC add it. This page lists what to expose for each machine.

## Signals per machine

| Signal | Type | Required | Meaning |
|---|---|---|---|
| `running` | BOOL | **yes** | True while the machine is actually producing: motor running *and* in auto, not just powered. This one bit drives Availability. |
| `good_count` | DINT | yes, or `total_count` | Cumulative count of good parts. It only counts up; resets and rollovers are handled. |
| `reject_count` | DINT | optional | Cumulative count of rejected parts. |
| `total_count` | DINT | instead of `good_count` | Use this if the PLC counts every part. Good = total − rejects. |
| `fault_code` | INT/DINT | recommended | Non-zero while the machine is stopped by a fault. The number maps to a reason in `fault_codes:` in the configuration. |
| `planned_stop` | BOOL | optional | True during CIP, sanitation, changeover or scheduled breaks, so that time doesn't count as downtime. |

Any other tag (temperatures, pressures, levels, speeds, flows) can be listed under `tags:` to show it
live, raise alarms against `low`/`high` limits and keep its history.

### Tag names

- **ControlLogix / CompactLogix / Micro800** (`type: ab_logix`): use the tag name as it appears in
  Studio 5000 or CCW.
  - Controller tags: `Filler1_Running`
  - Program tags: `Program:Filler.Running`
  - UDT members: `Filler1.Status.Running`
  - Array elements: `LineCounts[3]`
  - BOOL bits of a DINT: `StatusWord.5`
- **SLC 500 / MicroLogix / PLC-5** (`type: ab_slc`): use data-table addresses.
  - Bits: `B3:0/1`
  - Integers: `N7:10`
  - Long counters: `L9:0` (MicroLogix 1100/1400)

### Connection path

- **ControlLogix**: `host` is the IP of the EN2T/ENBT module, and `slot` is the slot of the processor.
- **CompactLogix**: `host` is the controller's IP, with `slot: 0`.
- **Behind a bridge or a second chassis**: give the full `route`, e.g. `route: "bp/0/enet/192.168.1.10/bp/0"`.

## If the PLC doesn't have the signals yet

A typical, minimal addition for a machine (structured text shown; the same works in ladder):

```
// Running: producing in auto, not just powered
Filler1_Running := Filler1_MotorRunning AND Filler1_AutoMode AND NOT Filler1_Faulted;

// Good count: one-shot on the good-part sensor
IF GoodPartPE AND NOT GoodPartPE_Last THEN
    Filler1_GoodCount := Filler1_GoodCount + 1;     // DINT; rolls over after 2.1 billion
END_IF;
GoodPartPE_Last := GoodPartPE;

// Fault code: the first active fault wins; 0 when no fault
IF NOT Filler1_Faulted THEN
    Filler1_FaultCode := 0;
ELSIF Filler1_FaultCode = 0 THEN
    IF InfeedJam THEN Filler1_FaultCode := 1;
    ELSIF CapperFault THEN Filler1_FaultCode := 2;
    ELSIF LowBottleSupply THEN Filler1_FaultCode := 3;
    ELSE Filler1_FaultCode := 99;
    END_IF;
END_IF;
```

Then in the plant configuration:

```yaml
signals:
  running: Filler1_Running
  good_count: Filler1_GoodCount
  fault_code: Filler1_FaultCode
fault_codes: { 1: Infeed jam, 2: Capper fault, 3: Low bottle supply, 99: Other fault }
```

**Tips**

- Count where parts leave the machine. On a filler that is usually the discharge, not the infeed.
- Use **starved / blocked** fault codes (e.g. "Upstream starved", "Downstream blocked") so a machine
  waiting on its neighbours isn't blamed for the line's downtime.
- If an operator HMI already picks a downtime reason, expose that selection as `fault_code`.
- `ideal_rate` is the machine's rated (nameplate or validated) speed in units per minute. If
  Performance regularly shows 100%, the rate is set too low.

## Network and load

- **Port:** TCP 44818 from the monitoring server to each PLC (or its Ethernet module).
- **Load:** all tags on a connection are read in one multi-tag request per poll (default every 1 s),
  well within what a Logix controller handles. Raise `poll_ms` for older SLC/MicroLogix processors or
  busy networks.
- **Test first:** before saving a configuration, use **Admin › Configuration › Read tags now**. It
  reads every configured tag once and shows the value or "Not found" for each.
