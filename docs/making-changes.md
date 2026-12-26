# Making changes

Most day-to-day changes need **no code at all**. They're done in the browser by an admin:

| I want to… | Where |
|---|---|
| Add or remove a machine, PLC or line | **Setup** page |
| Change tag names, ideal speed, fault-code reasons | **Setup** › the machine |
| Add a temperature, level or other value to watch and record | **Setup** › the machine › "Process values" |
| Change shifts | **Setup** › Shifts |
| Keep history longer or shorter | **Setup** › History retention |
| Connect a plant to corporate | **Setup** › Corporate link |
| Add users or reset passwords | **Admin** › Users |
| See who changed what | **Admin** › Audit log |

The rest of this page is for changing how the app itself behaves. Every code file begins with a
plain-English explanation of what it does and a "Common changes" list. Start there.

## Before you change code

1. **Work on a copy.** Use Git, or copy the whole folder first.
2. **Edit with a code editor.** Visual Studio Code (free) is a good choice; open the project folder in it.
3. **Run the tests after a change**, from the project folder with the virtual environment active:
   ```bash
   pip install -e .[dev]
   ```
   ```bash
   pytest
   ```
   All tests should pass. If one fails, its name and message say what broke.
4. **Restart the app** to pick up Python changes: Stop, then Start in the control panel. For changes
   to web pages (`.html`, `.css`, `.js`), refreshing the browser is enough (Ctrl+F5) when the app was
   installed with `pip install -e .`.

`pip install -e .` installs in "editable" mode: the app runs straight from your project folder, so
edits take effect without reinstalling.

## Where things are

```
plantmon/
  config.py          what the settings file may contain, and its rules
  collector.py       reads PLCs; decides running/down; counts parts; records history
  oee.py             the OEE formulas
  reports.py         the numbers behind dashboards and reports
  plant_app.py       the plant web server: every page and /api/ address
  corporate_app.py   the corporate web server
  auth.py            users, roles, sign-in
  db.py              the database tables
  launcher.py        the desktop control panel window
  pwa.py             installable-app support (app name, icons, offline page)
  drivers/ab.py      Allen-Bradley communication (read-only)
  web/plant/*.html   plant pages (Floor, Machine, Reports, History, Setup, Admin)
  web/corporate/     corporate pages
  web/static/        shared look (app.css), helpers (common.js), charts (charts.js)
```

## Recipes

### Change colors or the font
`plantmon/web/static/app.css`: the guide at the top lists each color setting.

### Change the app icon
Edit the colors or shapes in `tools/make_icons.py`, then run `python tools/make_icons.py`. This
rewrites the browser, installable-app and Windows icons.

### Change how often a page refreshes
- Floor view: `REFRESH_SECONDS` near the top of the script in `web/plant/index.html`.
- Machine page: `LIVE_SECONDS` and `CHART_SECONDS` in `web/plant/equipment.html`.

### Count planned stops as downtime (or change any OEE rule)
`plantmon/oee.py`. The header explains each formula and lists the one-line edits for the common
variations.

### Change what counts as "running" or "down"
`plantmon/collector.py`, function `_state_from`. The rules are checked top to bottom, and each one
is commented.

Example: a machine starved by an empty infeed (fault code 4) should count as a planned stop rather
than downtime. Add this just before the last line of `_state_from`:

```python
        # Starved (fault 4) is not this machine's fault: treat as a planned stop.
        if self.eq.signals.fault_code and v.get(self.eq.signals.fault_code) == 4 and not v.get(self.eq.signals.running):
            return PLANNED
```

### Add a new setting to machines
1. `plantmon/config.py`, class `Equipment`, add a line:
   ```python
   target_oee: float = 0.85  # goal shown on the machine page
   ```
2. Show it on the Setup page: in `web/plant/setup.html`, function `showMachine`, add next to the
   other `field(...)` lines:
   ```js
   field("Target OEE (0-1)", e, "target_oee", { type: "number", step: "0.01" }),
   ```
3. Use it. For example, return it in `/api/plant` (in `plant_app.py`, function `plant`, add
   `"target_oee": e.target_oee` next to `"ideal_rate"`), then show it in `equipment.html`.

### Add a column to the production report
1. `plantmon/reports.py`, function `production`: add the value to the dict built at the end, e.g.
   `"units_per_hour": round(a["good"] / (a["run_seconds"] / 3600), 1) if a["run_seconds"] else None,`
2. `web/plant/reports.html`, function `runProduction`: add
   `{ label: "Units/h", key: "units_per_hour", num: true },` to the `table([...])` list.
3. For the CSV download, add `"units_per_hour"` to the column list in `plant_app.py` (`rep_production`).

### Add a page
1. Copy an existing page in `web/plant/`, for example `history.html` to `mypage.html`.
2. In `plant_app.py`, add `"mypage"` to the list in `for page in (...)`.
3. In `web/static/common.js`, add `{ href: "/mypage", label: "My page" }` to `PLANT_LINKS`.

### Let supervisors do something only admins can do
In `plant_app.py`, find that address (e.g. `@app.put("/api/admin/config/form")`). Change
`user: dict = admin` to `user: dict = viewer`, and add the check as the first line of the function:
```python
        if user["role"] not in ("supervisor", "admin"):
            raise HTTPException(403, "Supervisors and admins only")
```

## Building the Windows installer

GitHub builds it automatically (see the README). To build it on your own Windows PC, install
Python 3.12 and [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run these from the project
folder:

```powershell
pip install . pyinstaller
```
```powershell
pyinstaller --noconfirm packaging/windows/plantmon.spec
```
```powershell
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /DAppVersion=0.1.0 packaging\windows\installer.iss
```

The installer appears in `dist\installer\`. What it installs, and its shortcut and firewall options,
are set in `packaging/windows/installer.iss`. What goes into the program is set in
`packaging/windows/plantmon.spec`.

## Looking at the raw data

All history is in one file per plant, `data/plant.db` (SQLite). Two ways to look at it:

- **DB Browser for SQLite** (free): open the file and browse the tables. These are described at the
  top of `plantmon/db.py`.
- **Excel or Power BI:** connect with an SQLite ODBC driver.

Open it read-only while the app is running. Times are stored as seconds since 1970 (UTC). In Excel,
`=A2/86400+DATE(1970,1,1)` converts one to a date (in UTC).

## Getting help

Describe what you want in plain words to Claude (or a developer) and mention the file names from this
page. For example: "In collector.py `_state_from`, treat fault 4 as a planned stop."
