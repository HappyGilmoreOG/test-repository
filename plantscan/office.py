"""Computers, servers, switches, printers: names and models without a login."""

from __future__ import annotations

import html
import json
import re
import socket
import ssl
import struct
import urllib.error
import urllib.parse
import urllib.request

from . import announce
from .announce import Heard
from .model import SERVER, UNKNOWN, WINDOWS, Device, clean
from .net import PRIVATE_MAC, recv_exact, tcp_state, udp_ask

# ------------------------------------------------------------------- NetBIOS

NBSTAT = struct.pack(">HHHHHH", 0x5053, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + b"\0\x21\0\x01"


def parse_nbstat(reply: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    count, pos = reply[56], 57
    for _ in range(count):
        name = clean(reply[pos:pos + 15].decode("latin-1"))
        suffix, flags = reply[pos + 15], struct.unpack_from(">H", reply, pos + 16)[0]
        group = bool(flags & 0x8000)
        if suffix == 0x00:
            out.setdefault("domain" if group else "name", name)
        elif suffix == 0x1C and group:
            out["dc"] = "yes"
        pos += 18
    out["mac"] = ":".join(f"{b:02X}" for b in reply[pos:pos + 6])
    return out


def netbios(dev: Device, timeout: float, port: int = 137) -> None:
    info = parse_nbstat(udp_ask(dev.ip, port, NBSTAT, timeout))
    dev.fill(name=info.get("name", ""), kind=WINDOWS if info.get("name") else "")
    dev.add("Computer name", info.get("name", ""))
    dev.add("Domain / workgroup", info.get("domain", ""))
    if info.get("dc"):
        dev.kind = SERVER
        dev.add("Role", "Domain controller")
    if info["mac"].strip("0:"):
        dev.fill(mac=info["mac"])


# ------------------------------------------------- Windows file sharing (SMB)

# Builds that Windows Server and desktop Windows share cannot be told apart.
WINDOWS_BUILDS = {
    2600: "Windows XP", 3790: "Windows Server 2003", 6002: "Windows Vista / Server 2008",
    6003: "Windows Server 2008", 7600: "Windows 7 / Server 2008 R2", 7601: "Windows 7 / Server 2008 R2",
    9200: "Windows 8 / Server 2012", 9600: "Windows 8.1 / Server 2012 R2",
    10240: "Windows 10 (1507)", 14393: "Windows 10 (1607) / Server 2016",
    17763: "Windows 10 (1809) / Server 2019", 19041: "Windows 10", 19042: "Windows 10",
    19043: "Windows 10", 19044: "Windows 10 (21H2)", 19045: "Windows 10 (22H2)",
    20348: "Windows Server 2022", 22000: "Windows 11 (21H2)", 22621: "Windows 11 (22H2)",
    22631: "Windows 11 (23H2)", 26100: "Windows 11 (24H2) / Server 2025", 26200: "Windows 11 (25H2)",
}
SERVER_ONLY = {3790, 6003, 20348}


def _smb_header(command: int, message: int) -> bytes:
    return struct.pack("<4sHHIHHIIQIIQ16s", b"\xfeSMB", 64, 0, 0, command, 1, 0, 0, message,
                       0, 0, 0, b"\0" * 16)


def _smb_ask(sock: socket.socket, packet: bytes) -> bytes:
    sock.sendall(struct.pack(">I", len(packet)) + packet)
    size = struct.unpack(">I", recv_exact(sock, 4))[0] & 0xFFFFFF
    if size > 1 << 20:
        raise ValueError("not SMB")
    return recv_exact(sock, size)


def parse_ntlm_challenge(data: bytes) -> dict:
    """The names a Windows computer offers before asking for a password."""
    start = data.index(b"NTLMSSP\0\x02\0\0\0")
    msg = data[start:]
    out: dict = {}
    size, _, offset = struct.unpack_from("<HHI", msg, 40)
    pos, end = offset, offset + size
    keys = {1: "name", 2: "domain", 3: "dns_name", 4: "dns_domain"}
    while pos + 4 <= end:
        key, length = struct.unpack_from("<HH", msg, pos)
        if key == 0:
            break
        if key in keys:
            out[keys[key]] = clean(msg[pos + 4:pos + 4 + length].decode("utf-16-le", "replace"))
        pos += 4 + length
    if struct.unpack_from("<I", msg, 20)[0] & 0x02000000:
        out["version"] = struct.unpack_from("<BBH", msg, 48)
    return out


def smb_names(ip: str, timeout: float, port: int = 445) -> dict:
    ntlm = b"NTLMSSP\0" + struct.pack("<II", 1, 0xE2088297) + b"\0" * 16 + b"\x0a\0\0\0\0\0\0\x0f"
    token = bytes.fromhex("604806062b0601050502a03e303ca00e300c060a2b06010401823702020aa22a0428") + ntlm
    with socket.create_connection((ip, port), timeout) as sock:
        sock.settimeout(max(timeout, 2.0))
        _smb_ask(sock, _smb_header(0, 0) + struct.pack("<HHHHI16sQ", 36, 3, 1, 0, 0, b"plantscan-probe!", 0)
                 + struct.pack("<HHH", 0x0202, 0x0210, 0x0300))
        reply = _smb_ask(sock, _smb_header(1, 1) + struct.pack("<HBBIIHHQ", 25, 0, 1, 0, 0, 88, len(token), 0)
                         + token)
    return parse_ntlm_challenge(reply)


def smb(dev: Device, timeout: float, port: int = 445) -> None:
    info = smb_names(dev.ip, timeout, port)
    # Windows itself is the best authority on its own name.
    dev.name = info.get("name") or dev.name
    dev.add("Computer name", info.get("name", ""))
    dev.add("Full name", info.get("dns_name", ""))
    dev.add("Domain / workgroup", info.get("dns_domain") or info.get("domain", ""))
    major, minor, build = info.get("version", (0, 0, 0))
    if build:
        system = WINDOWS_BUILDS.get(build, f"Windows {major}.{minor}")
        dev.fill(model=system, firmware=f"build {build}", vendor="Microsoft")
        dev.add("Operating system", f"{system}, build {build}")
        dev.fill(kind=WINDOWS)
        if build in SERVER_ONLY:
            dev.kind = SERVER
    else:  # Samba reports build 0
        dev.fill(kind="File server (Linux / NAS)")


# ------------------------------------------------------------ TLS, RDP, HTTP

def _tls() -> ssl.SSLContext:
    """Accepts any certificate: we only read the name on it and send no secrets."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.set_ciphers("ALL:@SECLEVEL=0")
    ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
    return ctx


def cert_name(der: bytes) -> str:
    """The subject's common name: the last CN before the public key."""
    names = []
    for m in re.finditer(rb"\x06\x03\x55\x04\x03[\x0c\x13\x14\x16]", der):
        size = der[m.end()]
        if size < 0x80:
            names.append(clean(der[m.end() + 1:m.end() + 1 + size].decode("utf-8", "replace")))
    return names[1] if len(names) > 1 else (names[0] if names else "")


def rdp(dev: Device, timeout: float, port: int = 3389) -> None:
    with socket.create_connection((dev.ip, port), timeout) as sock:
        sock.settimeout(max(timeout, 2.0))
        sock.sendall(bytes.fromhex("030000130ee000000000000100080003000000"))
        reply = recv_exact(sock, struct.unpack(">BBH", recv_exact(sock, 4))[2] - 4)
        dev.add("Service", "Remote Desktop")
        dev.fill(kind=WINDOWS)
        if len(reply) < 15 or reply[7] != 2:  # no TLS offered
            return
        with _tls().wrap_socket(sock) as tls:
            name = cert_name(tls.getpeercert(binary_form=True) or b"")
    if name:
        dev.add("Remote Desktop name", name)
        dev.fill(name=name.split(".")[0])


class _SameHostOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).hostname != urllib.parse.urlparse(req.full_url).hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_get(url: str, timeout: float) -> tuple[str, str]:
    """(Server header, first 64 KB of the page). Ignores any system proxy."""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_tls()), _SameHostOnly())
    try:
        reply = opener.open(url, timeout=max(timeout, 2.0))
    except urllib.error.HTTPError as err:
        reply = err
    with reply:
        return clean(reply.headers.get("Server") or ""), reply.read(65536).decode("utf-8", "replace")


def web(dev: Device, timeout: float, port: int = 80, scheme: str = "http") -> None:
    server, page = http_get(f"{scheme}://{dev.ip}:{port}/", timeout)
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    dev.add("Web page", f"{scheme}://{dev.ip}:{port}/")
    dev.add("Web page title", html.unescape(title[1]) if title else "")
    dev.add("Web server", server)


def ignition(dev: Device, timeout: float, port: int = 8088) -> None:
    """Ignition's gateway info page, a list of Key=Value pairs."""
    _, page = http_get(f"http://{dev.ip}:{port}/system/gwinfo", timeout)
    info = dict(p.split("=", 1) for p in re.split(r"[;\r\n]+", page) if "=" in p)
    if "ContextStatus" not in info:
        return
    dev.kind = SERVER
    version = info.get("Version", "")
    dev.add("Service", f"Ignition gateway {version}".strip())
    dev.add("Ignition gateway name", info.get("PlatformName", ""))
    dev.add("Ignition redundancy", info.get("RedundancyStatus", ""))
    dev.add("Web page", f"http://{dev.ip}:{port}/")
    dev.project = dev.project or clean(info.get("PlatformName", ""))


# ---------------------------------------------------------------------- SNMP

def _ber(tag: int, body: bytes) -> bytes:
    size = len(body)
    head = bytes((size,)) if size < 0x80 else b"\x82" + struct.pack(">H", size)
    return bytes((tag,)) + head + body


def _ber_read(data: bytes, pos: int = 0) -> tuple[int, bytes, int]:
    tag, size = data[pos], data[pos + 1]
    pos += 2
    if size & 0x80:
        n = size & 0x7F
        size = int.from_bytes(data[pos:pos + n], "big")
        pos += n
    return tag, data[pos:pos + size], pos + size


SNMP_FIELDS = {1: "description", 5: "name", 6: "location"}


def snmp_request(community: str, version: int) -> bytes:
    oids = b"".join(_ber(0x30, _ber(6, bytes((0x2B, 6, 1, 2, 1, 1, n, 0))) + b"\x05\x00") for n in SNMP_FIELDS)
    pdu = _ber(0xA0, _ber(2, b"\x50") + _ber(2, b"\0") + _ber(2, b"\0") + _ber(0x30, oids))
    return _ber(0x30, _ber(2, bytes((version,))) + _ber(4, community.encode()) + pdu)


def parse_snmp(reply: bytes) -> dict[str, str]:
    _, body, _ = _ber_read(reply)
    pos = 0
    for _ in range(2):  # version, community
        _, _, pos = _ber_read(body, pos)
    _, pdu, _ = _ber_read(body, pos)
    pos = 0
    for _ in range(3):  # request id, error status, error index
        _, _, pos = _ber_read(pdu, pos)
    _, bindings, _ = _ber_read(pdu, pos)
    out, pos = {}, 0
    while pos < len(bindings):
        _, pair, pos = _ber_read(bindings, pos)
        _, oid, after = _ber_read(pair)
        tag, value, _ = _ber_read(pair, after)
        if tag == 4 and len(oid) == 8 and oid[6] in SNMP_FIELDS:
            out[SNMP_FIELDS[oid[6]]] = clean(value.decode("utf-8", "replace"))
    return out


def snmp(dev: Device, timeout: float, community: str = "public", port: int = 161) -> None:
    info = {}
    for version in (1, 0):  # SNMP v2c, then v1
        try:
            info = parse_snmp(udp_ask(dev.ip, port, snmp_request(community, version), timeout))
            break
        except TimeoutError:
            continue
    dev.add("SNMP description", info.get("description", ""))
    dev.add("SNMP location", info.get("location", ""))
    dev.add("SNMP name", info.get("name", ""))
    dev.fill(name=info.get("name", ""))


# --------------------------------------------------------------- Other names

def sql_server(dev: Device, timeout: float, port: int = 1434) -> None:
    reply = udp_ask(dev.ip, port, b"\x02", timeout)
    for instance in reply[3:].decode("latin-1").split(";;"):
        parts = instance.split(";")
        info = dict(zip(parts[::2], parts[1::2]))
        if info.get("InstanceName"):
            dev.add("Service", f"SQL Server {info['InstanceName']} ({info.get('Version', '?')})")
            dev.fill(name=info.get("ServerName", ""), kind=WINDOWS)


def ssh(dev: Device, timeout: float, port: int = 22) -> None:
    with socket.create_connection((dev.ip, port), timeout) as sock:
        sock.settimeout(max(timeout, 2.0))
        banner = clean(sock.recv(255).decode("latin-1"))
    if banner.startswith("SSH-"):
        dev.add("SSH", banner)


VNC = "Screen sharing (VNC)"
SPLASHTOP = "Splashtop"
TV = "TV / streaming device"


def vnc(dev: Device, timeout: float, port: int = 5900) -> None:
    with socket.create_connection((dev.ip, port), timeout) as sock:
        sock.settimeout(max(timeout, 2.0))
        if recv_exact(sock, 4) == b"RFB ":  # it greets first
            dev.add("Service", VNC)


def splashtop(dev: Device, timeout: float, port: int = 6783) -> None:
    if tcp_state(dev.ip, port, timeout) == "open":  # its port for direct local connections
        dev.add("Service", SPLASHTOP)


def television(dev: Device, timeout: float, samsung: int = 8001, roku: int = 8060, cast: int = 8008,
               samsung_tls: int = 8002, samsung_media: int = 9197) -> None:
    """Smart TVs and streaming boxes say who they are on their own small web pages."""
    def page(port: int, path: str, scheme: str = "http") -> str:
        if tcp_state(dev.ip, port, timeout) != "open":
            return ""
        try:
            return http_get(f"{scheme}://{dev.ip}:{port}{path}", timeout)[1]
        except (OSError, ValueError):
            return ""

    def parsed(text: str) -> dict:
        try:
            data = json.loads(text)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    name = model = vendor = ""
    device = parsed(page(samsung, "/api/v2/") or page(samsung_tls, "/api/v2/", "https")).get("device")
    if isinstance(device, dict) and ("Samsung" in str(device.get("type")) or device.get("modelName")):
        name, model, vendor = device.get("name"), device.get("modelName") or "Samsung TV", "Samsung"
    if not model:
        text = page(samsung_media, "/dmr")
        if "Samsung" in text and "MediaRenderer" in text:
            found = {key: html.unescape(m[1]) for key in ("friendlyName", "modelName")
                     if (m := re.search(rf"<{key}>([^<]*)</{key}>", text))}
            name, model, vendor = found.get("friendlyName"), found.get("modelName") or "Samsung TV", "Samsung"
    if not model:
        text = page(roku, "/query/device-info")
        if "<device-info" in text:
            def tag(key: str) -> str:
                match = re.search(rf"<{key}>([^<]*)</{key}>", text)
                return html.unescape(match[1]) if match else ""
            name = tag("user-device-name") or tag("friendly-device-name")
            model, vendor = tag("model-name") or "Roku", tag("vendor-name") or "Roku"
    if not model:
        info = parsed(page(cast, "/setup/eureka_info?options=detail&params=name,device_info"))
        about = info.get("device_info")
        if isinstance(about, dict):
            name = info.get("name")
            model, vendor = about.get("model_name") or "Google Cast device", about.get("manufacturer")
    if model:
        dev.kind = TV
        dev.fill(name=str(name or ""), model=str(model), vendor=str(vendor or ""))


CONSOLE = "Game console"
PHONE = "Phone / tablet"
XBOX_QUERY = bytes.fromhex("dd00000a0000" "00000000" "0008" "0000" "0002")


def parse_xbox(reply: bytes) -> str | None:
    """The console's name from a SmartGlass discovery answer; None if it is not one."""
    if reply[:2] != b"\xdd\x01" or len(reply) < 14:
        return None
    size = struct.unpack_from(">H", reply, 12)[0]
    return clean(reply[14:14 + size].decode("utf-8", "replace"))


def console(dev: Device, timeout: float, ps5: int = 9302, ps4: int = 987, xbox: int = 5050) -> None:
    """The 'who is there?' messages of the PlayStation and Xbox phone apps."""
    for port, version in ((ps5, "00030010"), (ps4, "00020020")):
        try:
            ask = f"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:{version}\n".encode()
            reply = udp_ask(dev.ip, port, ask, timeout).decode("utf-8", "replace")
        except OSError:
            continue
        info = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in reply.splitlines())}
        if info.get("host-type", "").upper() in ("PS4", "PS5"):
            dev.kind = CONSOLE
            dev.fill(name=info.get("host-name", ""), model=f"PlayStation {info['host-type'][-1]}", vendor="Sony")
            dev.add("Power", "Resting" if " 620 " in f" {reply.splitlines()[0]} " else "On")
            return
    try:
        name = parse_xbox(udp_ask(dev.ip, xbox, XBOX_QUERY, timeout))
    except OSError:
        return
    if name is not None:
        dev.kind = CONSOLE
        dev.fill(name=name, model="Xbox", vendor="Microsoft")


def apple_mobile(dev: Device, timeout: float, port: int = 62078) -> None:
    if tcp_state(dev.ip, port, timeout) == "open":  # iPhones and iPads sync over this
        dev.kind = PHONE
        dev.fill(model="iPhone or iPad", vendor="Apple")


def announced(dev: Device, timeout: float, heard: Heard) -> None:
    """What the device said when asked 'who is here?'."""
    facts = heard.facts
    model = facts.get("_googlecast.md") or facts.get("_airplay.model") or ""
    name = facts.get("_googlecast.fn") or facts.get("_amzn-wplay.n") or next(
        (heard.names[s] for s in ("_androidtvremote2", "_airplay", "_viziocast") if s in heard.names), "")
    vendor = facts.get("_airplay.manufacturer", "")
    television = heard.dial or bool(heard.services & {"_googlecast", "_androidtvremote2", "_amzn-wplay", "_viziocast"})
    if "_amzn-wplay" in heard.services:
        vendor = vendor or "Amazon"
    if "_airplay" in heard.services:  # Macs and iPads announce this as well as TVs
        television = television or not re.match(r"Mac|iMac|iPad|iPhone|AudioAccessory", model)
    phone = "_apple-mobdev2" in heard.services or re.match(r"iPad|iPhone", model)
    for address in heard.pages:
        try:
            page = http_get(address, timeout)[1]
        except (OSError, ValueError):
            continue

        def tag(key: str) -> str:
            match = re.search(rf"<{key}>([^<]*)</{key}>", page)
            return html.unescape(match[1]) if match else ""
        name, vendor = name or tag("friendlyName"), vendor or tag("manufacturer")
        model = model or " ".join(filter(None, (tag("modelName"), tag("modelNumber"))))
        dev.add("Describes itself as", " / ".join(filter(None, (tag("friendlyName"), tag("manufacturer"),
                                                                tag("modelName")))))
        if "Samsung" in vendor and "MediaRenderer" in tag("deviceType"):
            television = True
        if "InternetGatewayDevice" in tag("deviceType"):
            dev.kind = "Router / firewall"
        elif re.search(r"\bTV\b|webOS|BRAVIA|television", f"{name} {model} {tag('modelDescription')}", re.I):
            television = True
    if dev.kind == UNKNOWN and (phone or television):
        dev.kind = PHONE if phone else TV
        vendor = vendor or ("Apple" if phone else "")
        model = model or ("iPhone or iPad" if phone else "")
    dev.fill(name=name, model=model, vendor=vendor)


def home_devices(dev: Device, timeout: float, heard: Heard | None = None) -> None:
    """Only for what nothing else recognised, and never for industrial makers."""
    if hint(dev.mac_vendor) == INDUSTRIAL:
        return
    for ask in (television, console):
        if dev.kind == UNKNOWN:
            ask(dev, timeout)
    if heard:
        announced(dev, timeout, heard)
    if dev.kind == UNKNOWN:
        apple_mobile(dev, timeout)


SAMSUNG = "Samsung device"
HOME_PORTS = (8001, 8002, 9197, 8060, 8008, 62078)


def second_look(dev: Device, heard: Heard, patience: float = 4.0, ports: tuple[int, ...] = HOME_PORTS) -> None:
    """For what stayed unidentified: a dozing TV can take seconds to answer."""
    if hint(dev.mac_vendor) == INDUSTRIAL:
        return
    dev.kind = UNKNOWN
    states = {port: tcp_state(dev.ip, port, patience) for port in ports}
    if "open" in states.values():
        for step in (television, apple_mobile):
            if dev.kind == UNKNOWN:
                step(dev, patience)
    if dev.kind == UNKNOWN:
        announce.ask(dev.ip, patience, heard)
        announced(dev, patience, heard)
    if (dev.kind == UNKNOWN and dev.mac_vendor.startswith("Samsung Electronics")
            and any(states.get(port) == "open" for port in (8001, 8002, 9197))):
        dev.kind = TV  # some only give their details to devices they know
        dev.fill(model="Samsung TV")
    classify(dev)
    if dev.kind in (UNKNOWN, SAMSUNG):
        words = {"open": "open", "closed": "refused", "silent": "no answer"}
        dev.add("Home device check", ", ".join(f"{port} {words[state]}" for port, state in states.items()))


def dns_name(dev: Device) -> None:
    try:
        name = socket.gethostbyaddr(dev.ip)[0]
    except OSError:
        return
    if name and name != dev.ip:
        dev.add("DNS name", name)
        dev.fill(name=name.split(".")[0])


# (pattern over everything the device said, kind). First match wins.
INDUSTRIAL = "Industrial device"
HINTS = [
    (r"\bVizio|\bRoku\b|\bTCL\b|Hisense|Skyworth", TV),
    (r"Nintendo|Sony Interactive|Valve Corp", CONSOLE),
    (r"\biPhone|\biPad|\bGalaxy[- ](S|A|Z|Note|Tab)|\bPixel[- ]?\d|^android[-_]|OnePlus|Motorola Mobility", PHONE),
    (r"iDRAC|Integrated Lights-Out|\biLO\b|IMM2|XClarity", "Server management card"),
    (r"VMware ESX|ESXi|Proxmox|Hyper-V", SERVER),
    (r"JetDirect|LaserJet|OfficeJet|printer|Zebra|Lexmark|Kyocera|Ricoh|Xerox|Brother NC|imageRUNNER|Videojet|Markem",
     "Printer"),
    (r"Stratix|Catalyst|Cisco IOS|IOS-XE|NX-OS|ProCurve|Aruba.*switch|Hirschmann|EDS-\w+|N-Tron|Juniper.*\bex|switch",
     "Network switch"),
    (r"FortiGate|Fortinet|SonicWall|Palo Alto|pfSense|Adaptive Security Appliance|firewall|MikroTik|Ewon|router",
     "Router / firewall"),
    (r"access point|\bUniFi|AIR-(C|L)?AP|Aironet", "Wireless access point"),
    (r"American Power|\bAPC\b|Eaton.*UPS|\bUPS\b|Tripp Lite", "UPS / power"),
    (r"\bRing LLC|\bRing(Pro|Doorbell|Stick\w*|Cam|Spotlight\w*|Floodlight\w*)?-[0-9a-f]{2,}\b|Blink by Amazon|\bWyze|"
     r"Arlo Tech|Reolink|Amcrest|Ezviz|\bLorex Tech", "Camera"),
    (r"Hikvision|\bAXIS\b|Dahua|IP ?camera|Network Camera", "Camera"),
    (r"PanelView|Red Lion|\bHMI\b|Magelis|Maple Systems|C-more", "HMI"),
    (r"Synology|QNAP|DiskStation|TrueNAS", "File server (Linux / NAS)"),
    (r"Moxa|Lantronix|Digi (One|Connect)|Anybus", "Serial / protocol gateway"),
    (r"Mitsubishi Electric|Rockwell|Allen-Brad|Siemens AG|Schneider|Telemecanique|Omron|Beckhoff|WAGO|Phoenix Contact"
     r"|AutomationDirect|Host Engineering|FACTS Engineering|JTEKT Electronics|ifm electronic",
     INDUSTRIAL),
    (r"Amazon Technologies|Nest Labs|\becobee|\bSonos,? Inc|Signify|Philips Lighting|Tuya Smart|Espressif|"
     r"iRobot Corp|SimpliSafe|Chamberlain Group|Resideo|Belkin", "Smart home device"),
    (r"^Apple, Inc", "Apple device"),
    (r"Linux|Ubuntu|Debian|OpenSSH", "Linux device"),
]


def hint(text: str) -> str:
    return next((kind for pattern, kind in HINTS if text and re.search(pattern, text, re.I)), "")


def classify(dev: Device) -> None:
    """Last resort: judge from descriptions, page titles and the MAC maker."""
    described = {label: value for label, value in reversed(dev.details)}
    model = described.get("SNMP description") or described.get("Web page title") or ""
    if dev.kind == UNKNOWN:
        said = " | ".join(v for k, v in dev.details if k not in ("SNMP location", "Web page"))
        for text in (said, dev.mac_vendor):
            if kind := hint(text):
                dev.kind = kind
                break
    if dev.kind == UNKNOWN and dev.mac_vendor == PRIVATE_MAC and all(k == "DNS name" for k, _ in dev.details):
        dev.kind = "Probably a phone or tablet"
        dev.add("Why", "It hides its real network card address and answers no questions, as phones do")
    if dev.kind == UNKNOWN and dev.mac_vendor.startswith("Samsung Electronics"):
        dev.kind = SAMSUNG
        dev.add("Why", "Made by Samsung, but it did not say what it is: a TV in standby, a phone or an appliance")
    if dev.kind == WINDOWS and (re.search(r"SRV|SERVER|SVR", dev.name, re.I)
                                or any(v.startswith("SQL Server") for _, v in dev.details)):
        dev.kind = SERVER
    if re.search(r"\bRing LLC", dev.mac_vendor) and dev.kind == "Camera":
        dev.fill(model="Ring camera or doorbell")
    dev.fill(model=model)


def probe(dev: Device, timeout: float, community: str, heard: Heard | None = None) -> None:
    steps = [
        lambda: netbios(dev, timeout),
        lambda: smb(dev, timeout),
        lambda: snmp(dev, timeout, community) if community else None,
        lambda: rdp(dev, timeout),
        lambda: ignition(dev, timeout),
        lambda: sql_server(dev, timeout),
        lambda: web(dev, timeout),
        lambda: web(dev, timeout, 443, "https"),
        lambda: ssh(dev, timeout),
        lambda: vnc(dev, timeout),
        lambda: splashtop(dev, timeout),
        lambda: home_devices(dev, timeout, heard),
    ]
    for step in steps:
        try:
            step()
        except Exception:  # noqa: BLE001 - replies are untrusted; one bad one must not end the scan
            continue
