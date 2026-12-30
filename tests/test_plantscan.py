import csv
import hashlib
import io
import json
import os
import struct
import sys
import threading

import pytest
from fakes import click_modbus, click_udp, host_eng, http, identity, logix, mitsubishi, modicon, nbstat, serve_tcp, serve_udp, siemens

from plantscan import announce, connect, engine, industrial, net, office, storage, updates
from plantscan.model import PLC, SERVER, Device

T = 0.5


def dev(**about):
    return Device("127.0.0.1", **about)


# ------------------------------------------------------------- addresses

def test_target_ranges():
    assert net.parse_targets("10.0.0.0/30") == ["10.0.0.1", "10.0.0.2"]
    assert net.parse_targets("10.0.0.5 - 7, 10.0.0.6") == ["10.0.0.5", "10.0.0.6", "10.0.0.7"]
    assert net.parse_targets("10.0.0.255-10.0.1.1")[-1] == "10.0.1.1"
    assert len(net.parse_targets("10.0.0.0/22")) == 1022


@pytest.mark.parametrize("bad", ["", "plc", "10.0.0.9-2", "10.0.0.0/8", "10.0.0.300"])
def test_bad_ranges(bad):
    with pytest.raises(ValueError):
        net.parse_targets(bad)


def test_arp_and_mac_vendor():
    table = net.parse_arp("  192.168.1.9    00-00-bc-12-34-56   dynamic\n  224.0.0.22  01-00-5e-00-00-16 static\n"
                          "192.168.1.8 0x1 0x0 00:00:00:00:00:00 * eth0")
    assert table == {"192.168.1.9": "00:00:BC:12:34:56"}
    assert "Rockwell" in net.mac_vendor("00:00:BC:12:34:56")


# ------------------------------------------------------------- Rockwell

def test_compactlogix_project():
    port = serve_tcp(logix(identity("1769-L33ER/A LOGIX5333ER", 14), name="Filler_Line_2"))
    d = dev()
    assert industrial.ethernet_ip(d, T, port)
    assert (d.kind, d.model, d.project) == (PLC, "1769-L33ER/A LOGIX5333ER", "Filler_Line_2")
    assert (d.firmware, d.serial) == ("33.011", "00C0FFEE")


def test_compactlogix_project_through_backplane():
    cpu = identity("5069-L320ER/A", 14)
    d = dev()
    industrial.ethernet_ip(d, T, serve_tcp(logix(cpu, {0: (cpu, "Palletizer")})))
    assert d.project == "Palletizer"


def test_controllogix_chassis_is_named_after_its_cpu():
    seen = []
    port = serve_tcp(logix(identity("1756-EN2T/D", 12), {
        0: (identity("1756-L83E/B", 14, serial=0xABC), "HTST_Pasteurizer"),
        2: (identity("1756-EN2T/D", 12), ""), 4: (identity("1756-IF8/A", 10), "")}, seen=seen))
    d = dev()
    industrial.ethernet_ip(d, T, port)
    assert (d.kind, d.model, d.project, d.serial) == (PLC, "1756-L83E/B", "HTST_Pasteurizer", "00000ABC")
    assert [k for k, _ in d.details if k.startswith("Slot")] == ["Slot 0", "Slot 2", "Slot 4"]
    # Read-only: Unconnected Send, Get_Attributes_All, nothing else.
    assert {service for service, _ in seen} <= {0x52, 0x01}


def test_chassis_without_cpu_is_remote_io():
    d = dev()
    industrial.ethernet_ip(d, T, serve_tcp(logix(identity("1756-EN2T/D", 12), {1: (identity("1756-IB16", 7), "")})))
    assert d.kind == "Remote I/O rack"


def test_micrologix():
    d = dev()
    port = serve_tcp(logix(identity("1763-L16BWA B/10.00", 12), pccc="1763-LEC"))
    industrial.ethernet_ip(d, T, port)
    assert d.kind == PLC and ("Processor reports", "1763-LEC") in d.details


# --------------------------------------------------------------- Modicon

def test_modicon_unity_project():
    d = dev()
    port = serve_tcp(modicon({0: "Schneider Electric", 1: "BMX NOE 0100", 2: "V2.60"}, "BMX P34 2020", "CIP_SKID"))
    assert industrial.modbus(d, T, port)
    assert (d.kind, d.model, d.project) == (PLC, "BMX P34 2020", "CIP_SKID")
    assert ("Project last modified", "2021-03-09 14:30:05") in d.details
    assert ("Network module", "BMX NOE 0100") in d.details


def test_modicon_commands_are_never_sent_to_other_brands():
    seen = []
    d = dev()
    industrial.modbus(d, T, serve_tcp(modicon({}, seen=seen)))
    assert d.kind == "Modbus device" and 0x5A not in seen
    assert any("POWERMTR" in v for _, v in d.details)


def test_old_modicon_that_refuses_everything():
    d = Device("127.0.0.1", mac_vendor="Schneider Electric")
    assert industrial.modbus(d, T, serve_tcp(modicon({}, exception=1)))
    assert d.kind == "Modbus device" and not d.ot_identified


# --------------------------------------------------------------- Siemens

def test_siemens():
    d = dev()
    assert industrial.siemens_s7(d, T, serve_tcp(siemens("CIP_Station", "CPU 315-2 PN/DP", "6ES7 315-2EH14-0AB0")))
    assert (d.kind, d.model, d.project, d.firmware, d.serial) == (
        PLC, "CPU 315-2 PN/DP 6ES7 315-2EH14-0AB0", "CIP_Station", "V3.3.12", "S C-X4U421302009")


# ------------------------------------------------------------ Mitsubishi

@pytest.mark.parametrize("cpu, mode", [("Q03UDECPU", "melsoft"), ("R04CPU", "binary"), ("FX5U-32MT/ES", "ascii")])
def test_mitsubishi(cpu, mode):
    d = dev()
    assert industrial.melsec(d, T, (serve_tcp(mitsubishi(cpu, mode)),))
    assert (d.kind, d.model, d.vendor) == (PLC, cpu, "Mitsubishi Electric")


def test_silent_mitsubishi_is_still_recognised_by_its_network_card():
    d = Device("127.0.0.1", mac_vendor="Mitsubishi Electric Corporation")
    office.classify(d)
    assert d.kind == "Industrial device"


# ------------------------------------------------------ AutomationDirect

def test_domore():
    d = dev()
    assert industrial.automation_direct(d, T, hap_port=serve_udp(host_eng("127.0.0.1")))
    assert (d.kind, d.vendor, d.mac) == (PLC, "AutomationDirect", "00:E0:62:20:11:22")
    assert "Do-more" in d.model


@pytest.mark.parametrize("maker, answers_udp", [("", True), ("JTEKT ELECTRONICS CORPORATION", False)])
def test_click(maker, answers_udp):
    d = Device("127.0.0.1", mac_vendor=maker)
    silent = serve_udp(lambda data: None)
    assert industrial.automation_direct(d, 0.2, silent, serve_udp(click_udp) if answers_udp else silent,
                                        serve_tcp(click_modbus("127.0.0.1")))
    assert (d.kind, d.model, d.firmware) == (PLC, "CLICK", "3.60")


def test_productivity():
    d = dev()
    industrial.ethernet_ip(d, T, serve_tcp(logix(identity("P2-550", 12, vendor=660))))
    assert (d.kind, d.model) == (PLC, "P2-550") and "utomationdirect" in d.vendor
    silent = serve_udp(lambda data: None)
    d = Device("127.0.0.1", mac_vendor="FACTS Engineering")
    industrial.automation_direct(d, 0.2, silent, silent)
    assert d.kind == PLC and "probably" in d.model


def test_automationdirect_questions_are_not_sent_to_other_brands():
    asked = []
    port = serve_udp(asked.append)
    assert not industrial.automation_direct(Device("127.0.0.1", mac_vendor="Dell Inc."), 0.2, port, port)
    assert not asked


# ------------------------------------------------------------------- ifm

def iot_core():
    def page(code, value=None):
        return json.dumps({"cid": -1, "data": {"value": value}, "code": code} if code == 200 else
                          {"cid": -1, "code": code})
    port = "iolinkmaster/port[{}]/iolinkdevice/{}".format
    points = {"deviceinfo/productcode": page(200, "AL1322"), "deviceinfo/serialnumber": page(200, "000201234567"),
              "deviceinfo/swrevision": page(200, "3.1.29"), "devicetag/applicationtag": page(200, "CIP skid 2"),
              port(1, "productname"): page(200, "TV7105"), port(1, "serial"): page(200, "123"),
              port(1, "applicationspecifictag"): page(200, "***"), port(2, "productname"): page(503),
              port(3, "productname"): page(200, "PI2794"), port(3, "applicationspecifictag"): page(200, "LT-101"),
              port(4, "productname"): page(400)}
    return http({f"/{path}/getdata": body for path, body in points.items()})


def test_ifm_master_lists_its_sensors():
    d = Device("127.0.0.1", mac_vendor="ifm electronic gmbh")
    assert industrial.ifm_io_link(d, T, serve_tcp(iot_core()))
    assert (d.kind, d.model, d.name, d.firmware) == ("IO-Link master", "AL1322", "CIP skid 2", "3.1.29")
    assert [x for x in d.details if x[0].startswith("Port")] == [
        ("Port 1", "TV7105, s/n 123"), ("Port 2", "No IO-Link device"), ("Port 3", "PI2794, tag LT-101")]


def test_other_web_servers_are_not_ifm():
    assert not industrial.ifm_io_link(dev(), T, serve_tcp(http({"/": "<title>Line 1</title>"})))
    assert not industrial.ifm_io_link(Device("127.0.0.1", mac_vendor="Dell Inc."), T, serve_tcp(iot_core()))


# ------------------------------------------------------- computers, SNMP

def test_netbios_domain_controller():
    d = dev()
    office.netbios(d, T, serve_udp(nbstat("PLANTDC01", "DAIRY", dc=True)))
    assert (d.kind, d.name, d.mac) == (SERVER, "PLANTDC01", "00:14:22:AA:BB:CC")


def test_ntlm_challenge():
    pairs = b"".join(struct.pack("<HH", k, len(v) * 2) + v.encode("utf-16-le")
                     for k, v in ((2, "DAIRY"), (1, "HISTORIAN"), (3, "historian.dairy.local"))) + b"\0" * 4
    msg = (b"NTLMSSP\0" + struct.pack("<IHHII8s8sHHIBBHI", 2, 0, 0, 56, 0x02000000, b"", b"",
                                      len(pairs), len(pairs), 56, 10, 0, 20348, 15) + pairs)
    info = office.parse_ntlm_challenge(b"junk" + msg)
    assert info["name"] == "HISTORIAN" and info["version"] == (10, 0, 20348)


def test_snmp_switch():
    def answer(query):
        def binding(n, text):
            return office._ber(0x30, office._ber(6, bytes((0x2B, 6, 1, 2, 1, 1, n, 0))) + office._ber(4, text))
        pdu = office._ber(0xA2, office._ber(2, b"\x50") + office._ber(2, b"\0") * 2 + office._ber(
            0x30, binding(1, b"Cisco IOS Software, Stratix 5700 " + b"x" * 120) + binding(5, b"SW-PACKAGING")))
        return office._ber(0x30, office._ber(2, b"\1") + office._ber(4, b"public") + pdu)
    d = dev()
    office.snmp(d, T, "public", serve_udp(answer))
    office.classify(d)
    assert (d.kind, d.name) == ("Network switch", "SW-PACKAGING") and "Stratix 5700" in d.model


def test_ignition_and_web_title():
    d = dev()
    port = serve_tcp(http({"/system/gwinfo": "ContextStatus=RUNNING;Version=8.1.44;PlatformName=Ignition-Plant1",
                           "/": "<html><title>Line &amp; Fill</title>"}))
    office.ignition(d, T, port)
    office.web(d, T, port)
    assert d.kind == SERVER and d.project == "Ignition-Plant1"
    assert ("Web page title", "Line & Fill") in d.details


def test_garbage_replies_do_not_crash(monkeypatch):
    port = serve_tcp(lambda s: (s.recv(100), s.sendall(os.urandom(400))))
    for probe in (industrial.ethernet_ip, industrial.modbus, industrial.siemens_s7):
        probe(dev(), 0.2, port)
    industrial.melsec(dev(), 0.2, (port,))


# --------------------------------------------------------- whole program

@pytest.mark.skipif(sys.platform != "linux" or os.geteuid() != 0, reason="needs real ports on 127.0.0.x")
def test_whole_scan_and_window(tmp_path):
    serve_tcp(logix(identity("1769-L33ER/A", 14), name="Filler"), "127.0.0.21", 44818)
    serve_tcp(modicon({0: "Schneider Electric", 1: "BMX NOE"}, "BMX P34 2020", "SKID"), "127.0.0.22", 502)
    serve_udp(nbstat("SQLSRV01", "DAIRY"), "127.0.0.23", 137)

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QEventLoop, QSettings
    from PySide6.QtWidgets import QApplication

    from plantscan.gui import MainWindow
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path))
    QApplication.instance() or QApplication([])
    window = MainWindow(tmp_path / "scans", tmp_path / "last.json")
    window.range.setEditText("127.0.0.21-23")
    window.start()
    loop = QEventLoop()
    window.thread.finished.connect(loop.quit)
    loop.exec()
    window.search.setText("filler")
    assert window.filter.rowCount() == 1
    window.search.clear()
    window.write_csv(str(tmp_path / "out.csv"))
    with open(tmp_path / "out.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [(r["Type"], r["Project"] or r["Name"]) for r in rows] == [
        (PLC, "Filler"), (PLC, "SKID"), (SERVER, "SQLSRV01")]
    # The finished scan comes back when the program is opened again.
    again = MainWindow(tmp_path / "scans", tmp_path / "last.json")
    assert again.filter.rowCount() == 3 and "Your last scan" in again.banner.text()


# ------------------------------------------------------------ saved scans

def test_save_and_open_without_a_network(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QInputDialog

    from plantscan.gui import MainWindow
    QApplication.instance() or QApplication([])
    window = MainWindow(tmp_path / "scans", tmp_path / "last.json")
    window.taken, window.scanned_range = "2026-01-31 14:05", "10.0.0.0/24"
    plc = Device("10.0.0.5", kind=PLC, model="1756-L83E/B", project="HTST", details=[("Slot 0", "1756-L83E/B")])
    window.put(plc)
    window.put(Device("10.0.0.9", kind=SERVER, name="Zoë"))
    window.search.setText("HTST")  # a filter must not cut devices from the file
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Plant 1: Filler/HTST", True))
    window.save_scan()

    other = MainWindow(tmp_path / "scans", tmp_path / "last.json")
    path, = storage.saved(tmp_path / "scans")
    other.open_scan(path)
    assert other.current_scan() == window.current_scan()
    assert other.range.currentText() == "10.0.0.0/24" and "2026-01-31 14:05" in other.banner.text()
    other.fill_saved_menu()
    assert "Plant 1- Filler-HTST" in [a.text() for a in other.saved_menu.actions()]


def test_nearby_ranges():
    from plantscan.gui import nearby
    assert nearby("192.168.1.50", 24) == ("192.168.1.0/24", False)
    assert nearby("10.20.30.40", 8) == ("10.20.28.0/22", True)
    assert nearby("169.254.3.4", 16) is nearby("127.0.0.1", 8) is nearby("10.8.0.2", 32) is None


def test_my_network_menu(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from plantscan import gui
    QApplication.instance() or QApplication([])
    window = gui.MainWindow(tmp_path / "scans", tmp_path / "last.json")
    scanned = []
    monkeypatch.setattr(window, "start", lambda: scanned.append(window.range.currentText()))

    def entries(*networks):
        monkeypatch.setattr(gui, "local_networks", lambda: list(networks))
        window.fill_network_menu()
        return [a for a in window.mine_menu.actions() if a.text()]

    assert [a.isEnabled() for a in entries()] == [False]
    wired = gui.LocalNetwork("Ethernet", "192.168.1.50", "192.168.1.0/24", False)
    wifi = gui.LocalNetwork("Wi-Fi", "10.0.0.7", "10.0.0.0/22", True)
    only, = entries(wired)
    assert "Ethernet" in only.text() and "192.168.1.50" in only.text()
    only.trigger()
    entries(wired, wifi)[-1].trigger()
    assert scanned == ["192.168.1.0/24", "192.168.1.0/24, 10.0.0.0/22"]


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"format": 2}',
                                  '{"format":1,"range":"","taken":"","devices":[{"ip":"calc.exe"}]}'])
def test_bad_scan_files_are_refused(tmp_path, text):
    path = tmp_path / "x.json"
    path.write_text(text)
    with pytest.raises(ValueError, match="not a saved scan"):
        storage.load(path)


def test_scan_file_names():
    assert storage.file_name("CON") == "_CON.plantscan.json"
    with pytest.raises(ValueError):
        storage.file_name(" . ")


def test_stop_ends_the_scan():
    stop = threading.Event()
    stop.set()
    assert engine.scan(["127.0.0.1"], engine.Options(), stop, lambda d: None, lambda *a: None) == 0


# ---------------------------------------------------------------- updates

def release(tag, name=None, **extra):
    version = tag.split("v")[-1]
    name = name or f"PlantNetworkScanner-Setup-{version}.exe"
    return {"tag_name": tag, "assets": [{"name": name, "digest": "sha256:ab", "browser_download_url":
            f"{updates.REPOSITORY}/releases/download/{tag}/{name}"}], **extra}


def test_update_picks_the_newest_scanner_and_never_the_autotuner():
    releases = [release("v9.9.9", "LogixPIDAutotuner-Setup-9.9.9.exe"), release("scanner-v0.9.0", prerelease=True),
                release("scanner-v0.10.0", prerelease=True), release("scanner-v0.11.0", draft=True),
                release("scanner-v0.12.0", "Other.exe"), {"tag_name": "scanner-v0.13.0", "assets": []}]
    assert updates.newest(releases, "0.4.0").version == "0.10.0"
    assert updates.newest(releases, "0.10.0") is None


def test_damaged_update_is_thrown_away(monkeypatch):
    class Reply(io.BytesIO):
        headers = {"Content-Length": "9"}
    monkeypatch.setattr(updates, "_open", lambda *a: Reply(b"installer"))
    good = updates.Update("1.0.0", "", hashlib.sha256(b"installer").hexdigest())
    with open(updates.download(good, lambda *a: None), "rb") as f:
        assert f.read() == b"installer"
    with pytest.raises(ValueError, match="damaged"):
        updates.download(updates.Update("1.0.0", "", "0" * 64), lambda *a: None)


# ------------------------------------------------------------- connecting

def test_vnc_is_only_reported_when_it_greets():
    d = dev()
    office.vnc(d, T, serve_tcp(lambda s: s.sendall(b"RFB 003.008\n")))
    assert d.details == [("Service", office.VNC)]
    d = dev()
    office.vnc(d, T, serve_tcp(lambda s: s.sendall(b"hello there")))
    assert not d.details


def test_televisions():
    closed = 1
    samsung = serve_tcp(http({"/api/v2/": json.dumps({"device": {
        "type": "Samsung SmartTV", "name": "Break room", "modelName": "UN55TU7000"}})}))
    roku = serve_tcp(http({"/query/device-info": "<device-info><model-name>Roku Ultra</model-name>"
                           "<user-device-name>Bob &amp; Al</user-device-name></device-info>"}))
    cast = serve_tcp(http({"/setup/eureka_info?options=detail&params=name,device_info": json.dumps(
        {"name": "Lobby", "device_info": {"manufacturer": "TCL", "model_name": "Smart TV"}})}))
    other = serve_tcp(http({"/api/v2/": "[1]"}))
    for ports, expected in (((samsung, closed, closed), ("Break room", "UN55TU7000", "Samsung")),
                            ((other, roku, closed), ("Bob & Al", "Roku Ultra", "Roku")),
                            ((closed, closed, cast), ("Lobby", "Smart TV", "TCL"))):
        d = dev()
        office.television(d, T, *ports, closed, closed)
        assert (d.kind, d.name, d.model, d.vendor) == (office.TV, *expected)
    d = dev()
    office.television(d, T, other, other, other, closed, other)
    assert d.kind == "Unknown"
    older = serve_tcp(http({"/dmr": "<root><deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType><friendlyName>"
                            "Den TV</friendlyName><manufacturer>Samsung Electronics</manufacturer>"
                            "<modelName>UN40J5200</modelName></root>"}))
    office.television(d, T, closed, closed, closed, closed, older)
    assert (d.kind, d.name, d.model) == (office.TV, "Den TV", "UN40J5200")


def test_ways_to_connect():
    def kinds(**about):
        return [(w.kind, w.seen) for w in connect.ways(Device("10.0.0.5", **about))]
    assert kinds(kind=PLC) == []
    assert kinds(kind="HMI", details=[("Service", office.VNC), ("Web page", "http://10.0.0.5:80/")]) == [
        ("vnc", True), ("web", True)]
    assert kinds(kind=SERVER, details=[("Service", "Remote Desktop")]) == [
        ("rdp", True), ("splashtop", False), ("folders", True)]
    assert kinds(kind=office.TV) == [("cast", True)]
    for kind in ("Unknown", office.SAMSUNG):
        assert kinds(kind=kind, mac_vendor="Samsung Electronics Co.,Ltd") == [("cast", False)]
    assert kinds(kind=office.PHONE, mac_vendor="Samsung Electronics Co.,Ltd") == []
    assert kinds(kind="Unknown", mac_vendor="Rockwell Automation") == []
    # A saved scan from somebody else must not open anything but the device's own page.
    assert kinds(details=[("Web page", "file:///c:/x.exe"), ("Web page", "http://evil.example/"),
                          ("Web page", "http://10.0.0.5:x@evil.example/")]) == []


@pytest.mark.parametrize("user", ["", "-oProxyCommand=calc", "a b", "a&calc", 'a"'])
def test_ssh_user_names_cannot_smuggle_commands(user):
    with pytest.raises(ValueError):
        connect.ssh_command("10.0.0.5", user)


def test_what_gets_started_on_windows(monkeypatch):
    started, opened, copied = [], [], []
    monkeypatch.setattr(connect.sys, "platform", "win32")
    monkeypatch.setattr(connect.subprocess, "CREATE_NEW_CONSOLE", 16, raising=False)
    monkeypatch.setattr(connect.subprocess, "Popen", lambda args, **options: started.append(args))
    monkeypatch.setattr(connect, "find_program", lambda *a: "found.exe")

    def go(kind, target="10.0.0.5", user=""):
        connect.open_way(connect.Way("", kind, target), opened.append, copied.append, user)
    for kind in ("rdp", "folders", "vnc", "cast"):
        go(kind)
    go("ssh", user="admin")
    go("splashtop", "OFFICE-PC")
    assert started == [["mstsc", "/v:10.0.0.5"], ["explorer", r"\\10.0.0.5"], ["found.exe", "10.0.0.5"],
                       ["cmd", "/k", "ssh", "admin@10.0.0.5"], ["found.exe"]]
    assert opened == [connect.CAST_PANEL] and copied == ["OFFICE-PC"]
    monkeypatch.setattr(connect, "find_program", lambda *a: None)
    with pytest.raises(ValueError, match="VNC viewer"):
        go("vnc")


# -------------------------------------------------------- consoles, phones

def test_consoles():
    silent = serve_udp(lambda data: None)
    ps5 = serve_udp(lambda data: b"HTTP/1.1 620 Server Standby\nhost-id:0011\nhost-type:PS5\nhost-name:Break Room\n"
                    if b"protocol-version:00030010" in data else None)
    xbox = serve_udp(lambda data: b"\xdd\x01\x00\x20\x00\x02" + b"\0\0\0\0\0\x01" + b"\0\x07XboxOne\0"
                     if data == office.XBOX_QUERY else None)
    d = dev()
    office.console(d, 0.2, ps5, silent, silent)
    assert (d.kind, d.name, d.model) == (office.CONSOLE, "Break Room", "PlayStation 5")
    assert ("Power", "Resting") in d.details
    d = dev()
    office.console(d, 0.2, silent, silent, xbox)
    assert (d.kind, d.name, d.model) == (office.CONSOLE, "XboxOne", "Xbox")


@pytest.mark.parametrize("about, kind", [
    ({"mac_vendor": "Nintendo Co.,Ltd"}, office.CONSOLE),
    ({"details": [("DNS name", "Joes-iPhone.lan")]}, office.PHONE),
    ({"mac_vendor": net.PRIVATE_MAC}, "Probably a phone or tablet"),
    ({"mac_vendor": net.PRIVATE_MAC, "details": [("Web page title", "Batch viewer")]}, "Unknown"),
    ({"mac_vendor": "Ring LLC"}, "Camera"),
    ({"mac_vendor": "Texas Instruments", "details": [("DNS name", "RingPro-7f.lan")]}, "Camera"),
    ({"mac_vendor": "Texas Instruments", "details": [("DNS name", "Spring-7f.lan")]}, "Unknown"),
    ({"mac_vendor": "Amazon Technologies Inc."}, "Smart home device"),
    ({"mac_vendor": "Rockwell Automation"}, "Industrial device")])
def test_phones_and_consoles_by_other_signs(about, kind):
    d = Device("10.0.0.5", **about)
    office.classify(d)
    assert d.kind == kind


def test_industrial_makers_are_not_asked_about_games(monkeypatch):
    asked = []
    for name in ("television", "console", "apple_mobile"):
        monkeypatch.setattr(office, name, lambda *a: asked.append(a))
    office.home_devices(Device("10.0.0.5", mac_vendor="Rockwell Automation"), T)
    assert not asked


# ------------------------------------------- slow answers and announcements

def run_scan(monkeypatch, targets, late):
    """Nobody answers a ping; `late` is the ARP table once the knocking is done."""
    tables = iter([{}, late])
    monkeypatch.setattr(net, "ping", lambda ip: False)
    monkeypatch.setattr(net, "send_arp", lambda ip: None)
    monkeypatch.setattr(net, "tcp_state", lambda *a: "silent")
    monkeypatch.setattr(net, "arp_table", lambda: next(tables))
    monkeypatch.setattr(engine, "identify", lambda dev, options, heard: dev)
    found = {}
    engine.scan(targets, engine.Options(), threading.Event(), lambda d: found.setdefault(d.ip, d.mac), lambda *a: None)
    return found


def test_a_phone_that_wakes_up_late_is_found(monkeypatch):
    assert run_scan(monkeypatch, ["10.0.0.1", "10.0.0.2"], {"10.0.0.2": "02:00:00:00:00:05"}) == {
        "10.0.0.2": "02:00:00:00:00:05"}


def test_a_router_answering_for_everybody_is_not_250_devices(monkeypatch):
    targets = [f"10.0.0.{n}" for n in range(1, 251)]
    assert run_scan(monkeypatch, targets, dict.fromkeys(targets, "00:00:0C:11:22:33")) == {}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_can_ask_the_network_directly():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        mine = s.getsockname()[0]
    assert len(net.send_arp(mine)) == 17  # our own address always has an answer
    assert net.send_arp("192.0.2.77") is None  # not on our network


def test_ssdp_reply_from_an_lg_tv():
    page = ("<root><device><deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType><friendlyName>[LG] webOS TV"
            "</friendlyName><manufacturer>LG Electronics</manufacturer><modelName>OLED55C1</modelName></device></root>")
    port = serve_tcp(http({"/d.xml": page}))
    heard = announce.Heard()
    for host in ("127.0.0.1", "10.9.9.9"):  # a page on another machine is ignored
        announce.read_ssdp(f"HTTP/1.1 200 OK\r\nLOCATION: http://{host}:{port}/d.xml\r\n\r\n".encode(),
                           "127.0.0.1", heard)
    assert heard.pages == [f"http://127.0.0.1:{port}/d.xml"]
    d = dev()
    office.announced(d, T, heard)
    assert (d.kind, d.name, d.model, d.vendor) == (office.TV, "[LG] webOS TV", "OLED55C1", "LG Electronics")


def test_mdns_answer_and_a_malicious_loop():
    owner = b"\x0e_apple-mobdev2\x04_tcp\x05local\0"
    instance = b"\x03abc\xc0\x0c"
    answer = (struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + owner
              + struct.pack(">HHIH", 12, 1, 10, len(instance)) + instance)
    heard = announce.Heard()
    announce.read_mdns(answer, heard)
    d = dev()
    office.announced(d, T, heard)
    assert (d.kind, d.vendor) == (office.PHONE, "Apple")
    with pytest.raises(ValueError):
        announce.read_mdns(struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c", heard)


def test_second_look_waits_for_a_dozing_samsung_tv(monkeypatch):
    import time
    body = json.dumps({"device": {"type": "Samsung SmartTV", "name": "Den", "modelName": "UN55"}}).encode()

    def slow(sock):
        if sock.recv(4096):
            time.sleep(2.5)
            sock.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    port, real = serve_tcp(slow), office.television
    monkeypatch.setattr(office, "television", lambda d, t: real(d, t, port, 1, 1, 1, 1))
    d = dev(mac_vendor="Samsung Electronics Co.,Ltd")
    office.television(d, T)
    assert d.kind == "Unknown"  # the quick look gives up
    office.second_look(d, announce.Heard(), 4.0, (port,))
    assert (d.kind, d.name, d.model) == (office.TV, "Den", "UN55")


def test_silent_samsung_says_so(monkeypatch):
    monkeypatch.setattr(announce, "ask", lambda *a: None)
    d = dev(mac_vendor="Samsung Electronics Co.,Ltd")
    office.second_look(d, announce.Heard(), 4.0, (1,))  # Windows needs 2 s to report a refusal
    assert d.kind == office.SAMSUNG
    assert ("Home device check", "1 refused") in d.details


def test_asking_one_device_directly():
    ssdp = serve_udp(lambda data: b"HTTP/1.1 200 OK\r\nST: " + announce.DIAL.encode() + b"\r\n\r\n"
                     if b"M-SEARCH" in data else None)
    heard = announce.Heard()
    announce.ask("127.0.0.1", 0.5, heard, serve_udp(lambda data: None), ssdp)
    d = dev()
    office.announced(d, T, heard)
    assert d.kind == office.TV


def test_scan_takes_the_second_look_and_reports_it(monkeypatch):
    monkeypatch.setattr(net, "ping", lambda ip: True)
    monkeypatch.setattr(net, "arp_table", lambda: {"10.0.0.2": "28:07:08:00:00:01"})
    monkeypatch.setattr(announce, "listen", lambda *a, **k: {})
    monkeypatch.setattr(engine, "identify", lambda dev, options, heard: dev)
    monkeypatch.setattr(office, "second_look", lambda dev, heard: setattr(dev, "kind", office.TV))
    seen = []
    engine.scan(["10.0.0.2"], engine.Options(own_addresses=("10.0.0.9",)), threading.Event(),
                lambda d: seen.append(d.kind), lambda *a: None)
    assert seen[-1] == office.TV


def test_samsung_tv_that_refuses_to_give_details(monkeypatch):
    monkeypatch.setattr(announce, "ask", lambda *a: None)
    monkeypatch.setattr(office, "tcp_state", lambda ip, port, t: "open" if port == 9197 else "silent")
    monkeypatch.setattr(office, "television", lambda *a: None)
    for maker, kind in (("Samsung Electronics Co.,Ltd", office.TV), ("Acme", "Unknown")):
        d = dev(mac_vendor=maker)
        office.second_look(d, announce.Heard(), 0.2)
        assert d.kind == kind
