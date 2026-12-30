# Plant Network Scanner

Scans a network like Advanced IP Scanner, but tells you **what each device
is**: PLC model and project name, server names, drives, HMIs, switches,
printers.

## Run it (Windows)

On the [releases page](../../releases), find the newest **Plant Network
Scanner** (other apps are published there too), download
`PlantNetworkScanner-Setup-<version>.exe` and run it.
It adds a desktop icon and a Start menu entry and needs no
administrator rights. It is not code-signed, so Windows may say *"Windows
protected your PC"*: **More info → Run anyway**. To remove it, use *Settings → Apps*.

**Updates:** the app checks when it opens. If there is a newer version, the button
at the bottom right turns green; click it and the app updates and reopens. (From
0.3.0 or older, run the new installer over the old one once.)

Click **My network** and pick the connection to scan: it shows every network this
PC is on right now. Or type a range and press **Scan**. Click a device for
everything it said, select it and press **Connect** to open it, and
**Export** saves the list for Excel.

**Saved scans → Save this scan** keeps the whole list under a name, and the same
menu reopens it later with no network needed. Scans are files in *Documents\Plant
Network Scanner*, so you can copy one to another PC. The last finished scan also
comes back by itself when you open the app.

From source: `pip install .` then `python -m plantscan` (Python 3.10+).

## What it can identify

| Device | Model, firmware | Project name |
|---|---|---|
| ControlLogix, CompactLogix | Yes, plus serial and every module in a ControlLogix chassis | **Yes**, the controller name |
| MicroLogix, SLC 5/05, PLC-5 (EtherNet/IP) | Yes | No |
| Other EtherNet/IP: PowerFlex, PanelView, Point I/O, Stratix | Yes | n/a |
| Modicon M340, M580, Unity Quantum / Premium | Yes | **Yes**, with last-modified date |
| Older Modicon (984, Concept Quantum) | Often only "Modbus device" | No |
| Siemens S7-300 / 400 | Yes, plus serial | Station name |
| Siemens S7-1200 / 1500 | Order number, usually | Rarely |
| Mitsubishi Q, L, iQ-R, FX5 | CPU model | No, not offered by the protocol used |
| AutomationDirect Do-more, BRX, DirectLOGIC Ethernet modules | As that family; exact model only if EtherNet/IP is on | No |
| AutomationDirect CLICK | As "CLICK", plus firmware over Modbus | No |
| AutomationDirect Productivity | Exact model only if EtherNet/IP is on, otherwise "probably", from its network card | No |
| ifm IO-Link masters (AL1xxx) | Yes, plus serial, application tag, and the **sensor on each port** | n/a |
| Windows PCs and servers | Computer name, domain, Windows version | n/a |
| Ignition, SQL Server | Version | Gateway / instance name |
| Switches, printers, UPSes | From SNMP or their web page | n/a |
| PlayStation 4 and 5, Xbox | Which one, and the name its owner gave it | n/a |
| Nintendo and Steam Deck | "Game console", from its network card | n/a |
| Ring, Blink, Wyze, Arlo and other home cameras | "Camera" and the brand, from the network card or name | n/a |
| Echo, Nest, Sonos, smart plugs and similar | "Smart home device" and the maker | n/a |
| iPhone, iPad, Android phones | "Phone / tablet", often without a model or name | n/a |

Anything else still shows its network card's maker, DNS name and web page title.

**Mitsubishi:** the scanner asks on port 5007 (the programming port) and, on
hardware made by Mitsubishi, on common SLMP ports: 5000-5003, 5006, 5010, 1025,
2000. SLMP has no standard port, so a PLC set to another one shows only as a
Mitsubishi "Industrial device". Add the port to `SLMP_PORTS` in
`plantscan/industrial.py`.

**AutomationDirect:** the Do-more / BRX reply is also what Host Engineering's
remote I/O bases and drive interfaces send, so those show as this PLC family too.

**ifm:** sensor names come from the master's web interface (IoT Core). If that is
password protected, or on a port the PC cannot reach, only the EtherNet/IP
versions still give their model.

**Phones** hide on purpose: most use a made-up network address and answer
nothing, so some show only as "Probably a phone or tablet". That is a guess;
virtual machines can look the same. A sleeping phone or a console that is
switched off may not show at all.

**TVs and phones** are also asked the way a phone looks for a TV to cast to, which
only works on the network the PC itself is on. If a Wi-Fi scan finds almost
nothing but the router, that Wi-Fi probably keeps its devices apart ("client
isolation", normal on guest networks), and no scanner can see past that.

**Through a router**, network card makers are not visible, and a device that
blocks everything will not appear.

## Connecting to a device

**Connect** offers what fits the selected device. You sign in as usual; the app
never stores passwords.

| Choice | Offered for | Needs |
|---|---|---|
| Remote Desktop | Windows PCs and servers | Remote Desktop turned on there |
| View screen (VNC) | HMIs, panels and computers sharing their screen | A VNC viewer on your PC |
| Splashtop | Windows PCs and servers | The Splashtop Business app. It opens with the computer's name copied; Splashtop has no way to start the connection for you |
| Windows Cast | Smart TVs, and unidentified devices from a TV maker | A TV that accepts Miracast screen sharing |
| Web page | Anything with one | |
| Shared folders, SSH | Computers and network gear that offer them | |

## Safety on a control network

- It only reads identification data. It never writes, changes a mode or logs in.
- It talks to each device one question at a time, and leaves a PLC alone once it
  has identified itself.
- Use **Gentle** on control networks, and try one known, non-critical device
  first. Very old or fragile Ethernet cards can misbehave under any scan.
- IT security tools may flag a scan. Tell them first.

## For developers

`plantscan/industrial.py` holds the PLC protocols, `office.py` computers and
network gear, `engine.py` runs the scan, `gui.py` is the window. Run the tests
with `pip install .[test]` then `pytest`; they use simulated devices.

To publish a version: change `__version__` in `plantscan/__init__.py`, update
`packaging/release_notes.md`, commit, then publish a GitHub release with a
matching new tag such as `scanner-v0.4.0`. The build attaches the installer.
Keep it ticked as a **pre-release**: the PID Autotuner published from this
repository updates itself from the "latest" release, which must stay its own.

MAC maker names come from the IEEE list as packaged by
[oui-data](https://github.com/silverwind/oui-data) (BSD licence, in
`plantscan/data`).
