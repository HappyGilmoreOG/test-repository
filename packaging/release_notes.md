Scans a network and tells you what each device is: PLC model and project name,
server names, drives, HMIs, switches and printers.

**New in 0.5.0:** ifm IO-Link masters (AL1xxx) show their model, serial number,
firmware and name tag. Click one to see the sensor on each port.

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
