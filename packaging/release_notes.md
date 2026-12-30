Scans a network and tells you what each device is: PLC model and project name,
server names, drives, HMIs, switches and printers.

**New in 0.7.0:** the **Connect** button opens the selected device with Remote
Desktop, VNC, Splashtop, Windows Cast, its web page, shared folders or SSH,
whichever fit. Smart TVs are now recognized. The **My network** button shows the
networks your PC is on, Wi-Fi included, and scans the one you pick.

**Install:** download `PlantNetworkScanner-Setup-*.exe` below and run it. No
administrator rights needed. It is not code-signed, so Windows may warn you:
**More info → Run anyway**.

**Identifies:** Allen-Bradley, Modicon, Siemens S7, Mitsubishi and
AutomationDirect PLCs, ifm IO-Link masters, Windows computers and servers, Ignition, SQL Server and
SNMP devices. Project names come from ControlLogix, CompactLogix and Unity-era
Modicon PLCs.

**Saved scans:** save a scan under a name and reopen it later, even offline.

**Updates:** from 0.4.0 on, click the button at the bottom right of the app.

**Early version:** tested on simulated devices, not yet on real PLCs. It only
reads identification data, but use the **Gentle** speed on control networks and
try one non-critical device first. Only scan networks you are responsible for.
