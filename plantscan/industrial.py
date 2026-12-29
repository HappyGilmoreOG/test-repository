"""Industrial probes: EtherNet/IP (Allen-Bradley), Modbus (Modicon), Siemens S7,
Mitsubishi MELSEC, AutomationDirect, ifm IO-Link masters.

Every request here is a read of identification data. Nothing writes to a
device, changes its mode, or opens an I/O connection.
"""

from __future__ import annotations

import json
import re
import socket
import struct

from pycomm3.cip.status_info import PRODUCT_TYPES, VENDORS

from .model import PLC, Device, clean
from .net import recv_exact, tcp_state, udp_ask
from .office import http_get

# --------------------------------------------------------------- EtherNet/IP

CIP_KINDS = {
    0x02: "Drive", 0x13: "Drive", 0x25: "Drive", 0x2D: "Drive", 0x2E: "Drive",
    0x07: "I/O", 0x23: "I/O", 0x2A: "I/O", 0x31: "I/O",
    0x03: "Motor control", 0x15: "Motor control", 0x16: "Motor control", 0x17: "Motor control",
    0x0C: "Communication module", 0x0E: PLC, 0x18: "HMI", 0x2C: "Network switch",
    0x1B: "Valve", 0x24: "Flow meter", 0x1A: "Flow meter", 0x27: "Flow meter",
}
# These speak the older PCCC command set and keep no Logix controller name.
PCCC_MODELS = re.compile(r"\b(1761|1762|1763|1764|1766|1747|1785)-", re.I)
AUTOMATIONDIRECT_PLCS = re.compile(r"\bP[123][A-Z]?-|Productivity|CLICK|\bC[02]-|\bBRX|\bBX-|Do-?more", re.I)
CHASSIS_MODELS = re.compile(r"\b(1756|1768)-", re.I)


class CIPError(Exception):
    def __init__(self, status: int, extended: int = 0):
        super().__init__(f"CIP status {status:#04x}/{extended:#06x}")
        self.status, self.extended = status, extended


def _encap(command: int, session: int = 0, data: bytes = b"") -> bytes:
    return struct.pack("<HHII8sI", command, len(data), session, 0, b"plantscn", 0) + data


def parse_identity(data: bytes) -> dict:
    """Identity object attributes 1-7, as sent by Get_Attributes_All."""
    vendor, dtype, code, major, minor, status, serial, size = struct.unpack_from("<HHHBBHIB", data)
    return {
        "vendor": "Allen-Bradley" if vendor == 1 else VENDORS.get(vendor, f"Vendor #{vendor}"),
        "type": dtype,
        "code": code,
        "revision": f"{major & 0x7F}.{minor:03d}",
        "serial": f"{serial:08X}",
        "name": clean(data[15:15 + size].decode("latin-1")),
    }


def parse_list_identity(reply: bytes) -> dict | None:
    if len(reply) < 30 or struct.unpack_from("<H", reply)[0] != 0x63:
        return None
    count, item, size = struct.unpack_from("<HHH", reply, 24)
    if not count or item != 0x0C:
        return None
    # Skip the encapsulation version (2) and socket address (16).
    return parse_identity(reply[30 + 18:30 + size])


class CIPSession:
    def __init__(self, ip: str, port: int, timeout: float):
        self.sock = socket.create_connection((ip, port), timeout)
        self.sock.settimeout(max(timeout, 3.0))
        self.session = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            if self.session:
                self.sock.sendall(_encap(0x66, self.session))
        except OSError:
            pass
        self.sock.close()

    def _ask(self, command: int, data: bytes = b"") -> bytes:
        self.sock.sendall(_encap(command, self.session, data))
        header = recv_exact(self.sock, 24)
        return header + recv_exact(self.sock, struct.unpack_from("<H", header, 2)[0])

    def identity(self) -> dict | None:
        return parse_list_identity(self._ask(0x63))

    def register(self) -> None:
        reply = self._ask(0x65, struct.pack("<HH", 1, 0))
        self.session = struct.unpack_from("<I", reply, 4)[0]

    def request(self, service: int, cls: int, data: bytes = b"", slot: int | None = None) -> bytes:
        """Unconnected request to instance 1 of a class, optionally in another slot."""
        msg = struct.pack("<BBBBBB", service, 2, 0x20, cls, 0x24, 1) + data
        if slot is not None:
            # Unconnected Send, giving the module about 1 s (tick 2^5 ms x 32).
            pad = b"\0" if len(msg) % 2 else b""
            msg = (b"\x52\x02\x20\x06\x24\x01\x05\x20" + struct.pack("<H", len(msg)) + msg + pad
                   + struct.pack("<BBBB", 1, 0, 1, slot))
        reply = self._ask(0x6F, struct.pack("<IHHHHHH", 0, 5, 2, 0, 0, 0xB2, len(msg)) + msg)
        if struct.unpack_from("<I", reply, 8)[0]:
            raise CIPError(0xFF)
        body = reply[24 + 16:]
        status, extra = body[2], body[3]
        if status:
            raise CIPError(status, struct.unpack_from("<H", body, 4)[0] if extra else 0)
        return body[4 + 2 * extra:]

    def controller_name(self, slot: int | None = None) -> str:
        """The controller name in Studio 5000, normally the project's name."""
        data = self.request(0x01, 0x64, slot=slot)
        size = struct.unpack_from("<H", data)[0]
        return clean(data[2:2 + size].decode("latin-1"))

    def pccc_processor(self) -> str:
        """SLC / MicroLogix diagnostic status: catalog or processor name."""
        requester = struct.pack("<BHI", 7, 0x1337, 0x504C5343)
        reply = self.request(0x4B, 0x67, requester + b"\x06\x00\x01\x00\x03")
        pccc = reply[reply[0]:]
        if pccc[1]:
            raise CIPError(pccc[1])
        return clean(pccc[4:][5:16].decode("latin-1"))


def _quiet(call, *args, **kwargs):
    """The value, or '' if this device does not support the question."""
    try:
        return call(*args, **kwargs)
    except (OSError, CIPError, struct.error, IndexError):
        return ""


def _walk_chassis(cip: CIPSession, dev: Device) -> None:
    controllers = []
    for slot in range(17):
        try:
            module = parse_identity(cip.request(0x01, 0x01, slot=slot))
        except CIPError as err:
            if err.extended in (0x0311, 0x0312, 0x0315):  # past the end of the chassis
                break
            continue  # empty slot
        except (struct.error, IndexError):
            continue
        except OSError:
            break
        text = f"{module['name']}  (fw {module['revision']}, s/n {module['serial']})"
        if module["type"] == 0x0E:
            project = _quiet(cip.controller_name, slot=slot)
            controllers.append((module, project))
            text += f"  project: {project}" if project else ""
        dev.add(f"Slot {slot}", text)
    if controllers:
        dev.add("Network card", f"{dev.model} (fw {dev.firmware}, s/n {dev.serial})")
        dev.kind = PLC
        dev.model = ", ".join(m["name"] for m, _ in controllers)
        dev.project = ", ".join(p for _, p in controllers if p)
        dev.firmware = ", ".join(m["revision"] for m, _ in controllers)
        dev.serial = ", ".join(m["serial"] for m, _ in controllers)
    elif any(label.startswith("Slot ") for label, _ in dev.details):
        dev.kind = "Remote I/O rack"


def ethernet_ip(dev: Device, timeout: float, port: int = 44818) -> bool:
    identity, cip = None, None
    try:
        cip = CIPSession(dev.ip, port, timeout)
    except OSError:
        pass
    try:
        if cip:
            identity = _quiet(cip.identity)
        if not identity:
            try:
                identity = parse_list_identity(udp_ask(dev.ip, port, _encap(0x63), timeout))
            except (OSError, struct.error):
                pass
        if not identity:
            return False
        kind = CIP_KINDS.get(identity["type"], "Industrial device")
        if AUTOMATIONDIRECT_PLCS.search(identity["name"]) and re.search(
                "automationdirect|facts eng", identity["vendor"], re.I):
            kind = PLC  # these may call themselves adapters
        dev.ot_identified = True
        dev.kind = kind
        dev.model, dev.vendor = identity["name"], identity["vendor"]
        dev.firmware, dev.serial = identity["revision"], identity["serial"]
        dev.add("Found with", "EtherNet/IP")
        dev.add("Device type", PRODUCT_TYPES.get(identity["type"], f"#{identity['type']}"))
        dev.add("Product code", identity["code"])

        if cip and kind in (PLC, "Communication module"):
            try:
                cip.register()
            except (OSError, struct.error):
                return True
            if PCCC_MODELS.search(dev.model):
                dev.kind = PLC
                dev.add("Processor reports", _quiet(cip.pccc_processor))
            elif kind == PLC:
                # Some answer directly, some only through the virtual backplane.
                dev.project = _quiet(cip.controller_name) or _quiet(cip.controller_name, slot=0)
            elif CHASSIS_MODELS.search(dev.model):
                _walk_chassis(cip, dev)
        return True
    finally:
        if cip:
            cip.__exit__()


# -------------------------------------------------------------------- Modbus

MODBUS_OBJECTS = {0: "Vendor", 1: "Product code", 2: "Revision", 3: "Vendor URL",
                  4: "Product name", 5: "Model name", 6: "Application name"}


class ModbusException(Exception):
    pass


def _modbus(sock: socket.socket, unit: int, pdu: bytes) -> bytes:
    sock.sendall(struct.pack(">HHHB", 1, 0, len(pdu) + 1, unit) + pdu)
    _, protocol, length, _ = struct.unpack(">HHHB", recv_exact(sock, 7))
    if protocol or not 2 <= length <= 1024:
        raise ValueError("not Modbus")
    reply = recv_exact(sock, length - 1)
    if reply[0] == pdu[0] | 0x80:
        raise ModbusException(reply[1] if len(reply) > 1 else 0)
    if reply[0] != pdu[0]:
        raise ValueError("not Modbus")
    return reply


def parse_modbus_id(reply: bytes) -> dict[int, str]:
    objects, pos = {}, 7
    for _ in range(reply[6]):
        key, size = reply[pos], reply[pos + 1]
        objects[key] = clean(reply[pos + 2:pos + 2 + size].decode("latin-1"))
        pos += 2 + size
    return objects


def _printable(data: bytes, least: int = 4) -> list[str]:
    return [clean(m.decode()) for m in re.findall(rb"[\x20-\x7e]{%d,}" % least, data)]


def modbus(dev: Device, timeout: float, port: int = 502) -> bool:
    if tcp_state(dev.ip, port, timeout) != "open":
        return False
    objects: dict[int, str] = {}
    answered = None
    report = b""
    for unit in (0, 255, 1):
        # A fresh connection each time: some devices hang up on a bad unit id.
        try:
            with socket.create_connection((dev.ip, port), timeout) as sock:
                sock.settimeout(max(timeout, 2.0))
                for level in (2, 1):  # "regular" has the names, "basic" is the minimum
                    try:
                        objects = parse_modbus_id(_modbus(sock, unit, bytes((0x2B, 0x0E, level, 0))))
                        answered = unit
                        break
                    except ModbusException as err:
                        if err.args[0] in (0x0A, 0x0B):  # gateway: nothing at this unit
                            break
                        answered = unit
                if answered is not None and not objects:
                    try:
                        report = _modbus(sock, unit, b"\x11")[2:]
                    except ModbusException:
                        pass
        except (OSError, ValueError, IndexError, struct.error):
            pass
        if answered is not None:
            break
    if answered is None:
        dev.add("Open port", f"{port} (Modbus port, but no answer to an identity request)")
        return False

    dev.add("Found with", "Modbus TCP")
    dev.fill(kind="Modbus device")
    for key, value in objects.items():
        dev.add(f"Modbus {MODBUS_OBJECTS.get(key, f'object {key}').lower()}", value)
    for text in _printable(report):
        dev.add("Modbus server id", text)
    dev.fill(vendor=objects.get(0, ""), firmware=objects.get(2, ""), project=objects.get(6, ""),
             model=objects.get(5) or objects.get(4) or objects.get(1) or "")
    dev.ot_identified = bool(dev.model)
    if re.search(r"schneider|modicon|telemecanique|square d", dev.vendor + dev.mac_vendor, re.I):
        _modicon(dev, timeout, port, answered)
    return True


def parse_modicon_project(frame: bytes) -> tuple[str, str]:
    """(name, last modified) from a whole 'read project information' reply."""
    name = clean(frame[49:].split(b"\0", 1)[0].decode("latin-1"))
    sec, minute, hour, day, month, year = struct.unpack_from("<BBBBBH", frame, 37)
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and 1990 <= year < 2100):
        return name, ""
    return name, f"{year}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:{sec:02d}"


def _modicon(dev: Device, timeout: float, port: int, unit: int) -> None:
    """Unity-era Modicon CPUs (M340, M580, Quantum, Premium) also give their
    CPU model and project name. Older 984 / Concept CPUs just refuse."""
    try:
        with socket.create_connection((dev.ip, port), timeout) as sock:
            sock.settimeout(max(timeout, 2.0))
            ident = _modbus(sock, unit, b"\x5a\x00\x02")
            if len(ident) < 3 or ident[2] != 0xFE:
                return
            dev.kind = PLC
            cpu = max(_printable(ident[3:]), key=len, default="")
            if cpu:
                if dev.model and dev.model != cpu:
                    dev.add("Network module", dev.model)
                dev.model, dev.ot_identified = cpu, True
            info = _modbus(sock, unit, b"\x5a\x00\x03\x00")
            if info[2] == 0xFE:
                name, modified = parse_modicon_project(b"\0" * 7 + info)
                dev.fill(project=name)
                dev.add("Project last modified", modified)
    except (OSError, ValueError, IndexError, struct.error, ModbusException):
        pass


# ---------------------------------------------------------------- Siemens S7

def _tpkt(payload: bytes) -> bytes:
    return struct.pack(">BBH", 3, 0, len(payload) + 4) + payload


def _tpkt_ask(sock: socket.socket, payload: bytes) -> bytes:
    sock.sendall(_tpkt(payload))
    version, _, length = struct.unpack(">BBH", recv_exact(sock, 4))
    if version != 3 or length < 7:
        raise ValueError("not ISO-on-TCP")
    return recv_exact(sock, length - 4)


def parse_szl(reply: bytes) -> dict[int, bytes]:
    """System status list reply (after TPKT) -> {record index: record data}."""
    if reply[3] != 0x32:
        raise ValueError("not S7")
    params = struct.unpack_from(">H", reply, 9)[0]
    start = 3 + 10 + params
    if reply[start] != 0xFF:
        return {}
    size, count = struct.unpack_from(">HH", reply, start + 8)
    records = {}
    for n in range(count):
        record = reply[start + 12 + n * size:start + 12 + (n + 1) * size]
        if size > 2 and len(record) == size:
            records[struct.unpack_from(">H", record)[0]] = record[2:]
    return records


def siemens_s7(dev: Device, timeout: float, port: int = 102) -> bool:
    def text(raw: bytes) -> str:
        return clean(raw.split(b"\0", 1)[0].decode("latin-1"))

    if tcp_state(dev.ip, port, timeout) != "open":
        return False
    for tsap in (0x0102, 0x0100, 0x0101):  # S7-300/400, then S7-1200/1500 slots
        try:
            with socket.create_connection((dev.ip, port), timeout) as sock:
                sock.settimeout(max(timeout, 2.0))
                hello = _tpkt_ask(sock, bytes.fromhex("11e00000000100c0010ac1020100c202")
                                  + struct.pack(">H", tsap))
                if hello[1] != 0xD0:
                    continue
                setup = _tpkt_ask(sock, bytes.fromhex("02f08032010000000000080000f0000001000101e0"))
                if setup[3] != 0x32:
                    return False

                def szl(ident: int) -> dict[int, bytes]:
                    try:
                        return parse_szl(_tpkt_ask(sock, bytes.fromhex(
                            "02f080320700000000000800080001120411440100ff090004")
                            + struct.pack(">HH", ident, 0)))
                    except (OSError, ValueError, IndexError, struct.error):
                        return {}

                hardware, names = szl(0x0011), szl(0x001C)
        except (OSError, ValueError, IndexError, struct.error):
            continue
        dev.kind, dev.ot_identified = PLC, True
        dev.fill(vendor="Siemens")
        dev.add("Found with", "Siemens S7")
        order = text(hardware.get(1, b"")[:20])
        cpu = text(names.get(7, b""))
        dev.fill(model=" ".join(filter(None, (cpu, order))) or "S7 controller",
                 project=text(names.get(1, b"")), serial=text(names.get(5, b"")[:24]))
        firmware = hardware.get(7, b"")
        if len(firmware) >= 26 and firmware[22:23] == b"V":
            dev.fill(firmware="V" + ".".join(str(b) for b in firmware[23:26]))
        dev.add("CPU name", text(names.get(2, b"")))
        dev.add("Plant designation", text(names.get(3, b"")))
        return True
    return False


# --------------------------------------------------------- Mitsubishi MELSEC

MELSOFT_PORT = 5007  # the programming software's own port, fixed by Mitsubishi
# SLMP / MC protocol has no fixed port: the programmer picks it in GX Works.
# These common picks are tried only on hardware made by Mitsubishi.
SLMP_PORTS = (5000, 5001, 5002, 5003, 5006, 5010, 1025, 2000)

MELSOFT_CPU = bytes.fromhex("57000000001111070000ffff030000fe03000014001c080a08"
                            "0000000000000004" "0101" "010000000001")
SLMP_CPU = bytes.fromhex("500000ffff03000600100001010000")  # 3E frame, command 0101h
SLMP_CPU_ASCII = b"500000FF03FF00000C001001010000"


def parse_melsoft(reply: bytes) -> str:
    return clean(reply[41:57].split(b"\0", 1)[0].decode("latin-1")) if reply[:1] == b"\xd7" else ""


def parse_slmp(reply: bytes) -> str:
    if reply[:2] == b"\xd0\x00" and reply[9:11] == b"\0\0":
        return clean(reply[11:27].decode("latin-1"))
    if reply[:4] == b"D000" and reply[18:22] == b"0000":
        return clean(reply[22:38].decode("latin-1"))
    return ""


def melsec(dev: Device, timeout: float, ports: tuple[int, ...] | None = None) -> bool:
    if ports is None:
        ours = "mitsubishi electric" in dev.mac_vendor.lower()
        ports = (MELSOFT_PORT, *(SLMP_PORTS if ours else ()))
    for port in ports:
        if tcp_state(dev.ip, port, timeout) != "open":
            continue
        for label, ask, parse in (("MELSOFT", MELSOFT_CPU, parse_melsoft), ("SLMP", SLMP_CPU, parse_slmp),
                                  ("SLMP (ASCII)", SLMP_CPU_ASCII, parse_slmp)):
            if label == "MELSOFT" and port in SLMP_PORTS:
                continue
            try:
                with socket.create_connection((dev.ip, port), timeout) as sock:
                    sock.settimeout(max(timeout, 1.5))
                    sock.sendall(ask)
                    model = parse(sock.recv(1024))
            except OSError:
                continue
            if model:
                dev.kind, dev.model, dev.ot_identified = PLC, model, True
                dev.vendor = "Mitsubishi Electric"
                dev.add("Found with", f"Mitsubishi {label}, port {port}")
                return True
    return False


# ---------------------------------------------------------- AutomationDirect

# Both are the "who is there?" messages of the vendor's own software. Only
# these known requests are used: other command numbers can change settings.
HAP_QUERY = bytes.fromhex("484150f805a550010005")  # Host Engineering, UDP 28784
CLICK_QUERY = bytes.fromhex("4b4f50000100edd5040045016680")  # CLICK, UDP 25425
AUTOMATIONDIRECT_MACS = re.compile("host engineering|facts engineering|automationdirect|jtekt electronics", re.I)


def host_engineering(dev: Device, timeout: float, port: int = 28784) -> bool:
    """Do-more, BRX, and the Ethernet modules of DirectLOGIC PLCs."""
    reply = udp_ask(dev.ip, port, HAP_QUERY, timeout)
    if reply[:3] != b"HAP":
        return False
    dev.kind, dev.vendor = PLC, dev.vendor or "AutomationDirect"
    dev.fill(model="Do-more / BRX / DirectLOGIC")
    dev.add("Found with", "Host Engineering protocol (exact model is not in the reply)")
    if len(reply) >= 22 and reply[-5:-1] == socket.inet_aton(dev.ip):
        dev.fill(mac=":".join(f"{b:02X}" for b in reply[-13:-7]))
    dev.add("Raw reply", reply.hex())
    return True


def click_registers(dev: Device, timeout: float, port: int = 502) -> bool:
    """CLICK keeps its own address and firmware version in system data (SD)
    registers. Finding this device's address there proves it is a CLICK."""
    def sd(sock: socket.socket, first: int, count: int) -> tuple[int, ...]:
        reply = _modbus(sock, 0, struct.pack(">BHH", 3, 0xF000 + first - 1, count))
        return struct.unpack(f">{count}H", reply[2:2 + 2 * count])

    try:
        with socket.create_connection((dev.ip, port), timeout) as sock:
            sock.settimeout(max(timeout, 2.0))
            if ".".join(map(str, sd(sock, 80, 4))) != dev.ip:
                return False
            minor, major = sd(sock, 5, 2)
            dev.firmware = f"{major}.{minor:02d}"
    except (OSError, ValueError, IndexError, struct.error, ModbusException):
        return False
    return True


def automation_direct(dev: Device, timeout: float, hap_port: int = 28784, click_port: int = 25425,
                      modbus_port: int = 502) -> bool:
    # The network card's maker is only visible on the local network. Ask when
    # it fits or is not known; leave everybody else's devices alone.
    maker = dev.mac_vendor
    if maker and not AUTOMATIONDIRECT_MACS.search(maker):
        return False
    try:
        if host_engineering(dev, timeout, hap_port):
            return True
    except OSError:
        pass
    try:
        click = udp_ask(dev.ip, click_port, CLICK_QUERY, timeout)[:3] == b"KOP"
    except OSError:
        click = False
    if click or "jtekt" in maker.lower():
        click = click_registers(dev, timeout, modbus_port) or click
    if click:
        dev.kind, dev.vendor, dev.model = PLC, "AutomationDirect", "CLICK"
        dev.add("Found with", "CLICK (exact CPU model is not in the reply)")
        return True
    if "facts engineering" in maker.lower():
        dev.kind, dev.vendor = PLC, "AutomationDirect"
        dev.fill(model="Productivity (probably)")
        dev.add("Found with", "Network card made by FACTS Engineering, who design the Productivity PLCs")
        return True
    return False


# -------------------------------------------------------- ifm IO-Link masters

IOT_CORE_OK = (200, 230, 231, 232, 233)  # the 23x codes are "OK, but..." remarks
IOT_CORE_NO_DEVICE = 503


def ifm_io_link(dev: Device, timeout: float, port: int = 80) -> bool:
    """The master's own web interface (IoT Core). Only its 'getdata' reads are used."""
    maker = f"{dev.vendor} {dev.mac_vendor}".strip()
    if maker and not re.search(r"\bifm\b", maker, re.I) or tcp_state(dev.ip, port, timeout) != "open":
        return False

    def read(path: str) -> tuple[int, str]:
        """(code, value); code 0 when the answer makes no sense."""
        try:
            _, body = http_get(f"http://{dev.ip}:{port}/{path}/getdata", timeout)
            reply = json.loads(body)
            return int(reply["code"]), clean(str((reply.get("data") or {}).get("value", "")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return 0, ""

    def text(path: str) -> str:
        code, value = read(path)
        return value if code in IOT_CORE_OK else ""

    product = text("deviceinfo/productcode")
    if not product:
        return False
    dev.kind, dev.model, dev.ot_identified = "IO-Link master", product, True
    dev.vendor = text("deviceinfo/vendor") or "ifm electronic"
    dev.serial = text("deviceinfo/serialnumber") or dev.serial
    dev.firmware = text("deviceinfo/swrevision") or dev.firmware
    dev.add("Found with", "ifm IoT Core")
    dev.add("Fieldbus", text("deviceinfo/fieldbustype"))
    tag = text("devicetag/applicationtag")
    dev.add("Application tag", tag)
    if tag != product:  # the factory setting is just the model
        dev.fill(name=tag)
    for number in range(1, 9):
        base = f"iolinkmaster/port[{number}]/iolinkdevice"
        code, name = read(f"{base}/productname")
        if code == IOT_CORE_NO_DEVICE or code in IOT_CORE_OK and not name:
            dev.add(f"Port {number}", "No IO-Link device")
        elif code in IOT_CORE_OK:
            serial, label = text(f"{base}/serial"), text(f"{base}/applicationspecifictag").strip("* ")
            dev.add(f"Port {number}", name + (f", s/n {serial}" if serial else "") + (f", tag {label}" if label else ""))
        else:  # this master has no such port
            break
    return True


def probe(dev: Device, timeout: float) -> None:
    if ethernet_ip(dev, timeout):
        if re.search(r"\bifm\b", dev.vendor, re.I):
            ifm_io_link(dev, timeout)
        return
    if ifm_io_link(dev, timeout) or siemens_s7(dev, timeout) or melsec(dev, timeout):
        return
    modbus(dev, timeout)
    if not dev.ot_identified:
        automation_direct(dev, timeout)
