# JN70353 Hiland Dairy - Eaton HMi04 to PanelView 800 (7") Conversion

Conversion package for moving the labeler HMI from the Eaton HMi04BU (HMiSoft / Delta DOPSoft, 320x240)
to an Allen-Bradley **PanelView 800, 7"** (2711R-T7T, 800x480), keeping the existing **MicroLogix** PLC.

Everything here was pulled straight out of the original `JN70353_Hiland_Dairy.dop` project file, so the
addresses, limits, texts and alarm messages match what's on the machine today.

## What's in here

| File | What it is |
|---|---|
| `tags/PV800_External_Tags.csv` | **69 PLC tags + 16 alarm-bit tags.** Name, data type, MicroLogix address, controller, description. For import into Connected Components Workbench (CCW). |
| `tags/PV800_Alarms.csv` | The 16 alarms: trigger tag, PLC bit (N7:33/0 to /15) and message text. |
| `REBUILD_GUIDE.md` | **Screen-by-screen rebuild guide** for all 17 screens: every object with its PanelView object type, position and size already scaled to 800x480, tag, button/indicator texts per state, number formats and limits, security, and notes on anything that has to change. |
| `mockups/*.png` | **Drawn mockup of each screen** at 800x480 as proposed for the PanelView. Numbered markers match the rows in the rebuild guide. |
| `JN70353_Hiland_Dairy_PanelView800_Conversion.docx` | **Word version** of this README and the whole rebuild guide, with the mockups, as one document. |
| `images/HMI001-010.png` | The 10 pictures from the original project (logo, labeler head views, threading diagrams, peel edge details). |
| `tools/` | The scripts that decoded the .dop file and generated all of the above. Re-run with `python3 tools/generate.py <file.dop> <output folder>`, then `node tools/make_docx.js <output folder> <file.docx>` for the Word version. |

## Suggested order of work

1. **Create the project in CCW** for the 2711R-T7T and set the controller to the Allen-Bradley DF1 / MicroLogix
   driver: 19200 baud, 8 data bits, no parity, 1 stop bit, PLC station 1 (same as the old panel).
   The controller name in the CSV is `PLC-1`. Change it in the file if yours is different.
2. **Import the tags.** Before importing all of them, **export a tag or two from CCW first** and compare the
   column headers with `PV800_External_Tags.csv`. CCW versions differ slightly. If the headers don't match,
   rename or reorder the columns to match (or send me the exported file and I'll reformat it).
3. **Set up the alarms** from `PV800_Alarms.csv`, one digital alarm per row on tags `ALM_01`-`ALM_16`.
4. **Import the images** from `images/`.
5. **Build the screens** following `REBUILD_GUIDE.md`.
6. **Set up users/security:** old level 5 = Labeler Settings, old level 6 = everything under System Setup,
   plus Save Recipe and Recipe Name Edit.

## Open items to check before commissioning

These came out of the conversion and need a decision or a look at the PLC program:

- [ ] **Recipe names.** The names the operators gave the 20 recipes are stored in the *old panel's memory*,
      not in the .dop file (it only has the defaults "RECIPE 1"..."RECIPE 20"). **Write them down from the
      running panel before it comes out.** The guide suggests showing them as a 20-state indicator on N7:55.
- [ ] **N7:210-N7:229.** The old HMI used a control block at N7:210 and a status block at N7:220. The
      PanelView doesn't use them. Search the PLC program for logic that relies on them (screen changes,
      user level N7:229, B3:1/14, B3:2/3).
- [ ] **N7:6.** The old HMI tag list calls it "BACK BELT SPEED", but the Flow Control Setup screen uses it as the
      STOP delay. Confirm which is right in the PLC program.
- [ ] **Two small PLC rungs (recommended):** (1) labeler head picture state 0-3 = B3:6/4 x 2 + B3:1/0 into a
      spare N7 word; (2) optionally a "labeler fault" bit when N7:33 > 2. Details are in the Main Menu notes.
- [ ] **Implied decimals.** Flag, delay, pitch, accel, decel and the flow-control delays are stored x1000
      (95 = 0.095). Check one of them against the old panel after setting up the first numeric entry.
- [ ] **MicroLogix model.** Check that your MicroLogix model and the PanelView firmware are a supported pair in CCW.

## What changes for the operators

- F1-F4 keys become on-screen buttons (the 7" panel is touch-only).
- The recipe +/- buttons go away (type the number on the keypad), unless PLC logic is added for them.
- Renaming recipes on the panel goes away if fixed names are used (see Recipe screen notes).
- The 7- and 10-digit counters are shown as two or three side-by-side number fields, because the PanelView can't
  combine PLC words.
