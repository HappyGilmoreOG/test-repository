# Bottle Fill Checks

A single-page tool for recording filled-bottle weights, converting them to fill volume, and producing fill reports.

## How to use
Open `index.html` in a browser (Chrome or Edge). It needs no server or install. You can copy the file to a plant PC and open it there.

1. **Products & settings**: enter each product's labeled volume (fl oz), density (g/mL), the tare weight of an empty bottle plus cap, and lower and upper fill limits. Choose the scale's weight unit and your line names.
2. **Record weights**: pick the product, line, shift and operator, then key in the gross weight for each filler head. Press Enter to move to the next head. Volume and pass/fail show live.
3. **Records**: filter, export to CSV for Excel, or delete mistakes.
4. **Reports**: choose a date range and product to see the average fill, giveaway, standard deviation, under/over counts, a per-bottle chart, and a per-head breakdown. Print or save it as a PDF, or export a summary CSV.

## Connecting an Ethernet scale
Browsers can't talk to a scale directly, so a small **scale bridge** program runs on the same PC as the page. It connects to the scale over TCP and passes the readings to the page.

1. Install Python 3.8 or newer on the PC (python.org; tick "Add python.exe to PATH"). Nothing else is needed.
2. Copy the `scale-bridge` folder to the PC and double-click `scale_bridge.py`. Leave its window open.
   - If double-clicking opens the file in an editor instead of running it, open Command Prompt in the folder and run `py scale_bridge.py` (or `python scale_bridge.py`).
   - The `.bat` launchers do the same thing. They're optional, and some networks block downloading them.
3. In the page open **Products & settings → Scale connection**, then:
   - tick **Use a network scale** and click **Check bridge**
   - enter the scale's IP address and TCP port, and pick the protocol
   - click **Test read**. Use the **Test console** to see the scale's exact replies if something is off.
4. On **Record weights**, the live weight appears. Press **Capture weight** (or F2), or tick **Auto-capture** so each bottle is recorded once it settles. Lift the bottle off before placing the next one.

Supported protocols:
| Protocol | Typical scales | Command |
|---|---|---|
| MT-SICS | Mettler Toledo terminals and balances | `SI` (or `S` for stable only) |
| SMA standard | Rice Lake, Cardinal, Avery Weigh-Tronix, Fairbanks and others | `W` |
| Continuous output | Any scale set to stream its weight | none |
| Custom | Anything else: set the command, plus regex patterns under Advanced | your choice |

The scale's Ethernet port has to be set to the matching mode in the scale's own setup menu (check its manual for the port number).

**No scale yet?** Double-click `scale_simulator.py` and use IP `127.0.0.1`, port `4001`. It pretends a bottle is placed, settles and is removed, over and over.

The bridge listens only on this PC (`127.0.0.1:8765`) and only accepts requests from the page opened as a file or from localhost. Run `python scale_bridge.py --help` for options.

## The calculation
```
net weight (g)  = gross weight - tare
volume (mL)     = net weight / density
volume (fl oz)  = mL / 29.5735
```

## Important
- The product values that come with the app are **examples**. Replace them with your own measured tare weights and QA-approved densities and limits.
- Data is stored in the browser's local storage on that one computer. Use **Download backup** regularly.
