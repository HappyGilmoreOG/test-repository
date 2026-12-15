# Screen-by-Screen Rebuild Guide - PanelView 800, 7" (800x480)
Generated from `JN70353_Hiland_Dairy.dop` (HMI04BU 8 Blue, HMiSoft/DOPSoft 1.21.00.0, 320x240).
## How to read this

* **Positions and sizes are already scaled to 800x480.** The old 320x240 layout is stretched 2.5x across and 2x down to fill the 7" screen. Buttons get wider, which suits touch. If you'd rather keep the original proportions, use 2x both ways and center it (80 px margin left and right).
* **Font sizes:** roughly double the original (the old panel mostly used 10-14 pt; use about 20-28 pt).
* **Tag** column: `PV800 tag name (PLC address)`. Every tag is in `tags/PV800_External_Tags.csv`.
* **Indicator states** are listed as `value: "text"`. The original panel was monochrome (grey shades only), so you're free to add color.
* Objects are listed top-to-bottom, left-to-right. Empty spacer text objects from the original are left out.
* Anything the PanelView can't do the same way (macros, HMI internal memory, function keys, per-button security) is flagged under **Notes** for that screen.

## Screen list

| # | Screen | Reached from | Security |
|---|---|---|---|
| 1 | Startup | (startup screen) | - |
| 2 | Main Menu | Alarm History, Alarm Screen, Countdown Counter, Labeler Settings, Recipe, Startup, System Setup Menu, Threading (F4 key) | - |
| 3 | Alarm Screen | Alarm History, Main Menu (F2 key) | - |
| 4 | Alarm History | Alarm Screen | - |
| 5 | Recipe | Main Menu (F1 key), Recipe Name Edit | - |
| 6 | System Setup Menu | Gate Control, Labeler Motion, Main Menu (F4 key), Maintenance Counter, Tech Menu | level 6 |
| 7 | Tech Menu | Input Display, Jog Screen (F4 key), Output Display, System Setup Menu | level 6 |
| 8 | Labeler Settings | Main Menu | level 5 |
| 9 | Labeler Motion | System Setup Menu | level 6 |
| 10 | Maintenance Counter | System Setup Menu | level 6 |
| 11 | Countdown Counter | Main Menu | - |
| 12 | Threading | Main Menu (F3 key) | - |
| 13 | Jog Screen | Tech Menu (F1 key) | - |
| 14 | Recipe Name Edit | Recipe | level 6 |
| 15 | Input Display | Output Display, Tech Menu (F2 key) | - |
| 16 | Output Display | Input Display | - |
| 17 | Gate Control | System Setup Menu | level 6 |

## Things that apply to every screen

1. **Communication.** The old panel talked DF1 serial to the MicroLogix at 19200 baud, 8 data bits, no parity, 1 stop bit, PLC station 1. Set the PanelView 800 controller to the Allen-Bradley DF1 / MicroLogix driver with the same settings. Check that your MicroLogix model and the PanelView firmware support each other in CCW's controller list.
2. **No macros.** The PanelView 800 has no scripting. Each macro was either redundant (copying a value the PanelView can read directly), replaced by a different object setup, or needs a small PLC rung. Each case is listed in that screen's notes.
3. **Function keys.** The old HMI04 used physical F1-F4 keys on four screens (Main Menu, Tech Menu, Threading, Jog Screen). The 7" PanelView is touch-only, so each becomes an on-screen Goto Screen button.
4. **Security.** The old panel had user levels on individual buttons (level 5 and 6). The PanelView 800 sets security per screen, so protect the screen a button leads to. Where the protected thing was a button on an otherwise open screen (SAVE RECIPE, maintenance counter RESET and preset entry), the notes say what to do.
5. **Old HMI control and status blocks.** The old panel was set up to read a control block at **N7:210-N7:217** (lets the PLC change screens, etc.) and to write a status block at **N7:220**. The PanelView doesn't use these. **Search the PLC program for N7:210-N7:229.** Any logic that changes screens or reads the panel's status through them will need rework. N7:229 (USER LEVEL) is shown on the Tech Menu and is probably part of this.
6. **Alarms.** The 16 alarms are bits 0-15 of `LBLR1_ALARM_WORD (N7:33)`. The tag file has one Boolean tag per bit (`ALM_01`...`ALM_16` = `N7:33/0`...`N7:33/15`), and `PV800_Alarms.csv` lists the message for each. In CCW create one digital alarm per row. The old panel checked alarms every 3 seconds and kept 10 history records.
7. **Images** are in `images/`, named as in the original project (HMI001-HMI010).

---

## 1. Startup

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Goto Screen Button | 10, 0 | 780 x 472 |  | (invisible touch area) | Go to: **Main Menu**; had macro - see notes |
| 2 | Image | 300, 88 | 200 x 160 |  |  |  |
| 3 | Text | 30, 264 | 330 x 56 |  | WS Packaging - |  |
| 4 | Text | 360, 264 | 410 x 56 |  | Automated Systems |  |

**Notes**

* The whole screen is one invisible **Goto Screen button** (touch anywhere -> Main Menu). On the PanelView, either keep it that way or set **Main Menu as the startup screen** and drop this screen.
* Its macro pre-loaded the 20 default recipe names ("RECIPE 1"..."RECIPE 20") into HMI memory the first time the panel started. Not needed on the PanelView - see the Recipe screen notes.
* The 80x80 rectangle holds the WS Packaging logo -> use `images/HMI001.png`.

---

## 2. Main Menu

**Function keys on the old panel:** F1 -> Recipe, F2 -> Alarm Screen, F3 -> Threading, F4 -> System Setup Menu (level 6)

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Multistate Indicator | 0, 0 | 198 x 158 | old HMI memory $2.0 -> LBLR1_ALARM_WORD (N7:33) &gt; 2 | 0: image HMI001.png |  |
| 2 | Multistate Indicator | 202, 2 | 280 x 78 | LOW_LABEL_SUPPLY (B3:0/4) | 0: image HMI006.png |  |
| 3 | Text | 550, 4 | 248 x 28 |  | F1-RECIPES |  |
| 4 | Multistate Indicator | 210, 8 | 75 x 60 | LOW_LABEL_SUPPLY (B3:0/4) | 1: flashing |  |
| 5 | Multistate Indicator | 290, 8 | 180 x 64 | LOW_LABEL_SUPPLY (B3:0/4) | 1: "LOW LABEL<br>SUPPLY" |  |
| 6 | Multistate Indicator | 15, 10 | 158 x 64 | old HMI memory $2.0 -> LBLR1_ALARM_WORD (N7:33) &gt; 2 | 1: "LABELER<br>FAULT" |  |
| 7 | Text | 550, 36 | 248 x 28 |  | F2-ALARMS |  |
| 8 | Text | 500, 68 | 298 x 28 |  | F3- WEB THREADING |  |
| 9 | Multistate Indicator | 58, 82 | 75 x 60 | old HMI memory $2.0 -> LBLR1_ALARM_WORD (N7:33) &gt; 2 | 1: flashing |  |
| 10 | Text | 500, 100 | 298 x 28 |  | F4-MAINTENANCE |  |
| 11 | Multistate Indicator | 250, 140 | 300 x 312 | old HMI memory $4 -> spare N7 word set by PLC (0-3) | 0: image HMI002.png; 1: image HMI003.png; 2: image HMI004.png; 3: image HMI005.png |  |
| 12 | Goto Screen Button | 250, 140 | 300 x 312 |  | (invisible touch area) | Go to: **Labeler Settings**; **security level 5** |
| 13 | Goto Screen Button | 0, 180 | 230 x 78 |  | "COUNTDOWN<br>COUNTER" | Go to: **Countdown Counter** |
| 14 | Maintained Push Button | 0, 280 | 200 x 100 | BACK_BELT_ENABLE (B3:1/1) | 0: "BACK BELT<br>DISABLED"; 1: "BACK BELT<br>ENABLED" | toggles 0/1 |
| 15 | Maintained Push Button | 0, 380 | 200 x 98 | LBLR1_ENABLE (B3:1/0) | 0: "LABELER<br>DISABLED"; 1: "LABELER<br>ENABLED" | toggles 0/1 |
| 16 | Momentary Push Button | 625, 400 | 175 x 80 | LBLR1_JOG (B3:4/4) | "DISPENSE<br>LABEL" | 1 while pressed, 0 on release |

**Notes**

* **Function keys -> on-screen buttons.** The old panel's F1-F4 keys did: F1 -> Recipe, F2 -> Alarm Screen, F3 -> Threading, F4 -> System Setup Menu (**security level 6**). The 7" PanelView is touch-only, so replace the four "F1-RECIPES / F2-ALARMS / F3- WEB THREADING / F4-MAINTENANCE" text labels (top right) with four Goto Screen buttons. With the extra width there's room for them along the top right.
* **Labeler head graphic (center).** One of 4 images based on head direction and labeler enable:

  | HEAD_LEFT_HAND (B3:6/4) | LBLR1_ENABLE (B3:1/0) | Image |
  |---|---|---|
  | 0 (right hand) | 0 (disabled) | HMI002.png |
  | 0 (right hand) | 1 (enabled) | HMI003.png |
  | 1 (left hand) | 0 (disabled) | HMI004.png |
  | 1 (left hand) | 1 (enabled) | HMI005.png |

  The old macro worked out a value 0-3 (`B3:6/4 x 2 + B3:1/0`). The PanelView can't do that math, so the simplest way is **one PLC rung** that writes that 0-3 value into a spare N7 word, then use a Multistate Indicator with these 4 images on that word. (Check the PLC program for an unused N7 word first and add it to the tag list.)
* **Hidden button on the graphic.** An invisible Goto Screen button sits on top of the head graphic: touching the picture opens **Labeler Settings** (security level 5). Keep that, or add a visible "LABELER SETTINGS" button.
* **Top left: logo / "LABELER FAULT".** Normally shows the WS logo (`HMI001.png`). On a fault it shows a flashing "LABELER FAULT". The old macro called it a fault when `LBLR1_ALARM_WORD (N7:33) > 2`, which roughly means "any alarm other than bit 0 (unused) or bit 1 (low label supply, which has its own indicator)". Two quirks to know about: bits 0 and 1 *together* (value 3) also count as a fault, and bit 15 on its own does *not*, because N7:33 is a signed word and goes negative. Options on the PanelView:
  1. A Multistate Indicator on `LBLR1_ALARM_WORD` with states 0, 1 and 2 = no fault and the **error/default state** = "LABELER FAULT" (flashing), or
  2. A PLC rung that sets a spare B3 bit when N7:33 > 2, then a plain 2-state indicator.
  The three stacked lamps in the table (79x79 image, 63x32 text, 30x30 lamp) are all this one fault indicator. Build it as a single object.
* **"LOW LABEL SUPPLY" indicator** (three stacked lamps on B3:0/4) is the same idea: build one flashing indicator.
* **User level reset.** The old cycle macro set `USER_LEVEL_CLEAR (B3:2/3)` whenever `USER_LEVEL (N7:229) = 5`. If the PLC relies on that, add it to the PLC logic (`EQU N7:229 5 -> OTE B3:2/3`).

---

## 3. Alarm Screen

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Alarm Table (active alarms) | 0, 0 | 800 x 310 |  |  |  |
| 2 | Momentary Push Button | 0, 316 | 250 x 78 | ALARM_HORN_RESET (B3:7/1) | "RESET<br>ALARM HORN" | 1 while pressed, 0 on release |
| 3 | Goto Screen Button | 615, 326 | 185 x 78 |  | "ALARM<br>HISTORY" | Go to: **Alarm History** |
| 4 | Momentary Push Button | 425, 402 | 185 x 78 | RESET_FAULTS (B3:4/7) | "RESET<br>FAULTS" | 1 while pressed, 0 on release; had macro - see notes |
| 5 | Goto Screen Button | 615, 402 | 185 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu** |
| 6 | Text | 0, 434 | 265 x 46 |  | ALARMS |  |

**Notes**

* `Active Alarm List` -> PanelView **Alarm Table** showing active alarms. Alarms are set up from `tags/PV800_Alarms.csv`.
* The old screen macro copied N7:33 into HMI memory so the alarm system could read it. **Not needed:** the PanelView alarms point straight at the PLC bits.
* RESET FAULTS: the old macro also set B3:4/7. A Momentary Push Button on `RESET_FAULTS` does the same.

---

## 4. Alarm History

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Alarm Table (history) | 2, 0 | 798 x 400 |  |  |  |
| 2 | Goto Screen Button | 450, 402 | 175 x 78 |  | "ALARM<br>SCREEN" | Go to: **Alarm Screen** |
| 3 | Goto Screen Button | 625, 402 | 175 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu** |
| 4 | Text | 0, 434 | 392 x 46 |  | ALARM HISTORY |  |

**Notes**

* `Alarm History List` -> PanelView **Alarm Table** showing alarm history (with time stamps).
* The cycle macro (copy N7:33) is not needed - see Alarm Screen.

---

## 5. Recipe

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 508 x 46 |  | RECIPE CONTROL |  |
| 2 | Rectangle | 0, 56 | 390 x 168 |  |  |  |
| 3 | + button (no PV800 equivalent - see notes) | 422, 56 | 128 x 70 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) | "+" | + by 1, limit 20; had macro - see notes |
| 4 | Text | 30, 64 | 330 x 64 |  | RECIPE NUMBER |  |
| 5 | Numeric Entry (keypad) | 30, 136 | 330 x 72 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) |  | format `##`; Min 1 / Max 20; had macro - see notes |
| 6 | - button (no PV800 equivalent - see notes) | 422, 146 | 128 x 70 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) | "-" | - by 1, limit 1; had macro - see notes |
| 7 | (see notes) | 0, 224 | 798 x 80 | old HMI memory *$510 -> recipe names on RECIPE_NUMBER (N7:55) |  |  |
| 8 | Goto Screen Button | 552, 312 | 248 x 78 |  | "RECIPE<br>NAME EDIT" | Go to: **Recipe Name Edit**; **security level 6** |
| 9 | Momentary Push Button | 0, 336 | 210 x 144 | old HMI memory $1.0 -> RECIPE_LOAD_REQ (B3:0/6) | "LOAD<br>RECIPE" (pressed: "LOADING<br>RECIPE") | 1 while pressed, 0 on release; had macro - see notes |
| 10 | Momentary Push Button | 258, 336 | 210 x 144 | old HMI memory $1.1 -> RECIPE_SAVE_REQ (B3:0/7) | "SAVE<br>RECIPE" (pressed: "SAVING<br>RECIPE") | 1 while pressed, 0 on release; **security level 6**; had macro - see notes |
| 11 | Goto Screen Button | 550, 400 | 248 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu** |

**Notes**

**This screen needs the most rework.** The old HMI did the recipe-name handling itself with macros and internal memory, which the PanelView can't do.

* **Recipe number:** put a Numeric Entry directly on `RECIPE_NUMBER (N7:55)`, min 1 max 20. The old screen edited an HMI register and a macro copied it into N7:55. Writing straight to N7:55 gives the same result.
* **+ / - buttons:** the PanelView 800 has no increment/decrement button. Either drop them (the keypad entry is enough), or add two Momentary buttons on spare B3 bits with PLC logic that adds/subtracts 1 within 1-20.
* **Recipe name display (string display, full width):** the old panel showed the name of the selected recipe from HMI memory. Easiest replacement: a **Multistate Indicator on `RECIPE_NUMBER`** with 20 states, each state's text = that recipe's name.
  - **Get the real names from the running panel first.** The names the operators typed in are stored in the old panel's memory, not in this .dop file. The file only has the defaults "RECIPE 1"..."RECIPE 20". Write the current names down before the old panel is removed.
  - With this approach, renaming a recipe means editing the PanelView project in CCW. If operators really need to rename on the panel, the names would have to move into the PLC (a string file, which only some MicroLogix models have). Ask me if you want to go that route.
* **SAVE RECIPE** (security level 6) and **LOAD RECIPE**: Momentary Push Buttons on `RECIPE_SAVE_REQ (B3:0/7)` / `RECIPE_LOAD_REQ (B3:0/6)`. The PLC does the recipe work, so these carry over directly. The PanelView sets security per screen rather than per button. To keep SAVE protected, put it on its own protected screen or accept it being unprotected.
* **RECIPE NAME EDIT** button (level 6): drop it if you use the fixed-name approach above.

---

## 6. System Setup Menu

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 508 x 46 |  | SYSTEM SETUP MENU |  |
| 2 | Goto Screen Button | 0, 80 | 230 x 78 |  | "MAINTENANCE<br>COUNTER" | Go to: **Maintenance Counter**; **security level 6** |
| 3 | Goto Screen Button | 275, 80 | 230 x 78 |  | "FLOW GATE<br>SETUP" | Go to: **Gate Control**; **security level 6** |
| 4 | Goto Screen Button | 0, 180 | 230 x 78 |  | "LABELER<br>MOTION" | Go to: **Labeler Motion**; **security level 6** |
| 5 | Goto Screen Button | 0, 280 | 230 x 78 |  | "TECH<br>MENU" | Go to: **Tech Menu**; **security level 6** |
| 6 | Goto Screen Button | 625, 402 | 175 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu**; had macro - see notes |

**Notes**

* All the menu buttons except MAIN MENU were **security level 6**. On the PanelView, protect the destination screens (Maintenance Counter, Tech Menu, Labeler Motion, Flow Gate Setup).
* The MAIN MENU button's macro set `RESET_USER_LEVEL (B3:1/14)` on the way out. To keep it, make MAIN MENU a Momentary button on B3:1/14 *and* a Goto (or place a Goto button over a momentary). Better still, check what the PLC does with B3:1/14. It may only matter to the old HMI's password system.

---

## 7. Tech Menu

**Function keys on the old panel:** F1 -> Jog Screen, F2 -> Input Display

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 195 x 32 |  | USER LEVEL |  |
| 2 | Text | 260, 0 | 310 x 60 |  | DISPENSE COUNTER<br>(LIFETIME) |  |
| 3 | Text | 605, 8 | 192 x 56 |  | F1-<br>JOG SETUP |  |
| 4 | Numeric Display | 40, 34 | 108 x 60 | USER_LEVEL (N7:229) |  | 1 digits |
| 5 | Numeric Display | 295, 58 | 240 x 50 | old HMI memory $40 -> LIFETIME_MILLIONS / _THOUSANDS / _UNITS (N7:120-122) |  | 10 digits |
| 6 | Text | 605, 100 | 192 x 56 |  | F2-<br>I/O DISPLAY |  |
| 7 | Login Button | 0, 102 | 215 x 96 |  | "ENTER<br> PASSWORD" |  |
| 8 | Maintained Push Button | 388, 130 | 200 x 98 | FLOW_CONTROL_DISABLE (B3:2/8) | 0: "FLOW<br>CONTROL<br>ENABLED"; 1: "FLOW<br>CONTROL<br>DISABLED" | toggles 0/1 |
| 9 | (see notes - users are set up in CCW) | 0, 198 | 215 x 98 |  | "EDIT<br>PASSWORD<br>TABLE" |  |
| 10 | Text | 388, 248 | 198 x 72 |  | STEPPER<br>RESOLUTION |  |
| 11 | Text | 622, 248 | 175 x 48 |  | HEAD<br>DIRECTION |  |
| 12 | Maintained Push Button | 620, 298 | 180 x 80 | HEAD_LEFT_HAND (B3:6/4) | 0: "RIGHT<br>HAND"; 1: "LEFT<br>HAND" | toggles 0/1 |
| 13 | Rectangle | 0, 320 | 340 x 160 |  |  |  |
| 14 | Multistate Push Button | 388, 328 | 200 x 104 | STEPPER_RESOLUTION (N7:29) | 0: "1600<br>PULSES<br>/ REV"; 1: "2000<br>PULSES<br>/ REV"; 2: "3200<br>PULSES<br>/ REV" |  |
| 15 | Text | 12, 330 | 310 x 64 |  | BROKEN WEB SETUP<br>(MISSING LABELS) |  |
| 16 | Numeric Entry (keypad) | 20, 398 | 285 x 72 | BROKEN_WEB_MISSING_LABELS (N7:30) |  | format `####`; Min 0 / Max 9999 |
| 17 | Goto Screen Button | 625, 402 | 175 x 78 |  | "SYSTEM<br>SETUP" | Go to: **System Setup Menu** |

**Notes**

* **ENTER PASSWORD** -> PanelView **Login** button. **EDIT PASSWORD TABLE** -> no on-screen equivalent; users and passwords are set up in CCW (and can be managed on the terminal). Re-create the old levels as PanelView users/roles. Level 5 was used for Labeler Settings and level 6 for everything in System Setup.
* **USER LEVEL** display reads `USER_LEVEL (N7:229)`. Check where the PLC gets this value. If the old HMI wrote it (through its status block at N7:220), it will no longer update.
* **DISPENSE COUNTER (LIFETIME):** the old macro calculated `N7:120 x 1,000,000 + N7:121 x 1,000 + N7:122` to show one 10-digit number. The PanelView can't do math, so place **three Numeric Displays side by side**: `LIFETIME_MILLIONS` (4 digits), `LIFETIME_THOUSANDS` (3 digits, leading zeros on) and `LIFETIME_UNITS` (3 digits, leading zeros on). Optionally add commas between them as text.
* **Function keys:** F1 -> Jog Screen, F2 -> Input Display. Replace the "F1- JOG SETUP" and "F2- I/O DISPLAY" text with two Goto Screen buttons.
* **FLOW CONTROL** button: state 0 shows "ENABLED", state 1 shows "DISABLED" (bit ON = disabled). Keep the texts that way round.

---

## 8. Labeler Settings

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 508 x 46 |  | LABELER SETUP |  |
| 2 | Rectangle | 0, 56 | 390 x 168 |  |  |  |
| 3 | Rectangle | 410, 56 | 390 x 168 |  |  |  |
| 4 | Text | 30, 64 | 330 x 64 |  | LABELER SPEED<br>(INCHES / MINUTE) |  |
| 5 | Text | 440, 64 | 330 x 64 |  | LABEL FLAG<br>(INCHES) |  |
| 6 | Numeric Entry (keypad) | 30, 136 | 330 x 72 | LBLR1_SPEED (N7:0) |  | format `####`; Min 100 / Max 2400 |
| 7 | Numeric Entry (keypad) | 440, 136 | 330 x 72 | LBLR1_FLAG (N7:1) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0.095 / Max 9.999 (raw 95-9999) |
| 8 | Rectangle | 0, 224 | 390 x 168 |  |  |  |
| 9 | Rectangle | 410, 224 | 390 x 168 |  |  |  |
| 10 | Text | 30, 232 | 330 x 64 |  | LABEL DELAY<br>(SECONDS) |  |
| 11 | Text | 440, 232 | 330 x 64 |  | LABEL PITCH<br>(INCHES) |  |
| 12 | Numeric Entry (keypad) | 30, 304 | 330 x 72 | LBLR1_DELAY (N7:2) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0 / Max 9.999 (raw 0-9999) |
| 13 | Numeric Entry (keypad) | 440, 304 | 330 x 72 | LBLR1_PITCH (N7:3) |  | format `##.###`; 3 decimal places (tag holds value x1000); Min 0.375 / Max 25 (raw 375-25000) |
| 14 | Goto Screen Button | 625, 402 | 175 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu** |

**Notes**

* All four settings are integers in the PLC with an implied decimal point (e.g. 95 in N7:1 = 0.095 in). In CCW set the Numeric Entry to **3 decimal places** so the raw integer is shown with the point. Check one value against the old panel to confirm the scaling. Min/max are given both ways in the table.
* Reached from the hidden button on the Main Menu head graphic (security level 5) - protect this screen.

---

## 9. Labeler Motion

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 790 x 46 |  | LABELER MOTION SETTINGS |  |
| 2 | Rectangle | 0, 56 | 390 x 168 |  |  |  |
| 3 | Rectangle | 410, 56 | 390 x 168 |  |  |  |
| 4 | Text | 30, 64 | 330 x 64 |  | LABEL ACCEL<br>(INCHES) |  |
| 5 | Text | 440, 64 | 330 x 64 |  | LABEL DECEL<br>(INCHES) |  |
| 6 | Numeric Entry (keypad) | 30, 136 | 330 x 72 | LBLR1_ACCEL (N7:4) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0.063 / Max 9.999 (raw 63-9999); **security level 6** |
| 7 | Numeric Entry (keypad) | 440, 136 | 330 x 72 | LBLR1_DECEL (N7:5) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0.063 / Max 9.999 (raw 63-9999); **security level 6** |
| 8 | Goto Screen Button | 625, 402 | 175 x 78 |  | "SYSTEM<br>SETUP" | Go to: **System Setup Menu** |

**Notes**

* ACCEL and DECEL entries were each **security level 6**. Protect the screen (it's only reachable from System Setup, which is already level 6).
* Values are x1000 integers like Labeler Settings - 3 decimal places.

---

## 10. Maintenance Counter

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 790 x 46 |  | MAINTENANCE COUNTER |  |
| 2 | Text | 0, 96 | 375 x 80 |  | CURRENT<br>LABEL COUNT |  |
| 3 | Numeric Display | 395, 96 | 350 x 80 | old HMI memory $10 -> MAINT_COUNT_THOUSANDS / _UNITS (N7:102-103) |  | 7 digits |
| 4 | Text | 0, 192 | 375 x 92 |  | COUNTER<br>PRESET |  |
| 5 | Numeric Entry (keypad) | 395, 192 | 385 x 92 | old HMI memory $20 -> MAINT_PRESET_THOUSANDS / _UNITS (N7:100-101) |  | format `#######`; Min 0 / Max 9999999; **security level 6** |
| 6 | Text | 0, 300 | 450 x 80 |  | MAINTENANCE COUNTER<br>FAULT OPERATION |  |
| 7 | Maintained Push Button | 475, 300 | 250 x 80 | MAINT_COUNTER_SHUTDOWN (B3:7/12) | 0: "WARNING"; 1: "SHUTDOWN" | toggles 0/1 |
| 8 | Momentary Push Button | 0, 398 | 240 x 80 | MAINT_COUNTER_RESET (B3:5/0) | "RESET<br>COUNTER" | 1 while pressed, 0 on release; **security level 6** |
| 9 | Goto Screen Button | 605, 402 | 195 x 78 |  | "SYSTEM<br>SETUP" | Go to: **System Setup Menu** |

**Notes**

* **Current label count:** the macro combined `N7:102 x 1000 + N7:103`. Use **two Numeric Displays side by side**: `MAINT_COUNT_THOUSANDS` (4 digits) and `MAINT_COUNT_UNITS` (3 digits, leading zeros on).
* **Counter preset entry (level 6):** the old panel took one 7-digit number and a macro split it into thousands (N7:100) and units (N7:101). On the PanelView use **two Numeric Entries**: "Preset x1000" on `MAINT_PRESET_THOUSANDS` (0-9999) and "Preset units" on `MAINT_PRESET_UNITS` (0-999). Alternatively, add PLC logic to split a single 32-bit value.
* RESET COUNTER was security level 6.

---

## 11. Countdown Counter

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 790 x 46 |  | COUNTDOWN COUNTER |  |
| 2 | Text | 0, 80 | 295 x 92 |  | REMAINING<br>LABELS<br>TO APPLY |  |
| 3 | Numeric Display | 300, 80 | 238 x 92 | COUNTDOWN_ACC (C5:5.ACC) |  | 5 digits |
| 4 | Numeric Entry (keypad) | 300, 202 | 342 x 92 | COUNTDOWN_PRESET (N7:110) |  | format `#####`; Min 0 / Max 32500 |
| 5 | Text | 0, 204 | 278 x 92 |  | COUNTER<br>PRESET |  |
| 6 | Maintained Push Button | 0, 308 | 240 x 80 | COUNTDOWN_ENABLE (B3:5/2) | 0: "COUNTER<br>DISABLED"; 1: "COUNTER<br>ENABLED" | toggles 0/1 |
| 7 | Momentary Push Button | 0, 400 | 240 x 80 | COUNTDOWN_RESET (B3:5/1) | "RESET<br>COUNTER" | 1 while pressed, 0 on release |
| 8 | Goto Screen Button | 625, 402 | 175 x 78 |  | "MAIN<br>MENU" | Go to: **Main Menu**; had macro - see notes |

**Notes**

* REMAINING LABELS reads the counter accumulator `C5:5.ACC` directly.
* The MAIN MENU button set `RESET_USER_LEVEL (B3:1/14)` on the way out - same note as System Setup Menu.

---

## 12. Threading

**Function keys on the old panel:** F4 -> Main Menu

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Multistate Indicator | 5, 4 | 425 x 468 | HEAD_LEFT_HAND (B3:6/4) | 0: image HMI007.png; 1: image HMI008.png |  |
| 2 | Multistate Indicator | 468, 4 | 325 x 164 | HEAD_LEFT_HAND (B3:6/4) | 0: image HMI009.png; 1: image HMI010.png |  |
| 3 | Text | 468, 174 | 325 x 40 |  | PEEL EDGE DETAIL |  |
| 4 | Text | 635, 440 | 165 x 40 |  | F4-RETURN |  |

**Notes**

* Two Multistate Indicators on `HEAD_LEFT_HAND (B3:6/4)` showing pictures: the threading diagram (0 -> HMI007.png, 1 -> HMI008.png) and the peel edge detail (0 -> HMI009.png, 1 -> HMI010.png).
* F4 -> Main Menu: replace the "F4-RETURN" text with a Goto Screen button.

---

## 13. Jog Screen

**Function keys on the old panel:** F4 -> Tech Menu

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 392 x 46 |  | JOG SETUP |  |
| 2 | Rectangle | 0, 56 | 390 x 168 |  |  |  |
| 3 | Rectangle | 408, 56 | 390 x 168 |  |  |  |
| 4 | Text | 30, 64 | 330 x 64 |  | LABELER SPEED<br>(INCHES / MINUTE) |  |
| 5 | Text | 422, 64 | 358 x 64 |  | PULL ROLL<br>SPEED TESTING |  |
| 6 | Numeric Entry (keypad) | 30, 136 | 330 x 72 | LBLR1_SPEED (N7:0) |  | format `####`; Min 100 / Max 2400 |
| 7 | Momentary Push Button | 422, 136 | 175 x 80 | PULL_ROLL_TEST_START (B3:4/0) | "START" | 1 while pressed, 0 on release |
| 8 | Momentary Push Button | 610, 136 | 175 x 80 | PULL_ROLL_TEST_STOP (B3:4/1) | "STOP" | 1 while pressed, 0 on release |
| 9 | Rectangle | 0, 268 | 390 x 208 |  |  |  |
| 10 | Text | 30, 276 | 330 x 98 |  | MANUAL LABEL<br>DISPENSE SPEED<br>(INCHES / MINUTE) |  |
| 11 | Momentary Push Button | 415, 280 | 175 x 80 | LBLR1_JOG (B3:4/4) | "DISPENSE<br>LABEL" | 1 while pressed, 0 on release |
| 12 | Momentary Push Button | 615, 280 | 175 x 80 | RESET_FAULTS (B3:4/7) | "RESET<br>FAULTS" | 1 while pressed, 0 on release; had macro - see notes |
| 13 | Numeric Entry (keypad) | 30, 384 | 330 x 72 | MANUAL_DISPENSE_SPEED (N7:40) |  | format `####`; Min 100 / Max 2400 |
| 14 | Text | 635, 440 | 165 x 40 |  | F4-RETURN |  |

**Notes**

* F4 -> Tech Menu: replace the "F4-RETURN" text with a Goto Screen button.
* START / STOP are the pull roll speed test (`PULL_ROLL_TEST_START` / `PULL_ROLL_TEST_STOP`).
* RESET FAULTS macro just set B3:4/7 again - a Momentary button on `RESET_FAULTS` covers it.

---

## 14. Recipe Name Edit

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | (see notes) | 0, 2 | 800 x 160 | old HMI memory $920 (drop - recipe name edit) |  |  |
| 2 | Rectangle | 0, 180 | 390 x 168 |  |  |  |
| 3 | + button (no PV800 equivalent - see notes) | 402, 184 | 128 x 70 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) | "+" | + by 1, limit 20; had macro - see notes |
| 4 | Text | 30, 188 | 330 x 64 |  | RECIPE NUMBER<br>SELECTOR |  |
| 5 | Numeric Entry (keypad) | 30, 260 | 330 x 72 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) |  | format `##`; Min 1 / Max 20; had macro - see notes |
| 6 | - button (no PV800 equivalent - see notes) | 402, 274 | 128 x 70 | old HMI memory $509 -> RECIPE_NUMBER (N7:55) | "-" | - by 1, limit 1; had macro - see notes |
| 7 | Momentary Push Button | 0, 376 | 318 x 104 | old HMI memory $511.1 (drop - recipe name edit) | "ASSIGN NAME<br>TO SELECTED<br>RECIPE" | 1 while pressed, 0 on release; had macro - see notes |
| 8 | Goto Screen Button | 625, 402 | 175 x 78 |  | "RECIPE<br>SCREEN" | Go to: **Recipe** |

**Notes**

* This screen only existed to rename recipes held in HMI memory. If you use the fixed-name approach on the Recipe screen, **drop this screen**.

---

## 15. Input Display

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Rectangle | 0, 0 | 290 x 56 |  |  |  |
| 2 | Rectangle | 422, 0 | 290 x 56 |  |  |  |
| 3 | Multistate Indicator | 290, 2 | 85 x 52 | IN_00_PULSE_TRAIN (I:0/0) | 0: "OFF"; 1: "ON" |  |
| 4 | Multistate Indicator | 712, 2 | 85 x 52 | IN_07_MCR_SIGNAL (I:0/7) | 0: "OFF"; 1: "ON" |  |
| 5 | Text | 12, 4 | 270 x 48 |  | PULSE TRAIN |  |
| 6 | Text | 435, 4 | 270 x 48 |  | MCR SIGNAL |  |
| 7 | Rectangle | 0, 52 | 290 x 56 |  |  |  |
| 8 | Rectangle | 422, 52 | 290 x 56 |  |  |  |
| 9 | Multistate Indicator | 290, 54 | 85 x 52 | IN_01_LABEL_DETECT (I:0/1) | 0: "OFF"; 1: "ON" |  |
| 10 | Multistate Indicator | 712, 54 | 85 x 52 | IN_08_EXTERNAL_RUN (I:0/8) | 0: "OFF"; 1: "ON" |  |
| 11 | Text | 12, 56 | 270 x 48 |  | LABEL DETECT |  |
| 12 | Text | 435, 56 | 270 x 48 |  | EXTERNAL RUN |  |
| 13 | Rectangle | 0, 104 | 290 x 56 |  |  |  |
| 14 | Rectangle | 422, 104 | 290 x 56 |  |  |  |
| 15 | Multistate Indicator | 290, 106 | 85 x 52 | IN_02_PRODUCT_DETECT (I:0/2) | 0: "OFF"; 1: "ON" |  |
| 16 | Multistate Indicator | 712, 106 | 85 x 52 | IN_09_INPUT_9 (I:0/9) | 0: "OFF"; 1: "ON" |  |
| 17 | Text | 12, 108 | 270 x 48 |  | PRODUCT DETECT |  |
| 18 | Text | 435, 108 | 270 x 48 |  | INPUT 9 |  |
| 19 | Rectangle | 0, 156 | 290 x 56 |  |  |  |
| 20 | Rectangle | 422, 156 | 290 x 56 |  |  |  |
| 21 | Multistate Indicator | 290, 158 | 85 x 52 | IN_03_INPUT_3 (I:0/3) | 0: "OFF"; 1: "ON" |  |
| 22 | Multistate Indicator | 712, 158 | 85 x 52 | IN_10_INPUT_10 (I:0/10) | 0: "OFF"; 1: "ON" |  |
| 23 | Text | 12, 160 | 270 x 48 |  | INPUT 3 |  |
| 24 | Text | 435, 160 | 270 x 48 |  | INPUT 10 |  |
| 25 | Rectangle | 0, 208 | 290 x 56 |  |  |  |
| 26 | Rectangle | 422, 208 | 290 x 56 |  |  |  |
| 27 | Multistate Indicator | 290, 210 | 85 x 52 | IN_04_PULL_ROLL_JAM (I:0/4) | 0: "OFF"; 1: "ON" |  |
| 28 | Multistate Indicator | 712, 210 | 85 x 52 | IN_11_INPUT_11 (I:0/11) | 0: "OFF"; 1: "ON" |  |
| 29 | Text | 12, 212 | 270 x 48 |  | PULL ROLL JAM |  |
| 30 | Text | 435, 212 | 270 x 48 |  | INPUT 11 |  |
| 31 | Rectangle | 0, 260 | 290 x 56 |  |  |  |
| 32 | Rectangle | 422, 260 | 290 x 56 |  |  |  |
| 33 | Multistate Indicator | 290, 262 | 85 x 52 | IN_05_PULL_ROLL_GUARD (I:0/5) | 0: "OFF"; 1: "ON" |  |
| 34 | Multistate Indicator | 712, 262 | 85 x 52 | IN_12_INPUT_12 (I:0/12) | 0: "OFF"; 1: "ON" |  |
| 35 | Text | 12, 264 | 270 x 48 |  | PULL ROLL GUARD |  |
| 36 | Text | 435, 264 | 270 x 48 |  | INPUT 12 |  |
| 37 | Rectangle | 0, 312 | 290 x 56 |  |  |  |
| 38 | Rectangle | 422, 312 | 290 x 56 |  |  |  |
| 39 | Multistate Indicator | 290, 314 | 85 x 52 | IN_06_LOW_LEVEL (I:0/6) | 0: "OFF"; 1: "ON" |  |
| 40 | Multistate Indicator | 712, 314 | 85 x 52 | IN_13_INPUT_13 (I:0/13) | 0: "OFF"; 1: "ON" |  |
| 41 | Text | 12, 316 | 270 x 48 |  | LOW LEVEL |  |
| 42 | Text | 435, 316 | 270 x 48 |  | INPUT 13 |  |
| 43 | Goto Screen Button | 432, 402 | 175 x 78 |  | "OUTPUT<br>DISPLAY" | Go to: **Output Display** |
| 44 | Goto Screen Button | 625, 402 | 175 x 78 |  | "TECH<br>MENU" | Go to: **Tech Menu** |
| 45 | Text | 0, 434 | 392 x 46 |  | PLC INPUTS |  |

**Notes**

* Straight copy: 14 Multistate Indicators (OFF/ON) on I:0/0 to I:0/13, each with its label. Adding color (for example grey OFF / green ON) makes these easier to read than the original monochrome panel.
* The OUTPUT DISPLAY button pointed at "Screen_16" = **Output Display**.

---

## 16. Output Display

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Rectangle | 0, 0 | 290 x 56 |  |  |  |
| 2 | Rectangle | 422, 0 | 290 x 56 |  |  |  |
| 3 | Multistate Indicator | 290, 2 | 85 x 52 | OUT_00_ACCY_MOTOR (O:0/0) | 0: "OFF"; 1: "ON" |  |
| 4 | Multistate Indicator | 712, 2 | 85 x 52 | OUT_05_OUTPUT_5 (O:0/5) | 0: "OFF"; 1: "ON" |  |
| 5 | Text | 12, 4 | 270 x 48 |  | ACCY. MOTOR |  |
| 6 | Text | 435, 4 | 270 x 48 |  | OUTPUT 5 |  |
| 7 | Rectangle | 0, 52 | 290 x 56 |  |  |  |
| 8 | Rectangle | 422, 52 | 290 x 56 |  |  |  |
| 9 | Multistate Indicator | 290, 54 | 85 x 52 | OUT_01_OUTPUT_1 (O:0/1) | 0: "OFF"; 1: "ON" |  |
| 10 | Multistate Indicator | 712, 54 | 85 x 52 | OUT_06_HEAD_DIRECTION (O:0/6) | 0: "OFF"; 1: "ON" |  |
| 11 | Text | 12, 56 | 270 x 48 |  | OUTPUT 1 |  |
| 12 | Text | 435, 56 | 270 x 48 |  | HEAD DIRECTION |  |
| 13 | Rectangle | 0, 104 | 290 x 56 |  |  |  |
| 14 | Rectangle | 422, 104 | 290 x 56 |  |  |  |
| 15 | Multistate Indicator | 290, 106 | 85 x 52 | OUT_02_PULSE_TRAIN_OUT (O:0/2) | 0: "OFF"; 1: "ON" |  |
| 16 | Multistate Indicator | 712, 106 | 85 x 52 | OUT_07_OUTPUT_7 (O:0/7) | 0: "OFF"; 1: "ON" |  |
| 17 | Text | 12, 108 | 270 x 48 |  | PULSE TRAIN OUT |  |
| 18 | Text | 435, 108 | 270 x 48 |  | OUTPUT 7 |  |
| 19 | Rectangle | 0, 156 | 290 x 56 |  |  |  |
| 20 | Rectangle | 422, 156 | 290 x 56 |  |  |  |
| 21 | Multistate Indicator | 290, 158 | 85 x 52 | OUT_03_OUTPUT_3 (O:0/3) | 0: "OFF"; 1: "ON" |  |
| 22 | Multistate Indicator | 712, 158 | 85 x 52 | OUT_08_OUTPUT_8 (O:0/8) | 0: "OFF"; 1: "ON" |  |
| 23 | Text | 12, 160 | 270 x 48 |  | OUTPUT 3 |  |
| 24 | Text | 435, 160 | 270 x 48 |  | OUTPUT 8 |  |
| 25 | Rectangle | 0, 208 | 290 x 56 |  |  |  |
| 26 | Rectangle | 422, 208 | 290 x 56 |  |  |  |
| 27 | Multistate Indicator | 290, 210 | 85 x 52 | OUT_04_OUTPUT_4 (O:0/4) | 0: "OFF"; 1: "ON" |  |
| 28 | Multistate Indicator | 712, 210 | 85 x 52 | OUT_09_OUTPUT_9 (O:0/9) | 0: "OFF"; 1: "ON" |  |
| 29 | Text | 12, 212 | 270 x 48 |  | OUTPUT 4 |  |
| 30 | Text | 435, 212 | 270 x 48 |  | OUTPUT 9 |  |
| 31 | Goto Screen Button | 432, 402 | 175 x 78 |  | "INPUT<br>DISPLAY" | Go to: **Input Display** |
| 32 | Goto Screen Button | 625, 402 | 175 x 78 |  | "TECH<br>MENU" | Go to: **Tech Menu** |
| 33 | Text | 0, 434 | 392 x 46 |  | PLC OUTPUTS |  |

**Notes**

* Straight copy: 10 Multistate Indicators (OFF/ON) on O:0/0 to O:0/9.

---

## 17. Gate Control

| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |
|---|---|---|---|---|---|---|
| 1 | Text | 0, 0 | 595 x 46 |  | FLOW CONTROL SETUP |  |
| 2 | Rectangle | 0, 56 | 390 x 250 |  |  |  |
| 3 | Rectangle | 410, 56 | 390 x 250 |  |  |  |
| 4 | Text | 30, 64 | 330 x 146 |  | DOWNTREAM<br>FLOW CONTROL<br>STOP DELAY<br>(SECONDS) |  |
| 5 | Text | 440, 64 | 330 x 146 |  | DOWNTREAM<br>FLOW CONTROL<br>START DELAY<br>(SECONDS) |  |
| 6 | Numeric Entry (keypad) | 30, 220 | 330 x 72 | FLOW_STOP_DELAY (N7:6) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0.001 / Max 9.999 (raw 1-9999) |
| 7 | Numeric Entry (keypad) | 440, 220 | 330 x 72 | FLOW_START_DELAY (N7:7) |  | format `#.###`; 3 decimal places (tag holds value x1000); Min 0.001 / Max 9.999 (raw 1-9999) |
| 8 | Goto Screen Button | 625, 402 | 175 x 78 |  | "SYSTEM<br>SETUP" | Go to: **System Setup Menu** |

**Notes**

* Both delays are x1000 integers (3 decimal places).
* **Check N7:6:** the old HMI's tag list names it "BACK BELT SPEED", but this screen uses it as the flow control STOP delay. Confirm against the PLC program which is right.

