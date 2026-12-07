"""Client UDP minimal pour la Z21 (protocole LAN Roco/Z21)."""
import socket, struct, threading, time

BC_DRIVE_SWITCH = 0x00000001   # conduite et aiguilles
BC_RBUS         = 0x00000002   # retrosignalisation R-Bus
BC_SYSTEM       = 0x00000100   # etat systeme
BC_CAN          = 0x00080000   # detecteurs CAN
BC_LOCONET      = 0x01000000   # messages LocoNet
FLAGS = BC_DRIVE_SWITCH | BC_RBUS | BC_SYSTEM | BC_CAN | BC_LOCONET


def pkt(header, payload=b""):
    return struct.pack("<HH", len(payload) + 4, header) + payload


def xpkt(*body):
    x = 0
    for b in body: x ^= b
    return pkt(0x40, bytes(body) + bytes([x]))


def addr_bytes(a):
    return ((a >> 8) & 0x3F) | (0xC0 if a >= 128 else 0), a & 0xFF


def funcs_mask(db4, db5, db6, db7):
    return ((db4 & 0x0F) << 1) | ((db4 >> 4) & 1) | (db5 << 5) | (db6 << 13) | (db7 << 21)


class Z21:
    def __init__(self, ip, port=21105, turnout_offset=-1, on_event=None):
        self.addr = (ip, port)
        self.offset = turnout_offset
        self.emit = on_event or (lambda kind, **d: None)
        self.sock = None
        self.running = False
        self.last_rx = 0.0
        self.up = False

    # ---- cycle de vie -------------------------------------------------
    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", 0))
        self.sock.settimeout(1.0)
        self.running = True
        threading.Thread(target=self._rx, daemon=True).start()
        threading.Thread(target=self._keepalive, daemon=True).start()

    def stop_client(self):
        self.running = False
        try:
            self.send(pkt(0x30))          # LAN_LOGOFF
            self.sock.close()
        except Exception:
            pass

    def send(self, data):
        try:
            self.sock.sendto(data, self.addr)
        except OSError as e:
            self.emit("raw", text="Erreur envoi : %s" % e)

    def _keepalive(self):
        n = 0
        while self.running:
            if not self.up or n % 6 == 0:
                self.send(pkt(0x50, struct.pack("<I", FLAGS)))   # abonnement aux messages
            self.send(pkt(0x85))                                  # etat systeme (sert de keep-alive)
            time.sleep(5 if not self.up else 10)
            n += 1
            up = (time.time() - self.last_rx) < 25
            if up != self.up:
                self.up = up
                self.emit("link", up=up)

    # ---- commandes ---------------------------------------------------
    def power(self, on):
        self.send(xpkt(0x21, 0x81) if on else xpkt(0x21, 0x80))

    def stop(self):
        self.send(xpkt(0x80))

    def loco_info(self, addr):
        m, l = addr_bytes(addr)
        self.send(xpkt(0xE3, 0xF0, m, l))

    def drive(self, addr, step, forward):
        """step 0..126 (128 crans de vitesse)."""
        m, l = addr_bytes(addr)
        code = 0 if step <= 0 else min(127, step + 1)
        self.send(xpkt(0xE4, 0x13, m, l, (0x80 if forward else 0) | code))

    def func(self, addr, n, on):
        m, l = addr_bytes(addr)
        self.send(xpkt(0xE4, 0xF8, m, l, (0x40 if on else 0x00) | (n & 0x3F)))

    def turnout_info(self, addr):
        f = max(0, addr + self.offset)
        self.send(xpkt(0x43, f >> 8, f & 0xFF))

    def turnout(self, addr, output, activate):
        """output 0 ou 1 (sortie 1 ou 2 du decodeur)."""
        f = max(0, addr + self.offset)
        self.send(xpkt(0x53, f >> 8, f & 0xFF, 0x80 | (0x08 if activate else 0) | (output & 1)))

    def rbus_get(self, group):
        self.send(pkt(0x81, bytes([group])))

    def probe_detectors(self):
        """Requetes d'etat initial (format a valider sur le materiel reel)."""
        self.send(pkt(0xC4, b"\x00\x00\xD0"))    # detecteurs CAN : type 0, reseau 0xD000 = tous
        self.send(pkt(0xA4, b"\x80\x00\x00"))    # detecteurs LocoNet

    # ---- reception ---------------------------------------------------
    def _rx(self):
        while self.running:
            try:
                data, _ = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                if not self.running: break
                time.sleep(0.2); continue
            self.last_rx = time.time()
            if not self.up:
                self.up = True
                self.emit("link", up=True)
            i = 0
            while i + 4 <= len(data):
                n, h = struct.unpack_from("<HH", data, i)
                if n < 4 or i + n > len(data): break
                try:
                    self._handle(h, data[i + 4:i + n])
                except Exception as e:
                    self.emit("raw", text="Erreur decodage 0x%04X : %s" % (h, e))
                i += n

    def _handle(self, h, p):
        if h == 0x40 and p:
            self._x(p)
        elif h == 0x84 and len(p) >= 14:
            main, prog, filt, temp, sup, vcc, st, ex = struct.unpack_from("<hhhhHHBB", p, 0)
            self.emit("system", current=main, temp=temp, volt=sup / 1000.0, state=st)
        elif h == 0x80 and len(p) >= 2:
            self.emit("rbus", group=p[0], data=bytes(p[1:11]))
        elif h == 0xA0 and p:
            self._loconet(p)
        elif h == 0xC4 and len(p) >= 10:
            net, mod, port, typ, v1, v2 = struct.unpack_from("<HHBBHH", p, 0)
            self.emit("can", net=net, module=mod, port=port, type=typ, v1=v1, v2=v2)
        elif h == 0xA4:
            self.emit("raw", text="Detecteur LocoNet 0xA4 : " + p.hex())
        elif h not in (0x10,):
            self.emit("raw", text="Paquet 0x%04X : %s" % (h, p.hex()))

    def _loconet(self, p):
        if p[0] == 0xB2 and len(p) >= 3:                 # OPC_INPUT_REP
            in1, in2 = p[1], p[2]
            a11 = (in1 & 0x7F) | ((in2 & 0x0F) << 7)
            n = a11 * 2 + 1 + (1 if in2 & 0x20 else 0)
            self.emit("loconet", sensor=n, occ=bool(in2 & 0x10))
        else:
            self.emit("raw", text="LocoNet : " + p.hex())

    def _x(self, p):
        xh = p[0]
        if xh == 0x61 and len(p) >= 2:
            self.emit("power", state={0: "off", 1: "on", 2: "prog", 8: "short"}.get(p[1], "?"))
        elif xh == 0x81:
            self.emit("estop")
        elif xh == 0xEF and len(p) >= 8:
            addr = ((p[1] & 0x3F) << 8) | p[2]
            sss = p[3] & 7
            fwd, code = bool(p[4] & 0x80), p[4] & 0x7F
            if sss == 4:   step = 0 if code <= 1 else code - 1
            elif sss == 2:
                raw = ((code & 0x0F) << 1) | ((code >> 4) & 1)
                step = 0 if raw <= 3 else round((raw - 3) / 28 * 126)
            else:
                step = 0 if (code & 0x0F) <= 1 else round(((code & 0x0F) - 1) / 14 * 126)
            db7 = p[8] if len(p) >= 10 else 0
            self.emit("loco", addr=addr, speed=step, forward=fwd, funcs=funcs_mask(p[5], p[6], p[7], db7))
        elif xh == 0x43 and len(p) >= 4:
            f = (p[1] << 8) | p[2]
            self.emit("turnout", addr=f - self.offset, zz=p[3] & 3)
        elif xh not in (0x62,):
            self.emit("raw", text="X 0x%02X : %s" % (xh, p.hex()))
