# Plant Monitor

Downtime, OEE, production reporting and process history for Allen-Bradley PLCs. Each plant runs
its own copy, and an optional corporate server shows every plant side by side.

```
 Plant floor                       Each plant (its own server)                 Corporate
┌────────────────────┐  EtherNet/IP ┌────────────────────────────────┐  HTTPS  ┌─────────────────────┐
│ ControlLogix       │◄─────────────┤ Collector (read-only polling)  │  push   │ All plants overview │
│ CompactLogix       │  read only   │ Historian (SQLite)             ├────────►│ Plant comparisons   │
│ Micro800 / SLC     │              │ Dashboards, reports, admin     │ (out-   │ Daily history       │
└────────────────────┘              └────────────────────────────────┘  bound) └─────────────────────┘
                                         ▲ browsers on the plant network            ▲ browsers at corporate
```

## What it does

| | |
|---|---|
| **Live floor view** | Every machine, grouped by line: running / down / planned stop, current downtime reason and duration, OEE with Availability, Performance and Quality for the current shift, good count, rejects, process-value alarms. |
| **Machine detail** | State timeline, production by hour, downtime Pareto, downtime event list, live process values with trends. |
| **Reports** | Production and OEE by shift, day or hour, per machine and per line. Downtime Pareto, downtime by machine, full event log. Every table exports to CSV. |
| **History** | All data is historized: per-minute production and time-in-state for every machine, every state change and downtime event, and process values (on change plus once a minute). Retention is configurable; the default keeps 5 years of production data and 90 days of raw process values. |
| **Corporate overview** | Live status of every plant, 7-day OEE, per-plant drill-down (daily OEE, machines, top downtime reasons) and a plant-to-plant comparison report. |
| **Users and roles** | **Operator** and **Supervisor** can only view. **Admin** can also edit the configuration, test PLC connections and manage users. Admin actions are recorded in an audit log. |
| **Easy setup** | Admins set up PLCs, lines, machines, tags, fault reasons and shifts on the **Setup** page, using forms. A **Test** button reads the PLC and shows each tag's live value next to its field. Every save keeps a backup of the previous settings. Advanced users can also edit the settings as a text file. |
| **Control panel** | A small desktop window (`plantmon-gui`) to start and stop the app, see the web addresses to use, and read the log. No command line needed. |

## Installing on Windows (no Python needed)

1. Download **PlantMonitor-Setup-<version>.exe**. It's on the repository's **Releases** page, or
   under **Actions › Windows installer › latest run › Artifacts** for the newest build.
2. Run it and click through. You can tick options for a desktop shortcut, for letting other PCs
   through Windows Firewall, and for starting Plant Monitor when you sign in.
3. Open **Plant Monitor** from the Start menu. The first time, it offers to create a configuration
   (the demo plant or the example for real PLCs) and asks for the admin password. Click **Start**,
   then **Open**.

The program installs to `C:\Program Files\Plant Monitor`. Settings and history are kept in
`C:\ProgramData\PlantMonitor`, which survives uninstalling and upgrading. To upgrade, run a newer
installer over the old one.

Windows may say the installer is from an "unknown publisher", because it isn't digitally signed.
Choose **More info › Run anyway**, or ask IT to sign it with the company's code-signing certificate.

**Publishing a new installer:** on GitHub, go to **Releases › Draft a new release**, create a tag
such as `v0.1.0` and click **Publish**. The installer is built and attached to the release
automatically, which takes about 10 minutes. Bump `version` in `pyproject.toml` first so the
installer's version number matches.

## Installing the dashboards as an app (phones, tablets, PCs)

Viewers can install the dashboards as an app with its own icon and window. Nothing is downloaded or
updated separately; it is always the live site.

- **Windows PC (Edge or Chrome):** open the Plant Monitor address, then click the **Install** icon
  at the right end of the address bar. In Edge it's also under **⋯ › Apps › Install this site as an
  app**.
- **Android (Chrome):** **⋮ › Add to Home screen › Install**.
- **iPhone or iPad (Safari):** **Share › Add to Home Screen**.

Browsers offer the install button only on a secure address: `https://...`, or `http://localhost` on
the Plant Monitor PC itself. On a plain `http://` plant address, the page still works in the browser,
and phones can add a home-screen shortcut, but the full app install needs HTTPS (see
[docs/remote-access.md](docs/remote-access.md)).

## Opening it from other computers

It's a website. Other PCs, tablets and wall screens on the plant network open
`http://<plant-PC-name-or-IP>:8080` in a browser and sign in; nothing is installed on them. The
control panel and **Admin › System status** show the exact addresses. From outside the plant, use
the company VPN. [docs/remote-access.md](docs/remote-access.md) covers firewalls, VPN, HTTPS,
wall displays and keeping it running.

## Making changes

Most changes are made in the browser on the **Setup** page. For changing the app itself, every code
file starts with a plain-English explanation and a list of common changes.
[docs/making-changes.md](docs/making-changes.md) has step-by-step recipes, for example changing
colors, adding a report column or changing an OEE rule.

## Try it in two minutes (simulated plant, no PLC)

```bash
pip install .
```

```bash
plantmon seed-demo --config config/demo-plant.yaml --db data/demo.db --days 7
```

```bash
PLANTMON_ADMIN_PASSWORD=change-me plantmon plant --config config/demo-plant.yaml --db data/demo.db
```

Open http://localhost:8080 and sign in as `admin` with the password you set. `seed-demo` fills a
week of simulated history so the reports have data straight away.

Prefer a window to the command line? Run `plantmon-gui`, click **New...** › **Yes** (demo plant),
then **Start**. On Windows, `deploy/windows/create-shortcut.ps1` puts a "Plant Monitor" shortcut on
the desktop that opens this window.

To run the plant and corporate servers together in Docker:

```bash
docker compose up --build
```

## Setting up a real plant

1. **Prepare the PLC tags.** Each machine needs one BOOL that is true while it produces, and one
   cumulative counter. A fault-code tag and a planned-stop BOOL are optional. See
   [docs/plc-setup.md](docs/plc-setup.md) for the exact signals and ladder examples.
2. **Create the plant configuration.** Copy `config/plant.example.yaml` to `config/plant.yaml`
   (the control panel's **New...** button does this). You can fill it in on the **Setup** page once
   the app is running, or edit the file directly. To check the file:
   ```bash
   plantmon check-config config/plant.yaml
   ```
3. **Install on the plant server.** This is any Windows or Linux machine that can reach the PLC
   network on TCP 44818 (EtherNet/IP).
   - Desktop window: `plantmon-gui`. It runs while the window is open.
   - Docker: `deploy/plant/docker-compose.yml`
   - Windows service, no Docker: `deploy/windows/install-plant.ps1`
   - Plain Python: `pip install .`, then `plantmon plant --config config/plant.yaml --db data/plant.db`
4. **Sign in as admin** and open **Setup**. Pick a machine and click **Test: read this PLC now**.
   Every tag shows its live value or "Not found in the PLC". Fix any names, then **Save & apply**.
5. **Add users** under **Admin › Users**: operators, supervisors and admins.

The first start creates the user `admin` with the password from `PLANTMON_ADMIN_PASSWORD`. If that
variable isn't set, a random password is written to the log.

### Adding equipment later

On **Setup**, click **+ Add a machine** (or **Duplicate** a similar one), fill in its tags, click
**Test**, then **Save & apply**. The new machine shows up on the floor view, in reports and in history at once. Its history
starts from that moment.

## Corporate overview

1. Run the corporate server (`deploy/corporate/docker-compose.yml`, or `plantmon corporate --db data/corporate.db`)
   behind your HTTPS reverse proxy.
2. Under **Admin › Plants**, add each plant. Use the same `plant_id` as in that plant's config. You
   get a plant key, which is shown only once.
3. Add the key to the plant's configuration and save:
   ```yaml
   corporate:
     url: https://plant-overview.yourcompany.com
     plant_key: pk_...
   ```

Plants **push** to corporate every minute: live status plus daily rollups for the last 7 days.
Corporate therefore never needs a route into a plant network, only outbound HTTPS from each plant.
After a network outage, the next push fills the gap.
Corporate has its own users and roles, with the same operator / supervisor / admin rules.

## How OEE is calculated

All figures come from per-minute sums, so they add up correctly across shifts, days, lines and plants.

| | Formula |
|---|---|
| Planned production time | run time + downtime. Planned stops (CIP, changeovers, breaks) and time outside shifts are excluded. |
| **Availability** | run time ÷ planned production time |
| **Performance** | (parts made × ideal cycle time) ÷ run time, capped at 100%. The ideal cycle time comes from `ideal_rate` in units per minute. |
| **Quality** | good ÷ (good + rejects) |
| **OEE** | Availability × Performance × Quality |

Machine states:

- **running**: the running bit is on.
- **down**: the running bit is off during a shift and there is no planned stop. The downtime reason
  comes from the fault code, using the first non-zero code of the stop. Stops shorter than
  `minor_stop_seconds` are logged as "Minor stop".
- **planned stop**: the planned-stop bit is on.
- **not scheduled**: outside every shift.
- **no data**: the PLC can't be reached. This is not counted as downtime. Parts made while
  communication was down are still counted once it returns.

Counter resets and rollovers in the PLC are handled. Impossible jumps, such as a bad read or a counter
preset, are ignored and logged, so they can't distort a day's totals.

## Security notes

- **PLC access is read-only.** The drivers use only read services; nothing in the app writes to a PLC.
- Keep the plant server on a network segment that your controls/IT team approves for PLC access. The
  app needs EtherNet/IP (TCP 44818) to the PLCs, nothing else on that side.
- Serve the web pages over HTTPS (IIS, nginx or your load balancer in front), and set
  `PLANTMON_SECURE_COOKIES=1` so session cookies are only sent over HTTPS.
- Passwords are stored as salted PBKDF2 hashes. Sessions expire after 12 hours.
- Each plant authenticates to corporate with its own key, which corporate stores only as a hash.
  Re-issuing the key on the corporate Admin page revokes the old one.

## Backups

All of a plant's data is in one file, `data/plant.db`, plus its WAL file. Back up the `data/` folder
nightly. For a consistent copy while the app runs, use:

```bash
sqlite3 data/plant.db ".backup data/plant-backup.db"
```

Configuration backups (`plant.YYYYMMDD-HHMMSS.yaml.bak`) are written next to `plant.yaml` on every save.

## Project layout

```
plantmon/
  config.py         plant configuration model and validation
  drivers/          Allen-Bradley EtherNet/IP (Logix + SLC/MicroLogix/PLC-5) and a simulator
  collector.py      polling, machine state, downtime events, per-minute production, process history
  oee.py, shifts.py OEE math and the shift calendar
  reports.py        report queries (OEE by shift/day/hour, downtime, trends, rollups)
  plant_app.py      plant web app and API
  corporate_app.py  corporate web app and API
  sync.py           plant → corporate push
  launcher.py       desktop control panel (start/stop, addresses, log)
  pwa.py            installable-app support (manifest, service worker)
  auth.py           users, roles, sessions, audit log
  web/              dashboards (plain HTML/JS, no internet access needed)
config/             example and demo plant configurations
docs/               PLC setup, remote access, making changes
deploy/             Docker compose files and a Windows service installer
packaging/windows/  Windows installer recipe (PyInstaller + Inno Setup)
.github/workflows/  builds the Windows installer on GitHub
tools/              icon generator
tests/              pytest suite
```

Run the tests with `pip install -e .[dev]` then `pytest`.
