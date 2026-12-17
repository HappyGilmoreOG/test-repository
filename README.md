# Logix PID Autotuner

A desktop application that autotunes **PIDE** (function block) and **PID**
(ladder) loops in Allen-Bradley **ControlLogix / CompactLogix** controllers
over EtherNet/IP. It runs an identification test on the live loop, fits a
process model, proposes gains from several proven tuning rules, previews the
result in simulation, and writes the chosen gains back to the controller.

A built-in **simulator** lets you try the whole workflow without hardware.

## Quick start (Windows)

1. Install Python 3.10+ from https://www.python.org/downloads/ and tick
   **"Add python.exe to PATH"** in the installer.
2. Double-click **`Create Desktop Shortcut.bat`** once. A **PID Autotuner**
   icon appears on your desktop.
3. Double-click the desktop icon to start. The first start installs the
   required packages automatically, which takes a minute or two.

You can also double-click **`Launch Autotuner.bat`** directly. Keep the project
folder where it is, because the shortcut points into it.

### Other platforms / manual start

```bash
pip install -r requirements.txt
python -m pid_autotuner
```

Choose **Simulator** on the first screen to practise, or enter the controller's
IP address (and CPU slot for ControlLogix) to connect to a real PLC.

## Workflow

| Step | What you do |
|------|-------------|
| **1. Connect** | IP address + slot, or the simulator. |
| **2. Select loop** | All controller- and program-scope `PIDE` / `PID` tags are listed (or type a tag name). Live PV / SP / CV, mode, gain form, control action and current gains are shown. |
| **3. Run test** | Pick a **relay test** (recommended; PV oscillates gently around SP) or a **step test** (one output bump; most accurate gain). Set PV safety limits. A plain-language "What will happen" summary is shown before you start, and the live trend runs while the test is in progress. |
| **4. Tune & apply** | See the identified model (gain, lag, dead time, fit quality) with a measured-vs-model plot. Compare tuning rules in a table, drag the **Conservative ↔ Aggressive** slider, and preview the predicted setpoint and disturbance response of the *current* vs. *selected* gains. Fine-tune Kc / Ti / Td, then **Write gains** (confirmation shows old → new native values; gains are read back to verify). **Restore original gains** puts back what was there when you opened the loop. **Save report** writes a JSON summary and CSV of the test data. |

## Tuning methods

Model-based (from the identified first-order-plus-dead-time model):

* **Lambda (PI)** – the process-industry standard, non-oscillatory. Default recommendation.
* **SIMC (PI)** – Skogestad's rule; better disturbance rejection on slow loops.
* **IMC (PID)** – for processes with significant dead time.
* **AMIGO (PI)** – Åström & Hägglund's robust rule.

Ultimate-gain based (relay test): Tyreus-Luyben PI/PID, Ziegler-Nichols PI,
ZN "no overshoot" PID.

The response-speed slider sets the closed-loop time constant λ used by the
Lambda / SIMC / IMC rules.

## How it talks to the loop

| | PIDE | PID (ladder) |
|---|---|---|
| Take manual | `ProgProgReq` + `ProgManualReq`, output via `CVProg` | `SWM` = 1, output via `SO` |
| Restore | Original Auto/Cascade/Manual and Program/Operator state; request bits put back as found | `SWM` back to original |
| Gains | `PGain`, `IGain`, `DGain` | `KP`, `KI`, `KD` |
| Form | `DependIndepend` | `PE` |
| Action | `ControlAction` | `CA` |
| PV span | `PVEUMin` / `PVEUMax` | `MINS` / `MAXS` |

Gain conversions (internally the tool uses standard ISA form, Kc / Ti / Td in seconds, on a percent-of-span basis):

* PIDE independent: `PGain = Kc`, `IGain = Kc/Ti` [1/min], `DGain = Kc·Td` [min]
* PIDE dependent: `PGain = Kc`, `IGain = Ti` [min], `DGain = Td` [min]
* PID independent: `KP = Kc`, `KI = Kc/Ti` [1/s], `KD = Kc·Td` [s]
* PID dependent: `KP = Kc`, `KI = Ti` [min/repeat], `KD = Td` [min]

## Safety

Autotuning moves the output of a live process. The tool:

* asks for confirmation before every test and every gain write;
* takes the loop to manual **bumplessly** at its current output;
* aborts immediately and **restores the original mode** if the PV leaves your
  safety band, someone else changes the loop mode, communication fails, the
  time limit is reached, the window is closed, or you press **Abort**;
* clamps the output to the instruction's own CV limits.

It is **not a safety system**. Only test with operations' agreement, with the
process steady, and with someone able to intervene.

## Limitations / things to verify on your system

* **Verify the gain conversion against your firmware's instruction reference
  before writing gains to a production loop**, especially the units of
  `IGain` / `DGain` in the PIDE dependent form and of `KI` / `KD` in ladder PID.
  The conversions live in `pid_autotuner/tuning.py` (`to_logix` / `from_logix`)
  and are covered by unit tests.
* The test logic runs on the PC, not in the controller, so its timing depends
  on network polling (typically 10–100 ms). It suits process loops with dead
  time + lag of a few seconds or more (temperature, pressure, flow, level-
  with-self-regulation). Very fast loops (sub-second) need an in-controller
  relay instead.
* **Integrating processes** (e.g. tank level with a pump out) are not modelled
  yet – the step and relay analysis assume a self-regulating process.
* On lag-dominant processes a relay test measures the gain/lag ratio and dead
  time precisely but the gain and lag individually less so; the tuning remains
  valid. Use a step test if you need an accurate process gain.
* PIDE: if `ProgValueReset` is set, or logic/HMI faceplates force the mode,
  the tool cannot take program-manual control and will refuse to run. Loops in
  Hand or Override mode are not tested.
* Gains are written online. Upload the project in Studio 5000 afterwards so the
  offline file matches the controller.

## Project layout

```
pid_autotuner/
  tuning.py        model identification, tuning rules, Logix gain conversion, closed-loop simulation
  logix.py         EtherNet/IP connection (pycomm3) and PIDE / PID loop adapters
  experiments.py   relay and step test runners with safety interlocks
  simulator.py     simulated controller with three loops
  gui/             PySide6 + pyqtgraph user interface
tests/             unit tests and end-to-end tests against the simulator
```

## Running the tests

```bash
pip install pytest
python -m pytest
```
