"""Suivi des trains par canton."""
import json, os, threading, time

OTHER = {1: 2, 2: 1}


class Tracker:
    def __init__(self, links, path, addr_of, turnout_state, loco_state, zones=()):
        self.zones = set(zones)             # detecteurs sans canton (petits ronds du TCO)
        self.links = links or {}
        self.path = path
        self.addr_of = addr_of              # nom de train -> adresse
        self.turnout_state = turnout_state  # id aiguille -> 'droit' | 'devie' | None
        self.loco_state = loco_state        # adresse -> {'speed','forward'} | None
        self.trains = {}                    # nom -> {'blocks': [...], 'face': {bloc: 1|2}}
        self.lock = threading.RLock()
        self.free = set()                   # blocs actuellement libres (mis a jour par on_block)
        self.log = lambda text: None
        self.on_release = None              # rappel (train, canton) quand un canton est quitte physiquement (queue du train)
        self.recent = {}                    # train -> {canton: heure a laquelle il l'a quitte} (pour ignorer les remontees furtives)
        self.RECENT_S = 90.0
        self.tail_of = None                 # canton -> train dont la queue (wagons) peut encore faire clignoter ce detecteur
        self.on_move = None                 # rappel (train, canton_depart, canton_arrivee)
        if os.path.exists(path):
            try:
                self.trains = json.load(open(path, encoding="utf-8"))
            except Exception:
                self.trains = {}

    # ---- utilitaires --------------------------------------------------
    def _save(self):
        try:
            json.dump(self.trains, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except OSError:
            pass

    def occupant(self, block):
        for name, d in self.trains.items():
            if block in d["blocks"]: return name
        return None

    passive = staticmethod(lambda tid: "*" if tid.startswith("H") else None)   # remplace par l'application (aiguilles talonnables)
    on_trail = staticmethod(lambda tid, pos: None)                              # talonnable franchie en talon : nouvelle position

    def _trailed(self, lk):
        """Les aiguilles talonnables franchies en talon par cette liaison restent dans la position imposee par le train."""
        for tid, pos in lk.get("cond", []):
            rep = self.passive(tid)
            if rep and rep != "*" and tid not in lk.get("pointe", ()): self.on_trail(tid, pos)

    def _cond_ok(self, cond, pointe=()):
        for tid, pos in cond:
            rep = self.passive(tid)
            if rep:                                     # aiguille talonnable : franchie en talon quelle que soit sa position ;
                if tid in pointe and rep != "*" and pos != rep: return False   # en pointe, le train suit sa position de repos
                continue
            st = self.turnout_state(tid)
            if st is not None and st != pos: return False
        return True

    def _loco(self, train):
        a = self.addr_of.get(train)
        s = self.loco_state(a) if a is not None else None
        return (s or {}).get("speed", 0), (s or {}).get("forward", True)

    def moving_end(self, train, block):
        """Extremite du canton vers laquelle le train avance."""
        face = self.trains[train]["face"].get(block)
        if face is None: return None
        _, fwd = self._loco(train)
        return face if fwd else OTHER[face]

    # ---- affectation manuelle ----------------------------------------
    def assign(self, block, train, face):
        with self.lock:
            for d in self.trains.values():
                if block in d["blocks"]:
                    d["blocks"].remove(block); d["face"].pop(block, None)
            if train:
                self.trains[train] = {"blocks": [block], "face": {block: int(face)}}
                self.log("%s placé sur %s" % (train, block))
            self.trains = {k: v for k, v in self.trains.items() if v["blocks"]}
            self._save()

    def clear_train(self, train):
        with self.lock:
            self.trains.pop(train, None); self._save()

    # ---- evenements de detection --------------------------------------
    def on_block(self, block, occ):
        with self.lock:
            (self.free.discard if occ else self.free.add)(block)
            if occ: self._entered(block)
            else: self._left(block)

    def _left(self, block):
        t = self.occupant(block)
        if not t: return
        d = self.trains[t]
        if len(d["blocks"]) > 1 and block == d["blocks"][-1] and d["blocks"][-2] not in self.free:
            # la TETE du train se libere alors que l'arriere occupe encore le canton precedent : perte de detection
            # (contact, roues sales...), sauf si le train recule vers ce canton precedent
            speed, _ = self._loco(t); me = self.moving_end(t, block); face = d["face"].get(block)
            if not (speed > 0 and face is not None and me != face):
                self.log("%s libre mais %s y a sa tête (encore sur %s) : perte de détection ignorée" % (block, t, d["blocks"][-2])); return
        if len(d["blocks"]) > 1:                       # le train occupe encore un autre canton
            d["blocks"].remove(block); d["face"].pop(block, None); self._save()
            self.recent.setdefault(t, {})[block] = time.time()
            if self.on_release: self.on_release(t, block)
        # sinon : le train reste "en transit" sur son dernier canton jusqu'a la prochaine detection

    def _entered(self, block):
        if self.occupant(block): return
        cand = []
        for t, d in self.trains.items():
            head = d["blocks"][-1]
            speed, fwd = self._loco(t)
            for end in ("1", "2"):
                for lk in self.links.get(head, {}).get(end, []):
                    if not self._cond_ok(lk["cond"], lk.get("pointe", ())): continue
                    me = self.moving_end(t, head)
                    score = 3 if (speed > 0 and me == int(end)) else 2 if speed > 0 else 1
                    if lk["to"] == block:
                        cand.append((score, t, head, int(end), lk["end"], (lk,)))
                    elif lk["to"] in self.zones and not self.occupant(lk["to"]):       # zone traversee sans detection
                        zend = "2" if lk["end"] == 1 else "1"
                        for lk2 in self.links.get(lk["to"], {}).get(zend, []):
                            if lk2["to"] == block and self._cond_ok(lk2["cond"], lk2.get("pointe", ())):
                                cand.append((score - 0.5, t, head, int(end), lk2["end"], (lk, lk2)))
        now = time.time()
        back = [c for c in cand if c[0] <= 2 and now - self.recent.get(c[1], {}).get(block, 0) < self.RECENT_S]
        if back:                                         # canton que ce train vient de quitter, sans changement de sens : wagons
            cand = [c for c in cand if c not in back]
            if not cand:
                self.log("%s occupé : remontée furtive derrière %s (wagons), ignorée" % (block, back[0][1])); return
        tt = self.tail_of(block) if self.tail_of else None
        if tt:                                           # re-occupation furtive due aux wagons qui finissent de quitter le canton
            n0 = len(cand); cand = [c for c in cand if not (c[1] == tt and c[0] <= 2)]   # score 3 = dans le sens de marche (demi-tour reel) : on garde
            if n0 and not cand:
                self.log("%s occupé : queue de %s (wagons), ignoré" % (block, tt)); return
        if not cand:
            self.log("%s occupé : train inconnu" % block); return
        cand.sort(key=lambda x: -x[0]); top = [c for c in cand if c[0] == cand[0][0]]
        if len({c[1] for c in top}) > 1:
            self.log("%s occupé : plusieurs trains possibles, non attribué" % block); return
        _, t, head, end, endb, lks = top[0]
        if len(top) == 1:                                # chemin sans ambiguite : aiguilles talonnables poussees par le train
            for lk in lks: self._trailed(lk)
        d = self.trains[t]; _, fwd = self._loco(t)
        self.recent.get(t, {}).pop(block, None)
        for b in [b for b in d["blocks"] if b in self.free]:      # anciens cantons deja liberes : le train les a quittes
            d["blocks"].remove(b); d["face"].pop(b, None)
            self.recent.setdefault(t, {})[b] = time.time()
            if self.on_release: self.on_release(t, b)
        d["blocks"].append(block)
        d["face"][block] = OTHER[endb] if fwd else endb     # on entre par endb, on avance vers l'autre bout
        self.log("%s : %s → %s" % (t, head, block)); self._save()
        if self.on_move: self.on_move(t, head, block)

    def snapshot(self):
        with self.lock:
            out = {}
            for t, d in self.trains.items():
                out[t] = {"blocks": list(d["blocks"]), "face": {k: v for k, v in d["face"].items()},
                          "ghost": all(b in self.free for b in d["blocks"])}
            return out
