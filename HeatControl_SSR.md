# HeatControl_SSR

Studio 5000 Add-On Instruction for a heater switched by a solid state contactor.
It is a PID loop with a time-proportioned on/off output, an optional cooling relay and a
built-in autotune.

> **Hard-wire an independent over-temperature limit.** Solid state contactors usually
> fail shorted (stuck on), and no PLC logic can turn off a shorted one. Use a separate
> high-limit controller that drops an upstream mechanical contactor. This AOI is not a
> safety function.

## Install

1. In Studio 5000, right-click **Add-On Instructions > Import Add-On Instruction** and
   choose `HeatControl_SSR.L5X`. It is written for v20 or later.
2. Create a **periodic task**, 10 to 20 ms, and call the AOI from a routine in it.
   Call it every scan on an unconditional rung, once per heater, each with its own tag:

   ```
   HeatControl_SSR(Zone1, Zone1_Temp, Zone1_SP, Zone1_Enable, Zone1_SSR_Output)
   ```

3. Set the discrete output channel to turn **Off** in both Program mode and Fault mode.
4. Set the analog input module update rate (RPI) to 100 ms or faster if the module allows.

## Set before heating

| Tag | Default | Set it to |
|---|---|---|
| `Cfg_HiHiLimit` | 0 | **Required.** Over-temperature trip. Heat stays off until this is above the setpoint |
| `Cfg_PVMin` / `Cfg_PVMax` | 0 / 1000 | Just outside the real temperature range, so a broken sensor is caught |
| `Inp_PVFault` | 0 | Map the analog channel's fault bit here if it has one |
| `Cfg_CycleTime` | 2.0 s | 1 to 2 s suits a solid state contactor. Use 15 s or more for a mechanical one |
| `Cfg_LBTime` / `Cfg_LBRise` | 600 s / 3 deg | Trips if full heat gives less than this rise in this time. Lengthen for very slow loads |

Default gains are only placeholders. Run autotune.

## Autotune

Autotune turns the heater on and off around the setpoint, measures the swing, and writes
`Cfg_Kp`, `Cfg_Ti` and `Cfg_Td`. **Temperature will go above setpoint during the test.**
In simulation it went 3 to 36 degrees over; the more oversized the heater, the worse it was.

1. Run the machine under normal conditions. Set `Cfg_HiHiLimit` with room for the overshoot.
   If overshoot could cause damage, tune at a lower setpoint or lower `Cfg_TuneOut`.
2. Set the setpoint, turn on `Enable`, leave `Inp_Manual` off.
3. Set `Cmd_AutoTune` to 1. It clears itself, and `Sts_Tuning` turns on.
4. Stay with the machine. `Val_TuneStep` counts to 5, then `Sts_TuneDone` turns on and PID
   takes over with the new gains. `Cmd_CancelTune` stops it and keeps the old gains.
5. **Upload and save the project.** The gains live in the controller; downloading an older
   file erases them.

Don't write to `Cfg_Kp`, `Cfg_Ti` or `Cfg_Td` from other logic, or the tuned values get overwritten.

If `Sts_TuneFailed` turns on, look for a fault, Enable dropped, manual mode, or
`Cfg_TuneTimeout` (120 min) reached. Raise `Cfg_TuneHyst` if the PV is noisy.
`Cfg_TuneType`: 1 = PID (default), 0 = gentler PI for noisy signals.

## Cooling (optional)

For loads that heat themselves above setpoint, such as a barrel with a screw. Off by default.

1. Set `Cfg_CoolEnable` to 1.
2. Wire the output on its own rung after the AOI: `XIC(Zone1.Out_Cool) OTE(Zone1_Cool_Output)`.
   Set that output channel to the state you want in Program and Fault mode.
3. Run autotune. It tunes heat first, then repeats the swing using the cooling relay and
   writes `Cfg_CoolGain`. `Val_TuneStep` counts to 9. Expect it to take about twice as long.

**The barrel must need some heat during autotune.** Tune with the screw stopped or slow. If it
is heating itself above setpoint the temperature never comes back down, and the tune times out.

| Tag | Default | Meaning |
|---|---|---|
| `Cfg_CoolGain` | 1.0 | Cooling strength setting. Written by autotune |
| `Cfg_CoolCycleTime` | 20 s | At most one relay start per cycle. See relay life below |
| `Cfg_CoolMinOn` | 1 s | Shortest cooling pulse |
| `Cfg_CoolDeadband` | 2 % | Gap between heat and cool, so they don't fight |
| `Cfg_CoolMax` | 100 % | Cooling limit |

**Relay life:** at 20 s the relay can start 180 times an hour while cooling. For a mechanical
relay or a motor starter use about 60 s, or use a solid state output. In simulation 60 s held
within 1 degree on heavy barrels but swung up to 3 degrees on a light one.

By hand: if cooling swings the temperature, lower `Cfg_CoolGain` by 30%. If it is slow to pull
the temperature down, raise it by 25%. In manual, a negative `Set_ManualOut` is cooling %.

`Sts_CoolTuneDone` / `Sts_CoolTuneFailed` report the cooling stage. If only that stage fails, the
new heat gains are kept. A failure usually means the cooling had no measurable effect.

Heat and cool are never on together. Cooling turns off with `Enable` off, a bad sensor, a loop
break or a configuration error. **On an over-temperature trip, heat stays off but cooling keeps
running until the temperature is back at setpoint.**

## Fine tuning by hand

Change one value at a time, then wait for it to settle.

| What you see | Change |
|---|---|
| Overshoots, then settles | Raise `Cfg_Ti` by 25 to 50% |
| Steady swinging around setpoint | Lower `Cfg_Kp` by 30% |
| Slow to respond | Raise `Cfg_Kp` by 25% |
| Sits off setpoint for a long time | Lower `Cfg_Ti` by 25% |
| `Val_CV` is jumpy | Lower `Cfg_Td`, or raise `Cfg_PVFilter` |

`Cfg_Kp` is % output per degree. `Cfg_Ti` and `Cfg_Td` are seconds.

## Faults

Any fault turns heat off and sets `Sts_Fault`.
(Cooling can still run after an over-temperature trip, see above.)

| Status | Meaning | Clears |
|---|---|---|
| `Sts_CfgErr` | `Cfg_HiHiLimit` not set or not above SP, or another setting invalid | When fixed |
| `Sts_PVBad` | PV outside `Cfg_PVMin`/`Cfg_PVMax`, or `Inp_PVFault` on | By itself; **heat resumes** |
| `Sts_OverTemp` | PV reached `Cfg_HiHiLimit` | `Cmd_Reset` |
| `Sts_LoopBreak` | Full heat, no rise: dead heater, blown fuse, failed contactor or loose sensor | `Cmd_Reset` |

`Out_HeatPermit` is on when enabled with no faults. It can drive an upstream contactor,
in addition to the hard-wired limit.
