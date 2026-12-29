"""Small stand-ins for plant devices, so scans can be tested without a plant."""

from __future__ import annotations

import socket
import struct
import threading

from plantscan.net import recv_exact


def serve_tcp(handler, ip="127.0.0.1", port=0) -> int:
    server = socket.create_server((ip, port))

    def client(sock):
        with sock:
            try:
                handler(sock)
            except OSError:
                pass

    def loop():
        while True:
            threading.Thread(target=client, args=(server.accept()[0],), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return server.getsockname()[1]


def serve_udp(answer, ip="127.0.0.1", port=0) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((ip, port))

    def loop():
        while True:
            data, peer = sock.recvfrom(4096)
            if reply := answer(data):
                sock.sendto(reply, peer)

    threading.Thread(target=loop, daemon=True).start()
    return sock.getsockname()[1]


def identity(name: str, dtype: int, vendor=1, major=33, minor=11, serial=0x00C0FFEE) -> bytes:
    return (struct.pack("<HHHBBHIB", vendor, dtype, 166, major, minor, 0x30, serial, len(name))
            + name.encode())


def logix(front: bytes, slots: dict[int, tuple[bytes, str]] | None = None, name="", pccc="", seen=None):
    """An EtherNet/IP device; slots = {slot: (identity, controller name)}."""
    slots = slots or {}

    def cip(msg: bytes, own: bytes, project: str) -> bytes:
        service, cls = msg[0], msg[3]
        if seen is not None:
            seen.append((service, cls))
        if service == 0x52:
            size = struct.unpack_from("<H", msg, 8)[0]
            inner, slot = msg[10:10 + size], msg[10 + size + size % 2 + 3]
            if slot in slots:
                return cip(inner, *slots[slot])
            return struct.pack("<BBBBH", 0xD2, 0, 1, 1, 0x0204 if slot < 7 else 0x0312)
        if (service, cls) == (1, 1):
            return bytes((0x81, 0, 0, 0)) + own
        if (service, cls) == (1, 0x64) and project:
            return bytes((0x81, 0, 0, 0)) + struct.pack("<H", len(project)) + project.encode()
        if (service, cls) == (0x4B, 0x67) and pccc:
            return (bytes((0xCB, 0, 0, 0)) + msg[6:13] + b"\x46\x00\x01\x00"
                    + b"\x00\xee\x34\x5b\x21" + pccc.ljust(11).encode() + b"\0" * 8)
        return bytes((service | 0x80, 0, 5, 0))

    def handler(sock):
        while True:
            head = recv_exact(sock, 24)
            command, size, session = struct.unpack_from("<HHI", head)
            data = recv_exact(sock, size)
            if command == 0x63:
                item = struct.pack("<H16s", 1, b"") + front + b"\x03"
                data = struct.pack("<HHH", 1, 0x0C, len(item)) + item
            elif command == 0x65:
                session = 0x1234
            elif command == 0x6F:
                assert session == 0x1234
                reply = cip(data[16:], front, name)
                data = struct.pack("<IHHHHHH", 0, 0, 2, 0, 0, 0xB2, len(reply)) + reply
            else:
                return
            sock.sendall(struct.pack("<HHII", command, len(data), session, 0) + head[12:] + data)

    return handler


def modicon(objects: dict[int, str], cpu="", project="", exception=0, seen=None):
    def handler(sock):
        while True:
            tid, _, size, unit = struct.unpack(">HHHB", recv_exact(sock, 7))
            pdu = recv_exact(sock, size - 1)
            if seen is not None:
                seen.append(pdu[0])
            if pdu[0] == 0x2B and objects:
                reply = bytes((0x2B, 0x0E, pdu[2], 2, 0, 0, len(objects)))
                for key, value in objects.items():
                    reply += bytes((key, len(value))) + value.encode()
            elif pdu[0] == 0x11 and not exception:
                reply = b"\x11\x0a\x64\xffPOWERMTR"
            elif pdu == b"\x5a\x00\x02" and cpu:
                reply = b"\x5a\x00\xfe" + b"\x01\x00" * 8 + bytes((len(cpu),)) + cpu.encode() + b"\0"
            elif pdu == b"\x5a\x00\x03\x00" and cpu:
                reply = (b"\x5a\x00\xfe" + b"\0" * 27 + struct.pack("<BBBBBH", 5, 30, 14, 9, 3, 2021)
                         + b"\x01\x00\x00\x00\x00" + project.encode() + b"\0")
            else:
                reply = bytes((pdu[0] | 0x80, exception or 1))
            sock.sendall(struct.pack(">HHHB", tid, 0, len(reply) + 1, unit) + reply)

    return handler


def nbstat(name: str, domain: str, dc=False):
    names = [(name, 0, 0x0400), (domain, 0, 0x8400), (name, 0x20, 0x0400)] + ([(domain, 0x1C, 0x8400)] if dc else [])

    def answer(query: bytes) -> bytes:
        body = bytes((len(names),))
        for text, suffix, flags in names:
            body += text.ljust(15).encode() + bytes((suffix,)) + struct.pack(">H", flags)
        body += bytes.fromhex("001422aabbcc")
        return query[:2] + b"\x84\0\0\0\0\x01\0\0\0\0" + query[12:46] + b"\0\x21\0\x01\0\0\0\0" \
            + struct.pack(">H", len(body)) + body

    return answer


def http(pages: dict[str, str], server="test"):
    def handler(sock):
        request = sock.recv(4096)
        if not request:  # just checking that the port is open
            return
        path = request.split(b" ")[1].decode()
        body = pages.get(path, "").encode()
        status = "200 OK" if path in pages else "404 Not Found"
        sock.sendall(f"HTTP/1.0 {status}\r\nServer: {server}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)

    return handler


def mitsubishi(cpu: str, mode: str):
    """mode: 'melsoft', 'binary' or 'ascii'. Like the real thing, ignores the wrong framing."""
    def handler(sock):
        while data := sock.recv(1024):
            if mode == "melsoft" and data[:1] == b"\x57":
                sock.sendall(b"\xd7" + b"\0" * 40 + cpu.ljust(16).encode() + b"\x68\x02")
            elif mode == "binary" and data[:2] == b"\x50\0" and data[11:15] == b"\x01\x01\0\0":
                sock.sendall(bytes.fromhex("d00000ffff030014000000") + cpu.ljust(16).encode() + b"\x68\x02")
            elif mode == "ascii" and data[:4] == b"5000" and data[22:] == b"01010000":
                sock.sendall(b"D00000FF03FF0000180000" + cpu.ljust(16).encode() + b"0268")

    return handler


def siemens(station: str, cpu: str, order: str):
    def handler(sock):
        def send(payload):
            sock.sendall(struct.pack(">BBH", 3, 0, len(payload) + 4) + payload)

        def szl(ident, size, records):
            body = struct.pack(">HHHH", ident, 0, size, len(records)) + b"".join(
                struct.pack(">H", n) + data.ljust(size - 2, b"\0") for n, data in records.items())
            params = bytes.fromhex("000112081284010000000000")
            send(b"\x02\xf0\x80" + struct.pack(">BBHHHH", 0x32, 7, 0, 0, 12, len(body) + 4)
                 + params + b"\xff\x09" + struct.pack(">H", len(body)) + body)

        while True:
            ask = recv_exact(sock, struct.unpack(">BBH", recv_exact(sock, 4))[2] - 4)
            if ask[1] == 0xE0:
                send(b"\x11\xd0" + ask[2:])
            elif ask[4] == 1:
                send(bytes.fromhex("02f080320300000000000800000000f0000001000101e0"))
            elif ask[-4:-2] == b"\0\x11":
                part = order.ljust(20).encode()
                szl(0x11, 28, {1: part, 7: part + b"\0\0V\x03\x03\x0c"})
            else:
                szl(0x1C, 34, {1: station.encode(), 2: b"PLC_1", 5: b"S C-X4U421302009", 7: cpu.encode()})

    return handler


def host_eng(ip: str):
    def answer(data):
        if data == bytes.fromhex("484150f805a550010005"):
            return (b"HAP" + data[3:5] + b"\0\0\x20\0" + b"\x55" * 12 + bytes.fromhex("00e062201122")
                    + b"\0\0" + socket.inet_aton(ip) + b"\0")

    return answer


def click_udp(data: bytes):
    return b"KOP\0" + b"\1" * 20 if data == bytes.fromhex("4b4f50000100edd5040045016680") else None


def click_modbus(ip: str):
    registers = dict(zip(range(0xF000 + 79, 0xF000 + 83), socket.inet_aton(ip))) | {0xF004: 60, 0xF005: 3}

    def handler(sock):
        while True:
            head = recv_exact(sock, 7)
            pdu = recv_exact(sock, struct.unpack(">HHHB", head)[2] - 1)
            if pdu[0] == 3:
                first, count = struct.unpack(">HH", pdu[1:])
                reply = bytes((3, count * 2)) + b"".join(
                    struct.pack(">H", registers.get(r, 0)) for r in range(first, first + count))
            else:
                reply = bytes((pdu[0] | 0x80, 1))
            sock.sendall(struct.pack(">HHHB", 1, 0, len(reply) + 1, 0) + reply)

    return handler
