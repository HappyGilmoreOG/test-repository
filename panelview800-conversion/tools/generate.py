"""Generate the PanelView 800 conversion package from a Delta/Eaton HMiSoft .dop file.

Usage:  python3 generate.py <project.dop> <output_dir>

Writes:
  tags/PV800_External_Tags.csv   tags to import into Connected Components Workbench
  tags/PV800_Alarms.csv          alarm messages and trigger tags
  images/*.png                   pictures embedded in the original project
  REBUILD_GUIDE.md               screen-by-screen rebuild guide for the 7" (800x480) panel
"""
import csv, io, json, os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract import build  # noqa: E402
import mockup  # noqa: E402

# Original panel is 320x240; the 7" PanelView 800 (2711R-T7T) is 800x480.
SX, SY = 2.5, 2.0
CONTROLLER = 'PLC-1'

# ---------------------------------------------------------------------------
# Tag list. Address -> (PV800 tag name, data type, description).
# Names come from the original HMI tag table where one existed; the rest were
# named from how each address is used on the screens and in the macros.
# ---------------------------------------------------------------------------
TAGS = [
    # Bits (B3)
    ('B3:0/4',  'LOW_LABEL_SUPPLY',        'Boolean', 'Low label supply status (Main Menu indicator)'),
    ('B3:0/6',  'RECIPE_LOAD_REQ',         'Boolean', 'Load recipe request (Recipe screen LOAD RECIPE)'),
    ('B3:0/7',  'RECIPE_SAVE_REQ',         'Boolean', 'Save recipe request (Recipe screen SAVE RECIPE)'),
    ('B3:1/0',  'LBLR1_ENABLE',            'Boolean', 'Labeler enable: 0=DISABLED, 1=ENABLED'),
    ('B3:1/1',  'BACK_BELT_ENABLE',        'Boolean', 'Back belt enable: 0=DISABLED, 1=ENABLED'),
    ('B3:1/14', 'RESET_USER_LEVEL',        'Boolean', 'Set by old HMI when leaving System Setup / Countdown Counter (resets user level)'),
    ('B3:2/0',  'HMI_START_VFD_ONLY',      'Boolean', 'From old HMI tag list - not used on any screen'),
    ('B3:2/1',  'HMI_START_VFD_AND_LBLR',  'Boolean', 'From old HMI tag list - not used on any screen'),
    ('B3:2/2',  'HMI_STOP_PB',             'Boolean', 'From old HMI tag list - not used on any screen'),
    ('B3:2/3',  'USER_LEVEL_CLEAR',        'Boolean', 'Set by old Main Menu macro when USER_LEVEL (N7:229) = 5'),
    ('B3:2/8',  'FLOW_CONTROL_DISABLE',    'Boolean', 'Flow control: 0=ENABLED, 1=DISABLED (note: ON = disabled)'),
    ('B3:4/0',  'PULL_ROLL_TEST_START',    'Boolean', 'Pull roll speed testing START (Jog Setup)'),
    ('B3:4/1',  'PULL_ROLL_TEST_STOP',     'Boolean', 'Pull roll speed testing STOP (Jog Setup)'),
    ('B3:4/4',  'LBLR1_JOG',               'Boolean', 'DISPENSE LABEL pushbutton (Main Menu and Jog Setup)'),
    ('B3:4/7',  'RESET_FAULTS',            'Boolean', 'RESET FAULTS pushbutton'),
    ('B3:5/0',  'MAINT_COUNTER_RESET',     'Boolean', 'Maintenance counter RESET'),
    ('B3:5/1',  'COUNTDOWN_RESET',         'Boolean', 'Countdown counter RESET'),
    ('B3:5/2',  'COUNTDOWN_ENABLE',        'Boolean', 'Countdown counter: 0=DISABLED, 1=ENABLED'),
    ('B3:6/4',  'HEAD_LEFT_HAND',          'Boolean', 'Head direction: 0=RIGHT HAND, 1=LEFT HAND'),
    ('B3:7/1',  'ALARM_HORN_RESET',        'Boolean', 'RESET ALARM HORN pushbutton'),
    ('B3:7/12', 'MAINT_COUNTER_SHUTDOWN',  'Boolean', 'Maintenance counter fault operation: 0=WARNING, 1=SHUTDOWN'),
    # Counter
    ('C5:5.ACC', 'COUNTDOWN_ACC',          'Int16',   'Countdown counter accumulator - remaining labels to apply'),
    # Integers (N7)
    ('N7:0',   'LBLR1_SPEED',              'Int16',   'Labeler speed, inches/minute (100-2400)'),
    ('N7:1',   'LBLR1_FLAG',               'Int16',   'Label flag, inches x1000 (95-9999 = 0.095-9.999 in)'),
    ('N7:2',   'LBLR1_DELAY',              'Int16',   'Label delay, seconds x1000 (0-9999 = 0.000-9.999 s)'),
    ('N7:3',   'LBLR1_PITCH',              'Int16',   'Label pitch, inches x1000 (375-25000 = 0.375-25.000 in)'),
    ('N7:4',   'LBLR1_ACCEL',              'Int16',   'Label accel, inches x1000 (63-9999)'),
    ('N7:5',   'LBLR1_DECEL',              'Int16',   'Label decel, inches x1000 (63-9999)'),
    ('N7:6',   'FLOW_STOP_DELAY',          'Int16',   'Downstream flow control STOP delay, seconds x1000 (1-9999). Old tag list named this BACK BELT SPEED - verify'),
    ('N7:7',   'FLOW_START_DELAY',         'Int16',   'Downstream flow control START delay, seconds x1000 (1-9999)'),
    ('N7:20',  'LBLR1_STATUS',             'Int16',   'From old HMI tag list - not used on any screen'),
    ('N7:29',  'STEPPER_RESOLUTION',       'Int16',   'Stepper resolution: 0=1600, 1=2000, 2=3200 pulses/rev'),
    ('N7:30',  'BROKEN_WEB_MISSING_LABELS','Int16',   'Broken web setup - missing labels count (0-9999)'),
    ('N7:33',  'LBLR1_ALARM_WORD',         'Int16',   'Labeler alarm word - each bit is one alarm (see PV800_Alarms.csv)'),
    ('N7:40',  'MANUAL_DISPENSE_SPEED',    'Int16',   'Manual label dispense speed, inches/minute (100-2400)'),
    ('N7:55',  'RECIPE_NUMBER',            'Int16',   'Selected recipe number (1-20)'),
    ('N7:100', 'MAINT_PRESET_THOUSANDS',   'Int16',   'Maintenance counter preset, thousands part (preset = N7:100 x 1000 + N7:101)'),
    ('N7:101', 'MAINT_PRESET_UNITS',       'Int16',   'Maintenance counter preset, units part (0-999)'),
    ('N7:102', 'MAINT_COUNT_THOUSANDS',    'Int16',   'Maintenance current label count, thousands part (count = N7:102 x 1000 + N7:103)'),
    ('N7:103', 'MAINT_COUNT_UNITS',        'Int16',   'Maintenance current label count, units part (0-999)'),
    ('N7:110', 'COUNTDOWN_PRESET',         'Int16',   'Countdown counter preset (0-32500)'),
    ('N7:120', 'LIFETIME_MILLIONS',        'Int16',   'Lifetime dispense counter, millions part'),
    ('N7:121', 'LIFETIME_THOUSANDS',       'Int16',   'Lifetime dispense counter, thousands part (0-999)'),
    ('N7:122', 'LIFETIME_UNITS',           'Int16',   'Lifetime dispense counter, units part (0-999)'),
    ('N7:229', 'USER_LEVEL',               'Int16',   'User level shown on Tech Menu'),
]
IO_IN = ['PULSE_TRAIN', 'LABEL_DETECT', 'PRODUCT_DETECT', 'INPUT_3', 'PULL_ROLL_JAM', 'PULL_ROLL_GUARD',
         'LOW_LEVEL', 'MCR_SIGNAL', 'EXTERNAL_RUN', 'INPUT_9', 'INPUT_10', 'INPUT_11', 'INPUT_12', 'INPUT_13']
IO_OUT = ['ACCY_MOTOR', 'OUTPUT_1', 'PULSE_TRAIN_OUT', 'OUTPUT_3', 'OUTPUT_4', 'OUTPUT_5', 'HEAD_DIRECTION',
          'OUTPUT_7', 'OUTPUT_8', 'OUTPUT_9']
for i, n in enumerate(IO_IN):
    TAGS.append(('I:0/%d' % i, 'IN_%02d_%s' % (i, n), 'Boolean', 'PLC input I:0/%d - %s' % (i, n.replace('_', ' '))))
for i, n in enumerate(IO_OUT):
    TAGS.append(('O:0/%d' % i, 'OUT_%02d_%s' % (i, n), 'Boolean', 'PLC output O:0/%d - %s' % (i, n.replace('_', ' '))))

ADDR = {a: n for a, n, _, _ in TAGS}

DELTA_TO_PV = {
    'Momentary Button': 'Momentary Push Button',
    'Maintained Button': 'Maintained Push Button',
    'Multistate Button': 'Multistate Push Button',
    'Increment Button': '+ button (no PV800 equivalent - see notes)',
    'Decrement Button': '- button (no PV800 equivalent - see notes)',
    'Goto Screen Button': 'Goto Screen Button',
    'Indicator Lamp': 'Multistate Indicator',
    'Numeric Display': 'Numeric Display',
    'String Display': '(see notes)',
    'Numeric Entry': 'Numeric Entry (keypad)',
    'String Entry': '(see notes)',
    'Rectangle': 'Rectangle',
    'Static Text': 'Text',
    'Active Alarm List': 'Alarm Table (active alarms)',
    'Alarm History List': 'Alarm Table (history)',
    'Enter Password Button': 'Login Button',
    'Password Table Button': '(see notes - users are set up in CCW)',
}


# Old-HMI internal memory ($...) and what to use on the PanelView instead.
INTERNAL = {
    '$509':   '-> RECIPE_NUMBER (N7:55)',
    '*$510':  '-> recipe names on RECIPE_NUMBER (N7:55)',
    '$1.0':   '-> RECIPE_LOAD_REQ (B3:0/6)',
    '$1.1':   '-> RECIPE_SAVE_REQ (B3:0/7)',
    '$2.0':   '-> LBLR1_ALARM_WORD (N7:33) &gt; 2',
    '$4':     '-> spare N7 word set by PLC (0-3)',
    '$40':    '-> LIFETIME_MILLIONS / _THOUSANDS / _UNITS (N7:120-122)',
    '$10':    '-> MAINT_COUNT_THOUSANDS / _UNITS (N7:102-103)',
    '$20':    '-> MAINT_PRESET_THOUSANDS / _UNITS (N7:100-101)',
    '$920':   '(drop - recipe name edit)',
    '$511.1': '(drop - recipe name edit)',
}


def tagref(var, tagtable):
    if not var or var == 'None':
        return ''
    var = tagtable.get(var, var)  # tag-table name -> address
    if var.startswith('1@'):
        a = var[2:]
        return '%s (%s)' % (ADDR.get(a, '??'), a)
    return 'old HMI memory %s %s' % (var, INTERNAL.get(var, '- see notes'))


def clean(t):
    return ' '.join(t.replace('|', '\\|').split(' ')).strip().replace('\r\n', '<br>')


def settings(e):
    k = e['kind']; out = []
    lvl = e.get('Level', '0')
    if k == 'Numeric Entry' or k == 'Numeric Display':
        dn = int(e.get('DotNum', '0') or 0)
        mask = e['states'][0]['text'] if e['states'] else ''
        if set(mask) <= set('#.') and mask:
            out.append('format `%s`' % mask)
        if dn:
            f = 10 ** dn
            lo = float(e.get('MinValue', '0') or 0); hi = float(e.get('MaxValue', '0') or 0)
            out.append('%d decimal places (tag holds value x%d)' % (dn, f))
            if k == 'Numeric Entry':
                out.append('Min %g / Max %g (raw %d-%d)' % (lo, hi, round(lo * f), round(hi * f)))
        elif k == 'Numeric Entry':
            out.append('Min %s / Max %s' % (e.get('MinValue', '0'), e.get('MaxValue', '0')))
        elif k == 'Numeric Display':
            out.append('%s digits' % e.get('IntNum'))
    if k == 'Goto Screen Button' and e.get('_goto'):
        out.append('Go to: **%s**' % e['_goto'])
    if k == 'Momentary Button':
        out.append('1 while pressed, 0 on release')
    if k == 'Maintained Button':
        out.append('toggles 0/1')
    if k in ('Increment Button', 'Decrement Button'):
        out.append('%s by %s, limit %s' % ('+' if 'Incr' in k else '-', e.get('StepValue'), e.get('LimitValue')))
    if lvl and lvl != '0':
        out.append('**security level %s**' % lvl)
    if e['macros']:
        out.append('had macro - see notes')
    return '; '.join(out)


def states_text(e):
    sts = e['states']
    if e['kind'] in ('Static Text', 'Rectangle'):
        return clean(sts[0]['text']) if sts else ''
    parts = []
    for s in sts:
        bits = []
        if s.get('text'):
            bits.append('"%s"' % clean(s['text']))
        if s.get('picture'):
            bits.append('image %s.png' % s['picture'])
        if s.get('blink') == '1':
            bits.append('flashing')
        if bits:
            parts.append('%s: %s' % (s['v'], ' '.join(bits)))
    if e['kind'] in ('Numeric Entry', 'Numeric Display', 'String Display', 'String Entry', 'Goto Screen Button',
                     'Momentary Button', 'Increment Button', 'Decrement Button', 'Enter Password Button',
                     'Password Table Button'):
        # only one meaningful label
        t = clean(sts[0]['text']) if sts and sts[0]['text'] else ''
        if e['kind'] in ('Numeric Entry', 'Numeric Display', 'String Display', 'String Entry'):
            return ''
        if e['kind'] == 'Momentary Button' and len(sts) > 1 and sts[1]['text'] and sts[1]['text'] != sts[0]['text']:
            return '"%s" (pressed: "%s")' % (t, clean(sts[1]['text']))
        return '"%s"' % t if t else ('(invisible touch area)' if e['kind'] == 'Goto Screen Button' else '')
    return '; '.join(parts)


NOTES = {
 1: """* The whole screen is one invisible **Goto Screen button** (touch anywhere -> Main Menu). On the PanelView, either keep it that way or set **Main Menu as the startup screen** and drop this screen.
* Its macro pre-loaded the 20 default recipe names ("RECIPE 1"..."RECIPE 20") into HMI memory the first time the panel started. Not needed on the PanelView - see the Recipe screen notes.
* The 80x80 rectangle holds the WS Packaging logo -> use `images/HMI001.png`.""",
 2: """* **Function keys -> on-screen buttons.** The old panel's F1-F4 keys did: F1 -> Recipe, F2 -> Alarm Screen, F3 -> Threading, F4 -> System Setup Menu (**security level 6**). The 7" PanelView is touch-only, so replace the four "F1-RECIPES / F2-ALARMS / F3- WEB THREADING / F4-MAINTENANCE" text labels (top right) with four Goto Screen buttons. With the extra width there's room for them along the top right.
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
* **User level reset.** The old cycle macro set `USER_LEVEL_CLEAR (B3:2/3)` whenever `USER_LEVEL (N7:229) = 5`. If the PLC relies on that, add it to the PLC logic (`EQU N7:229 5 -> OTE B3:2/3`).""",
 3: """* `Active Alarm List` -> PanelView **Alarm Table** showing active alarms. Alarms are set up from `tags/PV800_Alarms.csv`.
* The old screen macro copied N7:33 into HMI memory so the alarm system could read it. **Not needed:** the PanelView alarms point straight at the PLC bits.
* RESET FAULTS: the old macro also set B3:4/7. A Momentary Push Button on `RESET_FAULTS` does the same.""",
 4: """* `Alarm History List` -> PanelView **Alarm Table** showing alarm history (with time stamps).
* The cycle macro (copy N7:33) is not needed - see Alarm Screen.""",
 5: """**This screen needs the most rework.** The old HMI did the recipe-name handling itself with macros and internal memory, which the PanelView can't do.

* **Recipe number:** put a Numeric Entry directly on `RECIPE_NUMBER (N7:55)`, min 1 max 20. The old screen edited an HMI register and a macro copied it into N7:55. Writing straight to N7:55 gives the same result.
* **+ / - buttons:** the PanelView 800 has no increment/decrement button. Either drop them (the keypad entry is enough), or add two Momentary buttons on spare B3 bits with PLC logic that adds/subtracts 1 within 1-20.
* **Recipe name display (string display, full width):** the old panel showed the name of the selected recipe from HMI memory. Easiest replacement: a **Multistate Indicator on `RECIPE_NUMBER`** with 20 states, each state's text = that recipe's name.
  - **Get the real names from the running panel first.** The names the operators typed in are stored in the old panel's memory, not in this .dop file. The file only has the defaults "RECIPE 1"..."RECIPE 20". Write the current names down before the old panel is removed.
  - With this approach, renaming a recipe means editing the PanelView project in CCW. If operators really need to rename on the panel, the names would have to move into the PLC (a string file, which only some MicroLogix models have). Ask me if you want to go that route.
* **SAVE RECIPE** (security level 6) and **LOAD RECIPE**: Momentary Push Buttons on `RECIPE_SAVE_REQ (B3:0/7)` / `RECIPE_LOAD_REQ (B3:0/6)`. The PLC does the recipe work, so these carry over directly. The PanelView sets security per screen rather than per button. To keep SAVE protected, put it on its own protected screen or accept it being unprotected.
* **RECIPE NAME EDIT** button (level 6): drop it if you use the fixed-name approach above.""",
 6: """* All the menu buttons except MAIN MENU were **security level 6**. On the PanelView, protect the destination screens (Maintenance Counter, Tech Menu, Labeler Motion, Flow Gate Setup).
* The MAIN MENU button's macro set `RESET_USER_LEVEL (B3:1/14)` on the way out. To keep it, make MAIN MENU a Momentary button on B3:1/14 *and* a Goto (or place a Goto button over a momentary). Better still, check what the PLC does with B3:1/14. It may only matter to the old HMI's password system.""",
 7: """* **ENTER PASSWORD** -> PanelView **Login** button. **EDIT PASSWORD TABLE** -> no on-screen equivalent; users and passwords are set up in CCW (and can be managed on the terminal). Re-create the old levels as PanelView users/roles. Level 5 was used for Labeler Settings and level 6 for everything in System Setup.
* **USER LEVEL** display reads `USER_LEVEL (N7:229)`. Check where the PLC gets this value. If the old HMI wrote it (through its status block at N7:220), it will no longer update.
* **DISPENSE COUNTER (LIFETIME):** the old macro calculated `N7:120 x 1,000,000 + N7:121 x 1,000 + N7:122` to show one 10-digit number. The PanelView can't do math, so place **three Numeric Displays side by side**: `LIFETIME_MILLIONS` (4 digits), `LIFETIME_THOUSANDS` (3 digits, leading zeros on) and `LIFETIME_UNITS` (3 digits, leading zeros on). Optionally add commas between them as text.
* **Function keys:** F1 -> Jog Screen, F2 -> Input Display. Replace the "F1- JOG SETUP" and "F2- I/O DISPLAY" text with two Goto Screen buttons.
* **FLOW CONTROL** button: state 0 shows "ENABLED", state 1 shows "DISABLED" (bit ON = disabled). Keep the texts that way round.""",
 8: """* All four settings are integers in the PLC with an implied decimal point (e.g. 95 in N7:1 = 0.095 in). In CCW set the Numeric Entry to **3 decimal places** so the raw integer is shown with the point. Check one value against the old panel to confirm the scaling. Min/max are given both ways in the table.
* Reached from the hidden button on the Main Menu head graphic (security level 5) - protect this screen.""",
 9: """* ACCEL and DECEL entries were each **security level 6**. Protect the screen (it's only reachable from System Setup, which is already level 6).
* Values are x1000 integers like Labeler Settings - 3 decimal places.""",
 10: """* **Current label count:** the macro combined `N7:102 x 1000 + N7:103`. Use **two Numeric Displays side by side**: `MAINT_COUNT_THOUSANDS` (4 digits) and `MAINT_COUNT_UNITS` (3 digits, leading zeros on).
* **Counter preset entry (level 6):** the old panel took one 7-digit number and a macro split it into thousands (N7:100) and units (N7:101). On the PanelView use **two Numeric Entries**: "Preset x1000" on `MAINT_PRESET_THOUSANDS` (0-9999) and "Preset units" on `MAINT_PRESET_UNITS` (0-999). Alternatively, add PLC logic to split a single 32-bit value.
* RESET COUNTER was security level 6.""",
 11: """* REMAINING LABELS reads the counter accumulator `C5:5.ACC` directly.
* The MAIN MENU button set `RESET_USER_LEVEL (B3:1/14)` on the way out - same note as System Setup Menu.""",
 12: """* Two Multistate Indicators on `HEAD_LEFT_HAND (B3:6/4)` showing pictures: the threading diagram (0 -> HMI007.png, 1 -> HMI008.png) and the peel edge detail (0 -> HMI009.png, 1 -> HMI010.png).
* F4 -> Main Menu: replace the "F4-RETURN" text with a Goto Screen button.""",
 13: """* F4 -> Tech Menu: replace the "F4-RETURN" text with a Goto Screen button.
* START / STOP are the pull roll speed test (`PULL_ROLL_TEST_START` / `PULL_ROLL_TEST_STOP`).
* RESET FAULTS macro just set B3:4/7 again - a Momentary button on `RESET_FAULTS` covers it.""",
 14: """* This screen only existed to rename recipes held in HMI memory. If you use the fixed-name approach on the Recipe screen, **drop this screen**.""",
 15: """* Straight copy: 14 Multistate Indicators (OFF/ON) on I:0/0 to I:0/13, each with its label. Adding color (for example grey OFF / green ON) makes these easier to read than the original monochrome panel.
* The OUTPUT DISPLAY button pointed at "Screen_16" = **Output Display**.""",
 16: """* Straight copy: 10 Multistate Indicators (OFF/ON) on O:0/0 to O:0/9.""",
 17: """* Both delays are x1000 integers (3 decimal places).
* **Check N7:6:** the old HMI's tag list names it "BACK BELT SPEED", but this screen uses it as the flow control STOP delay. Confirm against the PLC program which is right.""",
}


def main():
    src, outdir = sys.argv[1], sys.argv[2]
    o = build(src)
    tagtable = {t['name']: t['addr'] for t in o['tags']}
    scr_by_id = {s['id']: s['name'] for s in o['screens']}

    # sanity: every PLC address in the project must be in the tag list
    used = set()
    blob = json.dumps(o)
    for a in re.findall(r'1@([A-Z][0-9]*:[0-9]+(?:[./][0-9A-Z]+)?)', blob):
        used.add(a)
    ignore = {'N7:210', 'N7:220'}  # old HMI control/status blocks - handled in notes
    missing = sorted(a for a in used - ignore if a not in ADDR)
    if missing:
        sys.exit('addresses missing from TAGS: %s' % missing)

    os.makedirs(os.path.join(outdir, 'tags'), exist_ok=True)
    os.makedirs(os.path.join(outdir, 'images'), exist_ok=True)
    os.makedirs(os.path.join(outdir, 'mockups'), exist_ok=True)

    # --- tags
    with open(os.path.join(outdir, 'tags', 'PV800_External_Tags.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['Name', 'Data Type', 'Address', 'Controller', 'Description'])
        for a, n, t, d in TAGS:
            w.writerow([n, t, a, CONTROLLER, d])
        for b in range(16):
            w.writerow(['ALM_%02d' % (b + 1), 'Boolean', 'N7:33/%d' % b, CONTROLLER,
                        'Alarm %d trigger - bit %d of LBLR1_ALARM_WORD' % (b + 1, b)])

    # --- alarms
    with open(os.path.join(outdir, 'tags', 'PV800_Alarms.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['Alarm', 'Trigger Tag', 'PLC Address', 'Trigger When', 'Message'])
        for al in o['alarms']:
            b = al['n'] - 1
            w.writerow([al['n'], 'ALM_%02d' % al['n'], 'N7:33/%d' % b, 'ON' if al['on'] == '1' else 'OFF', al['msg']])

    # --- images
    try:
        from PIL import Image
    except ImportError:
        Image = None
    import gzip
    raw = gzip.open(src).read(); d = bytes(x ^ 0xEA for x in raw)
    i = d.find(b'[Picture]\r\nSize=') + len(b'[Picture]\r\nSize=')
    j = d.find(b'\r\n', i); p = j + 2; end = p + int(d[i:j]); n = 0
    while p < end:
        hs, wd, ht, pl, bpp, comp, si = struct.unpack('<IiiHHII', d[p:p + 24])
        cu = struct.unpack('<I', d[p + 32:p + 36])[0]
        pal = (cu or (1 << bpp)) * 4 if bpp <= 8 else 0
        pix = si or ((wd * bpp + 31) // 32) * 4 * abs(ht)
        dib = d[p:p + 40 + pal + pix]; n += 1
        bmp = b'BM' + struct.pack('<IHHI', 14 + len(dib), 0, 0, 54 + pal) + dib
        name = os.path.join(outdir, 'images', 'HMI%03d' % n)
        if Image:
            Image.open(io.BytesIO(bmp)).save(name + '.png')
        else:
            open(name + '.bmp', 'wb').write(bmp)
        p += 40 + pal + pix

    # --- guide
    L = []
    app = o['app']
    L.append('# Screen-by-Screen Rebuild Guide - PanelView 800, 7" (800x480)\n')
    L.append('Generated from `%s` (%s, %s, 320x240).\n' % (
        os.path.basename(src), app.get('PanelName'), 'HMiSoft/DOPSoft ' + app.get('Version', '')))
    L.append('''## How to read this

* **Positions and sizes are already scaled to 800x480.** The old 320x240 layout is stretched 2.5x across and 2x down to fill the 7" screen. Buttons get wider, which suits touch. If you'd rather keep the original proportions, use 2x both ways and center it (80 px margin left and right).
* **Font sizes:** roughly double the original (the old panel mostly used 10-14 pt; use about 20-28 pt).
* **Tag** column: `PV800 tag name (PLC address)`. Every tag is in `tags/PV800_External_Tags.csv`.
* **Indicator states** are listed as `value: "text"`. The original panel was monochrome (grey shades only), so you're free to add color.
* **Mockups:** each screen starts with a drawing of the proposed 800x480 layout. The blue numbered markers match the `#` column of that screen's table. Grey dashed boxes are things to drop or that are optional, blue dashed boxes are invisible touch areas, and counters the PanelView can't combine are drawn as split fields.
* Objects are listed top-to-bottom, left-to-right. Plain frame rectangles appear in the mockups but aren't listed, and empty spacer text objects from the original are left out.
* Anything the PanelView can't do the same way (macros, HMI internal memory, function keys, per-button security) is flagged under **Notes** for that screen.

## Screen list

| # | Screen | Reached from | Security |
|---|---|---|---|
''')
    reach = {}
    for s in o['screens']:
        for e in s['elements']:
            if e['kind'] == 'Goto Screen Button':
                tgt = scr_by_id.get(int(e.get('GoToScreenID', 0)), e.get('GoToScreenName'))
                e['_goto'] = tgt
                reach.setdefault(tgt, set()).add((s['name'], e.get('Level', '0')))
        for k in s.get('fkeys', []):
            tgt = scr_by_id.get(int(k.get('GoToScreenID', 0)), k.get('GoToScreenName'))
            reach.setdefault(tgt, set()).add((s['name'] + ' (F%d key)' % (int(k['KeyID']) + 1), k.get('Level', '0')))
    for s in o['screens']:
        r = reach.get(s['name'], set())
        sec = sorted({lv for _, lv in r if lv != '0'})
        L.append('| %d | %s | %s | %s |\n' % (s['id'], s['name'], ', '.join(sorted(x for x, _ in r)) or '(startup screen)',
                                             ('level ' + '/'.join(sec)) if sec else '-'))
    L.append('''
## Things that apply to every screen

1. **Communication.** The old panel talked DF1 serial to the MicroLogix at 19200 baud, 8 data bits, no parity, 1 stop bit, PLC station 1. Set the PanelView 800 controller to the Allen-Bradley DF1 / MicroLogix driver with the same settings. Check that your MicroLogix model and the PanelView firmware support each other in CCW's controller list.
2. **No macros.** The PanelView 800 has no scripting. Each macro was either redundant (copying a value the PanelView can read directly), replaced by a different object setup, or needs a small PLC rung. Each case is listed in that screen's notes.
3. **Function keys.** The old HMI04 used physical F1-F4 keys on four screens (Main Menu, Tech Menu, Threading, Jog Screen). The 7" PanelView is touch-only, so each becomes an on-screen Goto Screen button.
4. **Security.** The old panel had user levels on individual buttons (level 5 and 6). The PanelView 800 sets security per screen, so protect the screen a button leads to. Where the protected thing was a button on an otherwise open screen (SAVE RECIPE, maintenance counter RESET and preset entry), the notes say what to do.
5. **Old HMI control and status blocks.** The old panel was set up to read a control block at **N7:210-N7:217** (lets the PLC change screens, etc.) and to write a status block at **N7:220**. The PanelView doesn't use these. **Search the PLC program for N7:210-N7:229.** Any logic that changes screens or reads the panel's status through them will need rework. N7:229 (USER LEVEL) is shown on the Tech Menu and is probably part of this.
6. **Alarms.** The 16 alarms are bits 0-15 of `LBLR1_ALARM_WORD (N7:33)`. The tag file has one Boolean tag per bit (`ALM_01`...`ALM_16` = `N7:33/0`...`N7:33/15`), and `PV800_Alarms.csv` lists the message for each. In CCW create one digital alarm per row. The old panel checked alarms every 3 seconds and kept 10 history records.
7. **Images** are in `images/`, named as in the original project (HMI001-HMI010).

''')
    for s in o['screens']:
        L.append('---\n\n## %d. %s\n\n' % (s['id'], s['name']))
        if s.get('fkeys'):
            L.append('**Function keys on the old panel:** ' + ', '.join(
                'F%d -> %s%s' % (int(k['KeyID']) + 1, scr_by_id.get(int(k['GoToScreenID']), k['GoToScreenName']),
                                 ' (level %s)' % k['Level'] if k.get('Level', '0') != '0' else '')
                for k in s['fkeys']) + '\n\n')
        # plain frame rectangles are drawn in the mockup but not listed; empty spacer texts are left out
        els = [e for e in s['elements']
               if not (e['kind'] == 'Static Text' and not (e['states'] and e['states'][0]['text']))
               and not (e['kind'] == 'Rectangle' and not any(st.get('picture') for st in e['states']))]
        els.sort(key=lambda e: (int(e['Y']), int(e['X'])))
        fk = {int(k['KeyID']) + 1: (scr_by_id.get(int(k['GoToScreenID']), k['GoToScreenName']), k.get('Level', '0'))
              for k in s.get('fkeys', [])}
        mock = 'mockups/%02d_%s.png' % (s['id'], re.sub(r'\W+', '_', s['name']).strip('_'))
        mockup.draw(s, els, os.path.join(outdir, 'images'), os.path.join(outdir, mock), scr_by_id,
                    banner='SCREEN NOT NEEDED - see notes' if s['name'] == 'Recipe Name Edit' else None)
        L.append('![Screen %d mockup](%s)\n\n' % (s['id'], mock))
        L.append('| # | PV800 object | X, Y | W x H | Tag | Text / states | Settings |\n|---|---|---|---|---|---|---|\n')
        for i, e in enumerate(els, 1):
            x, y = round(int(e['X']) * SX), round(int(e['Y']) * SY)
            wd, ht = round(int(e['Width']) * SX), round(int(e['Height']) * SY)
            tag = tagref(e.get('WriteVar') if e.get('WriteVar') not in (None, 'None') else e.get('ReadVar'), tagtable)
            kind = DELTA_TO_PV[e['kind']]
            text, sets = states_text(e), settings(e)
            if e['kind'] == 'Rectangle' and any(st.get('picture') for st in e['states']):
                kind = 'Image'
            m = mockup.FKEY.match(text.replace('<br>', ' ').strip()) if e['kind'] == 'Static Text' else None
            if m and int(m.group(1)) in fk:
                tgt, lv = fk[int(m.group(1))]
                kind = 'Goto Screen Button (replaces F%s key)' % m.group(1)
                text = '"%s"' % m.group(2).strip()
                sets = 'Go to: **%s**%s' % (tgt, '; **security level %s**' % lv if lv != '0' else '')
            L.append('| %d | %s | %d, %d | %d x %d | %s | %s | %s |\n' % (i, kind, x, y, wd, ht, tag, text, sets))
        L.append('\n**Notes**\n\n' + NOTES.get(s['id'], '* Straight copy - no special handling.') + '\n\n')
    open(os.path.join(outdir, 'REBUILD_GUIDE.md'), 'w').write(''.join(L))
    print('tags: %d + 16 alarm bits, alarms: %d, images: %d, screens: %d' % (len(TAGS), len(o['alarms']), n, len(o['screens'])))


if __name__ == '__main__':
    main()
