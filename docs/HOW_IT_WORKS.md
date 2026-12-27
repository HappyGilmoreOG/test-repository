# How the Logix PID Autotuner works

This guide covers how the code is organized and what happens step by step,
and where to make common changes. For how to *use* the app, see the
[README](../README.md).

Language: Python 3. Libraries: **pycomm3** (EtherNet/IP to Logix controllers),
**PySide6** (Qt windows), **pyqtgraph** (trends), **numpy / scipy** (maths).

---

## 1. File map

```
pid_autotuner/
  __init__.py        version number (__version__) – bump this for a release
  __main__.py        "python -m pid_autotuner" starts the GUI
  logix.py           everything that talks to the controller
  experiments.py     the relay and step tests (moves the output, records data)
  tuning.py          the maths: process model fitting, tuning rules, Logix gain units,
                     closed-loop preview, stability margins
  simulator.py       a fake controller with simulated loops (same interface as a PLC)
  profiles.py        per-controller saved settings (custom loops, gain locations,
                     manual control, start conditions)  -> loops.json
  history.py         tuning history shown on the Connect page  -> history.json
  updates.py         checks GitHub Releases for a newer version and installs it
  gui/
    main_window.py   the four pages (Connect, Select loop, Run test, Tune & apply)
    tag_dialogs.py   tag browser, custom loop, gain location and manual control dialogs
    widgets.py       shared look (STYLE), cards, value tiles, trend plots, PV scale bar
    workers.py       background threads so the window never freezes
tests/               automated tests (most run against the simulator)
packaging/           Windows installer: PyInstaller (bundles Python) + Inno Setup
.github/workflows/   GitHub Actions: run tests, build the installer, attach to releases
docs/                this guide
```

Saved data lives in `C:\Users\<you>\.logix_autotuner\` (`loops.json`,
`history.json`). Trend scale choices are stored in Qt settings (Windows
registry under *LogixPIDAutotuner*).

---

## 2. The layers

```
 GUI (gui/*.py)                pages, dialogs, trends – no PLC knowledge
   │  calls, in background threads (gui/workers.py)
   ▼
 Tests (experiments.py)         relay / step test logic, safety checks
   │  uses a LoopAdapter
   ▼
 Loop adapters (logix.py)       PIDELoop, PIDLoop, CustomLoop: "take manual",
   │                            "set output", "restore", read PV/SP/CV, gains
   ▼
 TagIO (logix.py)               read / write tags by name
   ├── LogixConnection          real controller via pycomm3
   └── SimulatedController      simulator.py – same methods, no hardware
```

Because the simulator has the same `TagIO` interface as a real controller,
every test and the whole GUI can be exercised without a PLC.

`tuning.py` is pure maths with no PLC or GUI code, so it can be tested on its
own.

---

## 3. What happens, step by step

### Connect (`main_window.py: _connect → _connected`)
* Builds a `LogixConnection("192.168.1.10/0")` or a `SimulatedController`.
* `LogixConnection` reads the controller's tag list (pycomm3 does this on
  connect). `flatten_tags()` walks every tag, including members of UDTs and
  AOIs, and lists PIDE/PID instructions. PIDE's data type is reported as
  `PID_ENHANCED` (see `TYPE_ALIASES`); a member-name signature is the fallback.

### Select a loop (`open_loop()` in main_window.py, `make_loop()` in logix.py)
* `make_loop` returns a `PIDELoop`, `PIDLoop` or `CustomLoop`.
* Saved settings from `profiles.py` are applied: where gains live
  (`GainStore`: `NativeGainStore` = the instruction's own members,
  `TagGainStore` = separate tags), the manual permission bit and the manual
  output tag.
* `LoopAdapter._check_members()` checks every member it will use exists and
  names any that don't.
* `StatusPoller` (workers.py) reads PV/SP/CV/mode about twice a second for the
  live trend.

### Run a test (`_start_test` → `TestWorker` → `run_relay_test` / `run_step_test`)
All in `experiments.py`, using a `_Runner` that owns the loop for the test:
1. **Wait until steady** – `_wait_until_stable()` samples the loop in its own
   mode and checks `_stability()` against the user's `StabilityCriteria`
   (PV deadband, or PV-off-setpoint / PV drift / output drift).
2. **Take manual** – `LoopAdapter.take_manual()`: sets the permission bit (if
   any), then the instruction-specific `_take_manual()`:
   * PIDE: `ProgProgReq` + `ProgManualReq`, output via `CVProg` (or the chosen
     output tag).
   * PID: `SWM` = 1, output via `SO` (or the chosen tag).
   * Custom: your manual tag, output to your output tag.
3. **Move the output** – relay: switch output up/down each time PV crosses SP;
   step: one step and hold. Every sample is checked against `SafetyLimits`
   (PV limits, max duration), mode changes by someone else, comms failure,
   and whether the output actually follows ("did not follow" check).
4. **Restore** – always, in a `finally:` block: original mode, request bits,
   output tag and permission bit are put back.

### Fit a model and propose gains (`tuning.py`)
* Relay: `analyze_relay()` → ultimate gain/period, then an FOPDT model
  (gain K, lag τ, dead time θ) fitted to the recorded data
  (`fit_fopdt_output_error`, `fopdt_from_relay_exact`).
* Step: `analyze_step()` fits the FOPDT model to the step response.
* `all_rules()` → Lambda, SIMC, IMC, AMIGO, Ziegler–Nichols, Tyreus–Luyben…
  (`rules_from_model`, `rules_from_ultimate`). The speed slider sets λ
  (`lambda_from_speed`).
* `simulate_closed_loop()` draws the preview; `stability_margins()` gives the
  "tolerates dead time up to …" figure.

### Write gains (`_write_gains` → `write_and_read`)
* Gains are kept internally in standard form (Kc, Ti s, Td s) and converted to
  what the instruction expects by `GainFormat` / `to_logix()`:
  PIDE independent (PGain, IGain 1/min, DGain min) or dependent, PID KP/KI/KD,
  or your own units for gain tags.
* Values are read back to verify, and an entry is added to `history.py`.

---

## 4. Where to change common things

| I want to… | Look in |
|---|---|
| Change wording or layout of a page | `gui/main_window.py`, `_build_<page>()` |
| Change colours / fonts | `gui/widgets.py`, `STYLE` and the `*_COLOR` constants |
| Add a tuning rule | `tuning.py`, `rules_from_model()` (or `rules_from_ultimate()`) |
| Change the default robust speed | `tuning.py`, `default_lambda()` |
| Change how manual is taken on PIDE / PID | `logix.py`, `PIDELoop._take_manual` / `PIDLoop._take_manual` |
| Change safety checks during a test | `experiments.py`, `_Runner.sample()` |
| Change what "steady" means | `experiments.py`, `_stability()` and `AUTO_FLOOR` |
| Add a simulated loop | `simulator.py`, `_build()` |
| Release a new version | bump `pid_autotuner/__init__.py`, push, publish a GitHub release (README) |

---

## 5. Running from source and testing

```bash
pip install -e .            # or: pip install -r requirements.txt
python -m pid_autotuner     # start the app
python -m pytest            # run all tests (about a minute)
```

`tests/test_tuning.py` checks the maths, `tests/test_simulated_controller.py`
runs complete tests against the simulator and checks member names against
Rockwell's documented PIDE/PID members, `tests/test_custom_loops.py` covers
custom loops, gain tags and manual control, and `tests/test_history.py` covers
the history file.

The installer is built by GitHub Actions on Windows
(`.github/workflows/build-installer.yml`); to build it on a PC yourself, run
`packaging/build_windows.ps1`.
