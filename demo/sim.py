"""Simulateur de Z21 (pour tester l'interface sans le reseau)."""
import socket, struct, threading, time, random
import z21 as zl


def run(host="127.0.0.1", port=21105):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((host, port))
    clients = set()
    st = {"power": True, "locos": {}, "turn": {}, "sens": {}, "can": {}}

    def bc(data):
        for c in list(clients): s.sendto(data, c)

    def loco_pkt(a):
        sp, fw, mask = st["locos"].get(a, (0, True, 0))
        m, l = zl.addr_bytes(a)
        db4 = ((mask & 1) << 4) | ((mask >> 1) & 0x0F)
        return zl.xpkt(0xEF, m, l, 4, (0x80 if fw else 0) | (0 if sp == 0 else sp + 1),
                       db4, (mask >> 5) & 0xFF, (mask >> 13) & 0xFF, (mask >> 21) & 0xFF)

    def sensor_pkt(n, occ):
        a11, i = (n - 1) // 2, (n - 1) % 2
        in1 = a11 & 0x7F
        in2 = 0x40 | ((a11 >> 7) & 0x0F) | (0x20 if i else 0) | (0x10 if occ else 0)
        chk = (~(0xB2 ^ in1 ^ in2)) & 0xFF
        return zl.pkt(0xA0, bytes([0xB2, in1, in2, chk]))

    def can_pkt(port, occ):
        return zl.pkt(0xC4, struct.pack("<HHBBHH", 0xD001, 0, port, 1, 0x1100 if occ else 0x0100, 0))

    def sensors():
        pool = list(range(1, 49)) + list(range(513, 529))
        while True:
            time.sleep(2.5)
            if random.random() < 0.4:                      # evenement CAN (ports 0 a 4)
                p = random.randrange(5); st["can"][p] = not st["can"].get(p, False)
                bc(can_pkt(p, st["can"][p])); continue
            n = random.choice(pool)
            st["sens"][n] = not st["sens"].get(n, False)
            bc(sensor_pkt(n, st["sens"][n]))

    threading.Thread(target=sensors, daemon=True).start()
    print("[sim] Z21 simulee sur %s:%d" % (host, port))
    while True:
        data, addr = s.recvfrom(2048)
        clients.add(addr)
        i = 0
        while i + 4 <= len(data):
            n, h = struct.unpack_from("<HH", data, i); p = data[i + 4:i + n]; i += n
            if h == 0x85:
                state = 0 if st["power"] else 0x02
                s.sendto(zl.pkt(0x84, struct.pack("<hhhhHHBBBB", 400, 0, 400, 28, 16000, 5000, state, 0, 0, 0)), addr)
            elif h == 0x40:
                xh = p[0]
                if xh == 0x21 and p[1] in (0x80, 0x81):
                    st["power"] = p[1] == 0x81
                    bc(zl.xpkt(0x61, 1 if st["power"] else 0))
                elif xh == 0x80:
                    for a, (sp, fw, m) in list(st["locos"].items()): st["locos"][a] = (0, fw, m)
                    bc(zl.xpkt(0x81, 0))
                elif xh == 0xE3:
                    a = ((p[2] & 0x3F) << 8) | p[3]; s.sendto(loco_pkt(a), addr)
                elif xh == 0xE4 and p[1] == 0x13:
                    a = ((p[2] & 0x3F) << 8) | p[3]; sp, fw, m = st["locos"].get(a, (0, True, 0))
                    code = p[4] & 0x7F
                    st["locos"][a] = (0 if code <= 1 else code - 1, bool(p[4] & 0x80), m); bc(loco_pkt(a))
                elif xh == 0xE4 and p[1] == 0xF8:
                    a = ((p[2] & 0x3F) << 8) | p[3]; sp, fw, m = st["locos"].get(a, (0, True, 0))
                    nn, tt = p[4] & 0x3F, p[4] >> 6
                    m = (m | (1 << nn)) if tt == 1 else (m & ~(1 << nn))
                    st["locos"][a] = (sp, fw, m); bc(loco_pkt(a))
                elif xh == 0x43:
                    f = (p[1] << 8) | p[2]; s.sendto(zl.xpkt(0x43, p[1], p[2], st["turn"].get(f, 0)), addr)
                elif xh == 0x53 and (p[3] & 0x08):
                    f = (p[1] << 8) | p[2]; st["turn"][f] = 1 + (p[3] & 1)
                    bc(zl.xpkt(0x43, p[1], p[2], st["turn"][f]))
            elif h == 0xC4:
                for p_ in range(5): s.sendto(can_pkt(p_, False), addr)
            elif h == 0x81:
                bc(zl.pkt(0x80, bytes([p[0]]) + bytes(10)))
