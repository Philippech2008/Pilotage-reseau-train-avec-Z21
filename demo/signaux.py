"""Signaux lumineux a 3 feux (decodeur CDF 80108007S en mode 2 : un signal = 4 sorties = 2 adresses d'accessoire consecutives).

Chaque signal : canton + extremite de sortie ; adresses addr1/addr2 (sorties S1-S2 / S3-S4) ; 'inverse' (Normal State decoche dans Train Controller) ;
'map' : numero de sortie (0 a 3 = S1 a S4 du signal) allumee pour chaque aspect.
Aspect calcule :
  rouge : canton suivant occupe/reserve, OU aiguille de sortie pas dans la bonne position, OU arret programme (train en pause / trajet pas en marche) ;
  jaune : canton suivant libre mais le suivant occupe ;
  vert  : les deux cantons devant sont libres.
"""
import json, os, queue, threading, time

OTHER = {1: 2, 2: 1}
ASPECTS = ("rouge", "jaune", "vert")
REFRESH_S = 30.0
DEFAUT_MAP = {"rouge": 0, "vert": 1, "jaune": 2}


def default_signals():
    return []


class Signaux:
    def __init__(self, env, z, path):
        self.env, self.z, self.path = env, z, path
        self.q = queue.Queue()
        self.sigs = default_signals()
        try:
            if os.path.exists(path): self.sigs = self._clean(json.load(open(path, encoding="utf-8")))
        except Exception: pass
        self.aspect = {}; self.why = {}; self.sent = {}; self.t_sent = {}; self.was_on = None
        threading.Thread(target=self._worker, daemon=True).start()

    # ---- configuration -----------------------------------------------------------
    @staticmethod
    def _clean(lst):
        out = []
        for i, s in enumerate(lst):
            m = {a: int(min(3, max(0, int((s.get("map") or {}).get(a, DEFAUT_MAP[a]))))) for a in ASPECTS}
            out.append({"id": str(s.get("id") or "S%d" % (i + 1)), "nom": str(s.get("nom") or "Signal %d" % (i + 1)), "canton": str(s.get("canton") or ""),
                        "fin": 2 if int(s.get("fin", 1)) == 2 else 1, "addr1": int(s["addr1"]), "addr2": int(s["addr2"]), "inverse": bool(s.get("inverse")),
                        "map": m, "cote": "d" if s.get("cote") == "d" else "g", "mode": "manuel" if s.get("mode") == "manuel" else "auto",
                        "manuel": s.get("manuel") if s.get("manuel") in ASPECTS else "rouge"})
        return out

    def save(self, lst):
        new = self._clean(lst)
        ids = [s["id"] for s in new]
        if len(set(ids)) != len(ids): return "Deux signaux ont le même identifiant."
        for s in new:                                   # un canton disparu ne bloque plus : le signal est garde, inactif
            if not s["canton"]: return "Le signal « %s » n’a pas de canton." % s["nom"]
        self.sigs = new; self.sent = {}; self.aspect = {}
        json.dump(new, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return None

    def get(self, sid): return next((s for s in self.sigs if s["id"] == sid), None)

    def set_mode(self, sid, mode, aspect=None):
        s = self.get(sid)
        if not s: return "Signal inconnu."
        s["mode"] = "manuel" if mode == "manuel" else "auto"
        if aspect in ASPECTS: s["manuel"] = aspect
        json.dump(self.sigs, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        self.sent.pop(sid, None)
        return None

    def raw(self, sid, out):
        """Test : allume la sortie S(out+1) du signal (0 a 3), sans changer l'aspect calcule."""
        s = self.get(sid)
        if not s: return "Signal inconnu."
        self.q.put((s, int(out) % 4)); self.sent.pop(sid, None); self.t_sent[sid] = time.time() + 20      # pas de rafraichissement pendant le test
        return None

    # ---- calcul de l'aspect ----------------------------------------------------------
    def _occ(self, b, train):
        e = self.env; o = e.occupant(b)
        if o and o != train: return True
        if not o and e.sensor_occupied(b): return True
        rv = e.traj.reserved.get(b)
        return bool(rv and rv != train)

    def _sat(self, lk):
        for tid, pos in lk["cond"]:
            rep = self.env.passive(tid) if hasattr(self.env, "passive") else None
            if rep:                                     # talonnable : en pointe, le train suit sa position de repos
                if tid in lk.get("pointe", ()) and rep != "*" and pos != rep: return False
                continue
            if not self.env.controllable(tid): continue
            if self.env.turnout_state(tid) != pos: return False
        return True

    def _wrong(self, lk):
        for tid, pos in lk["cond"]:
            if tid.startswith("H") or not self.env.controllable(tid): continue
            if self.env.turnout_state(tid) != pos: return "aiguille %s pas en position %s" % (tid, pos)
        return None

    def _succ(self, b, exit_end):
        """Cantons atteints en sortant de b par exit_end, zones sans detection traversees : [(canton, extremite d'entree)] et zones vues."""
        e = self.env; lks = e.links.get(b, {}).get(str(exit_end), [])
        ok = [l for l in lks if self._sat(l)] or lks                 # aiguille pas encore placee : on regarde toutes les branches
        res, zones = [], []
        for l in ok:
            n, en = l["to"], l["end"]
            hops = 0
            while e.is_zone(n) and hops < 4:
                zones.append(n); nl = [x for x in e.links.get(n, {}).get(str(OTHER[en]), [])]
                nl = [x for x in nl if self._sat(x)] or nl
                if not nl: break
                n, en = nl[0]["to"], nl[0]["end"]; hops += 1
            res.append((n, en))
        return res, zones

    def compute(self, s):
        e = self.env; C, end = s["canton"], s["fin"]
        train = e.occupant(C)
        if train:
            run = e.traj.runs.get(train)
            if run is not None and run["state"] != "RUN": return "rouge", "arrêt programmé : %s attend (%s)" % (train, run["state"])
            if run is None and any(r["train"] == train for r in e.seq.runs.values()): return "rouge", "pause de %s dans le canton" % train
        lks = e.links.get(C, {}).get(str(end), [])
        if not lks: return "rouge", "pas de voie devant le signal"
        ok = [l for l in lks if self._sat(l)]
        if not ok: return "rouge", self._wrong(lks[0]) or "aiguille"
        lk = ok[0]
        level1, z1 = self._succ(C, end)
        level1 = [(b, en) for b, en in level1 if b != C]
        if not level1: return "rouge", "pas de canton devant"
        if any(self._occ(b, train) for b in z1) or any(self._occ(b, train) for b, _ in level1):
            return "rouge", "canton suivant occupé"
        level2 = []; z2 = []
        for b, en in level1:
            r, z = self._succ(b, OTHER[en]); level2 += r; z2 += z
        if any(self._occ(b, train) for b in z2) or any(self._occ(b, train) for b, _ in level2):
            return "jaune", "le canton suivant est libre, le suivant est occupé"
        return "vert", "voie libre"

    # ---- boucle et envoi ----------------------------------------------------------------
    def tick(self, now):
        e = self.env
        on = bool(e.link and e.power not in ("off", "short"))
        refresh_all = on and not self.was_on; self.was_on = on
        for s in self.sigs:
            if s["canton"] not in e.links:              # canton qui n'existe plus (ancienne configuration) : signal inactif
                self.aspect.pop(s["id"], None); self.why[s["id"]] = "inactif : canton « %s » inexistant" % s["canton"]; continue
            try:
                a, why = self.compute(s)
            except Exception as ex:
                a, why = "rouge", "erreur de calcul : %s" % ex
            if s["mode"] == "manuel": a, why = s["manuel"], "commande manuelle"
            sid = s["id"]
            if a != self.aspect.get(sid):
                e.addlog("Signal %s : %s (%s)" % (s["nom"], a, why)); e.bump()
            self.aspect[sid], self.why[sid] = a, why
            if on and (self.sent.get(sid) != a or refresh_all or now - self.t_sent.get(sid, 0) > REFRESH_S):
                self.sent[sid] = a; self.t_sent[sid] = now; self.q.put((s, s["map"][a]))

    def _worker(self):
        while True:
            s, idx = self.q.get()
            try:
                addr = s["addr1"] if idx < 2 else s["addr2"]
                out = (idx % 2) ^ (1 if s["inverse"] else 0)
                self.z.turnout(addr, out, True); time.sleep(0.12)
                self.z.turnout(addr, out, False); time.sleep(0.08)
            except Exception as ex:
                self.env.addlog("Signal : erreur d'envoi %s" % ex)

    def snapshot(self):
        return {"liste": self.sigs, "aspect": dict(self.aspect), "why": dict(self.why),
                "inactifs": [s["id"] for s in self.sigs if s["canton"] not in self.env.links]}
