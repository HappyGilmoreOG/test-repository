# Logix PID Autotuner

A desktop application that autotunes **PIDE** (function block) and **PID**
(ladder) loops in Allen-Bradley **ControlLogix / CompactLogix** controllers
over EtherNet/IP. It runs an identification test on the live loop, fits a
process model, proposes gains from several proven tuning rules, previews the
result in simulation, and writes the chosen gains back to the controller.

A built-in **simulator** lets you try the whole workflow without hardware.

## Install (Windows)

1. Download **`LogixPIDAutotuner-Setup-<version>.exe`** from the
   [latest release](https://github.com/happygilmoreog/test-repository/releases/latest).
2. Run it and click through (**Next → Install**). No administrator rights are
   needed and **nothing else has to be installed** – Python and all libraries
   are built in. It adds a desktop icon and a Start-menu entry, and appears in
   *Settings → Apps* for uninstalling.

The installer isn't code-signed, so Windows may show *"Windows protected your
PC"*: click **More info → Run anyway**.

### Updates

You never need to download a new version yourself. When the app starts it
checks for a newer version; if there is one it asks **"Version x.y.z is
available"** – click **Update now** and it downloads, installs and reopens by
itself (about a minute). Saved loop setups are kept. Chose *Later*? The button
at the bottom right stays green (**⬆ Update available**) – click it any time.
**Check for updates** there checks again without restarting.

Versions before 1.1.3 only turn that button green at start-up (no question
pops up), so click it to update from those.

### Publishing a new version (for whoever maintains the app)

1. Change `__version__` in `pid_autotuner/__init__.py` (e.g. `1.1.0` → `1.2.0`)
   and commit it.
2. Publish a release with the same number, either way:
   * **On the website:** the repository's **Releases → Draft a new release →
     Choose a tag →** type `v1.2.0` → **Create new tag** → pick the branch with
     your changes as the target → **Publish release**; or
   * **With git:** `git tag v1.2.0` then `git push origin v1.2.0`.

GitHub Actions (`.github/workflows/build-installer.yml`) then runs the tests,
builds the installer on Windows, starts the built program once to check it
works, and attaches it to the release (about 5 minutes). Installed copies then see the update.
Every ordinary push also builds the installer and attaches it to the Actions
run (without publishing), so problems show up before a release.

To build the installer on your own PC instead, see `packaging/build_windows.ps1`.

### Running from source

Install Python 3.10+ (tick **"Add python.exe to PATH"**), then double-click
**`Launch Autotuner.bat`** (or **`Create Desktop Shortcut.bat`** once for a
desktop icon). The first start installs the required packages.

### Other platforms / manual start from source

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
| **2. Select loop** | All `PIDE` / `PID` instructions are listed – controller and program scope, and ones nested inside UDTs and AOIs – plus any custom loops you've set up. Live PV / SP / CV, mode, control action, where the gains are stored and the current gains are shown. **Browse all tags…** searches every tag in the controller; **Save tag list…** saves what the controller reported (send it along if a loop isn't found). |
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

## Loops that aren't listed, and gains stored in other tags

### Custom loops (pick the PV, SP and output tags yourself)

If a loop's PID isn't in the list – e.g. it's inside an AOI whose members
aren't accessible, or the control is built some other way – click
**＋ New custom loop…** on the *Select loop* page and pick its tags. Each field
autocompletes from every tag in the controller (type any part of the name),
and **Browse…** opens a searchable list of all tags, filtered by type.

| Field | What to pick |
|---|---|
| Process value, Setpoint, Output | The tags holding the PV, SP and the loop's output. |
| PV range | The PV's engineering-unit span (used for percent-based tuning). |
| Output range | The output values that mean 0 % and 100 % (e.g. 0 / 100, or 0 / 27648 for a raw analog output). |
| Control action | Reverse (more output raises PV, e.g. heating) or Direct (e.g. cooling). |
| Manual mode tag + Meaning | The BOOL that puts the loop in manual, and whether 1 or 0 means manual (pick "0 = Manual" for an *Auto* bit). |
| Write output to | Where to write the output while in manual (e.g. the AOI's `ManualOut`). Leave empty to write the output tag itself. |
| Mode feedback | Optional BOOL that confirms manual mode (defaults to the manual tag). |
| Gains | See below. |

**Check tags** reads every chosen tag once (nothing is written) so you can
confirm they're right. Setups are saved per controller in
`%USERPROFILE%\.logix_autotuner\loops.json` and appear in the loop list next
time.

During a test the tool writes the output value first, then sets the manual
tag; afterwards it puts the manual tag back exactly as it was. If the output
doesn't follow the values written within 10 s (wrong manual tag or polarity,
wrong output tag, logic overriding it) the test is aborted and the loop
restored.

### Where gains are written

Every loop has a gain location, shown on the *Select loop* page:

* **The PIDE / PID instruction's own gains** (default for listed loops), in
  whatever form the instruction is set to.
* **Separate gain tags elsewhere in the PLC** – for when the logic copies HMI /
  recipe gain tags into the PID each scan (gains written straight to the PID
  would just be overwritten). Pick the P, I and (optional) D tags and their
  units:

  | Units choice | P | I | D |
  |---|---|---|---|
  | Kc, Ti [min], Td [min] – dependent / ISA | Kc | Ti, minutes | Td, minutes |
  | Kc, Ti [s], Td [s] – dependent / ISA | Kc | Ti, seconds | Td, seconds |
  | Kc, reset [repeats/min], Td [min] | Kc | 1/Ti, repeats per minute | Td, minutes |
  | Kp, Ki [1/min], Kd [min] – independent (like PIDE) | Kc | Kc/Ti, per minute | Kc·Td, minutes |
  | Kp, Ki [1/s], Kd [s] – independent (like ladder PID) | Kc | Kc/Ti, per second | Kc·Td, seconds |

  An I value of 0 is written for "no integral action".

For a listed PIDE / PID loop, use **Change where gains are written…** to
switch; the choice is saved per controller. For a custom loop it's part of the
loop setup. Writes are always read back and verified, and **Restore original
gains** writes back the values read when the loop was opened, to the same tags.

The simulator includes an example: `Program:HTST.TIC420_Heat` (an AOI-style
structure with `PV`, `SP`, `Out`, `ManualOut` and an `AutoMode` bit where
0 = manual) whose logic copies `HMI_TIC420_Kc` / `HMI_TIC420_Ti` /
`HMI_TIC420_Td` (Kc, minutes, minutes) into its PID every scan.

## Manual control: which tag is written, and permission bits

During a test the autotuner puts the loop in manual and moves the output:

| Instruction | Manual mode | Output written to (default) |
|---|---|---|
| PIDE | Program-Manual (`ProgProgReq` + `ProgManualReq`) | `CVProg` |
| Ladder PID | Software manual (`SWM`) | `SO` |
| Custom loop | Your manual tag | Your "Write output to" tag |

Select a loop and click **Manual control…** to change two things (saved per
loop and per controller, and shown in the loop's configuration box and the
test plan):

* **Write the output to – another tag.** In a function block sheet the PIDE's
  `CVProg` pin is often wired from a tag (e.g. `…_SO`). The wire overwrites
  anything written to `CVProg` every scan, so the output never moves and the
  test stops with *"the output did not follow the value written"*. Pick the tag
  that feeds the pin; the test writes there (in % of output, like `CVProg`) and
  puts its value back afterwards. The simulator's `FIC_620_CIP_Supply` has its
  `CVProg` wired from `Program:CIP.FIC620_SO` to try this out.
* **Manual permission bit.** Some programs keep a loop in auto unless a bit is
  on (e.g. `Tuning_Enable`). Pick the bit and whether it should be 1 or 0 during
  the test. The autotuner sets it, waits half a second for the logic to see
  it, then takes manual; when the test ends – finished, aborted or failed – it
  restores the loop and then puts the bit back. The simulator's
  `TIC_510_Pasteurizer` is forced to auto unless
  `Program:Past.TIC510_TuneEnable` is 1.

These stay in effect for the whole test. If the PC or network fails mid-test
the autotuner can't put them back, so make sure your logic handles that safely
(for example a timer that clears the permission bit).

## Start conditions (when is the loop steady enough?)

Before touching the loop, both tests watch it in its current mode and start
only when it is steady. On the *Run test* page, **Start conditions** sets:

| Setting | Meaning | Automatic value |
|---|---|---|
| Watch the loop for | Length of the window checked | 10 s |
| PV within ± of setpoint | Average PV − SP over the window (loop in auto) | 3× noise, min 0.15 % of span |
| PV drift less than | Change in average PV between the two halves of the window | 3× noise, min 0.3 % of span |
| Output drift less than | The same for the output, in % | 3× noise, min 0.5 % |
| Wait up to | How long to wait for the loop to settle (0 = check once) | 3 min |
| PV deadband ± | Loop in auto: steady as soon as **every** PV reading in the window is within ± this of setpoint. Wobble inside the band is ignored and the three checks above are skipped. | Off |
| If not steady by then | Start anyway with a warning, or cancel the test | Start anyway |

Example: setpoint 36°, deadband ±1 → the test starts once the PV has stayed
between 35° and 37° for the whole watch time, however much it wobbles inside.

Start conditions are saved per loop. PV limits are in engineering units. "Automatic" adapts to the loop's noise;
untick it to enter your own limit. While waiting, the status line shows each
check, its measured value and its limit (✔ / ✖), so you can see what's holding
the test up.

## Tuning history

The *Connect* page lists **Recent tuning**: every time gains are written (or
the original gains restored) the app records when, which loop and controller,
the gains before → after, the tuning method and the process model.
**Details…** shows the exact tag values; **Open loop** (or double-click)
connects to that controller if needed and opens the loop. The history is
kept on this PC in `C:\Users\<you>\.logix_autotuner\history.json` (last
500 entries); **Clear history…** deletes it.

## Trend scale

Above the trends on the *Select loop* and *Run test* pages, **PV scale**
chooses the vertical scale of the PV / SP plot:

* **Zoom to data** (default) – fits the data, so small changes look large.
* **Full PV range** – the loop's PV range (e.g. 0–100 °).
* **Setpoint ±** – a band around setpoint that follows setpoint changes
  (default ±5 % of the PV range).
* **Fixed min / max** – your own limits.

**Output 0–100 %** shows the whole output range. The choice is remembered for
each page.

## Loops with long dead time

The tests measure the dead time θ (time from an output change until the PV
starts to move) and every tuning rule uses it. The results page shows θ/τ (dead time
÷ lag): above about 0.5 dead time matters; above 1 the loop is dead-time
dominant. Then the app shows advice, and you can:

* **Dead time used for tuning** – enter the real or worst-case dead time (e.g.
  pipe volume ÷ lowest flow). All tunings and the preview are recalculated;
  *Use measured* puts the measured value back.
* **Also preview with dead time +N %** – the preview draws a dashed line showing
  the selected gains on a process whose dead time is longer than expected.
* **Robustness** (under the preview) – for the selected and current gains: the
  longest dead time the loop tolerates before it starts to oscillate, plus gain
  and phase margin. Pick a tuning whose limit is comfortably above the longest
  dead time you expect; it's flagged when there isn't much margin.
* Keep the response speed at or left of the middle and use PI (no derivative).
  For very long dead times, Logix's IMC function block or a Smith predictor
  built with the DEDT instruction can do better than any PID tuning.

The simulator's `TIC_730_Glycol_Cooler` (36 ° setpoint, dead time 2.5× the
lag, noisy PV) shows all of this.

## Safety

Autotuning moves the output of a live process. The tool:

* asks for confirmation before every test and every gain write;
* takes the loop to manual **bumplessly** at its current output;
* aborts immediately and **restores the original mode** if the PV leaves your
  safety band, someone else changes the loop mode, communication fails, the
  time limit is reached, the window is closed, or you press **Abort**;
* clamps the output to the instruction's own CV limits;
* aborts if the output doesn't follow the values it writes (custom loops whose
  manual tag doesn't really take control).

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
* PIDE tags show up in the controller's tag database with the data type
  `PID_ENHANCED`; the tool recognises that (and PIDE/PID structures by their
  members) automatically.
* Tag browsing reads the controller's tag database when you connect. Tags
  with External Access "None" can't be seen, and only the first 32 elements of
  arrays are listed (any element can still be typed in by name). Custom loops
  assume the logic holds the output at the value written while the manual tag
  is set; for a custom loop, if the loop's own logic leaves manual by itself
  the test aborts and restores the manual tag.

## Project layout

The source code is on GitHub: https://github.com/happygilmoreog/test-repository
(branch `claude/cool-faraday-qs84fm`). **[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)**
explains how the code is organized, what happens during a test, and where to
change common things.

```
pid_autotuner/
  logix.py         EtherNet/IP connection (pycomm3), tag browsing, PIDE / PID / custom
                   loop adapters, gain locations, manual control
  experiments.py   relay and step tests: start conditions, safety interlocks, restore
  tuning.py        model fitting, tuning rules, Logix gain units, preview, margins
  simulator.py     simulated controller with practice loops
  profiles.py      saved per-loop settings, per controller (loops.json)
  history.py       tuning history (history.json)
  updates.py       update check / download / install from GitHub Releases
  gui/             PySide6 + pyqtgraph user interface
tests/             unit tests and end-to-end tests against the simulator
packaging/         Windows installer build (PyInstaller + Inno Setup)
.github/workflows/ builds the installer and attaches it to releases
docs/              developer guide
```

## Running the tests

```bash
pip install pytest
python -m pytest
```
