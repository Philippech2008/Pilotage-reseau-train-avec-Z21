"""Marqueurs d'action : declenchent une fonction du decodeur (sifflet, cloche, phares...) quand la loco atteint un point d'un canton.

actions.json = {"catalogue": [noms d'actions], "locos": {loco: {action: numero de fonction}}, "marqueurs": [...]}
marqueur = {"id", "canton", "sens": "A" | "B" | "AB", "cm": distance depuis l'entree du canton (position de la loco), "action", "mode": "impulsion" | "on" | "off", "duree": s}
Le point est mesure comme pour les autres marqueurs : depuis l'entree du canton dans le sens de marche (A = vers l'extremite 1, B = vers l'extremite 2).
"""
import json, os, time

CATALOGUE = ["Sifflet", "Cloche", "Klaxon", "Annonce en gare", "Phares", "Purge", "Compresseur", "Bruit de roulement"]
MODES = ("impulsion", "on", "off")


class Actions:
    def __init__(self, env, path):
        self.env, self.path = env, path
        self.d = {"catalogue": list(CATALOGUE), "locos": {}, "marqueurs": []}
        try:
            if os.path.exists(path): self.d = self._clean(json.load(open(path, encoding="utf-8")))
        except Exception: pass
        self.fired = {}              # train -> ids des marqueurs deja declenches dans le canton courant
        self.off = []                # [(heure, train, fonction)]
        self.warned = set()

    @staticmethod
    def _clean(d):
        cat = []
        for a in d.get("catalogue") or CATALOGUE:
            a = str(a).strip()
            if a and a not in cat: cat.append(a)
        locos = {}
        for n, m in (d.get("locos") or {}).items():
            mm = {}
            for a, f in (m or {}).items():
                try:
                    f = int(f)
                    if a in cat and 0 <= f <= 28: mm[a] = f
                except (TypeError, ValueError): pass
            if mm: locos[n] = mm
        mq = []
        for i, m in enumerate(d.get("marqueurs") or []):
            try:
                cm = float(str(m["cm"]).replace(",", "."))
                if cm < 0 or m.get("action") not in cat: continue
                mq.append({"id": str(m.get("id") or "M%d" % (i + 1)), "canton": str(m["canton"]), "sens": m.get("sens") if m.get("sens") in ("A", "B", "AB") else "AB",
                           "cm": cm, "action": m["action"], "mode": m.get("mode") if m.get("mode") in MODES else "impulsion",
                           "duree": max(0.2, min(30.0, float(str(m.get("duree") or 2).replace(",", "."))))})
            except (KeyError, ValueError, TypeError): pass
        return {"catalogue": cat, "locos": locos, "marqueurs": mq}

    def save(self, d):
        new = self._clean({**self.d, **d})
        for m in new["marqueurs"]:
            if m["canton"] not in self.env.links: return "Canton inconnu : « %s »." % m["canton"]
        self.d = new
        json.dump(new, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return None

    # ---- declenchement ---------------------------------------------------------
    def on_move(self, train): self.fired[train] = set()

    def fire(self, train, action, mode="impulsion", duree=2.0, why=""):
        e = self.env
        fn = (self.d["locos"].get(train) or {}).get(action)
        if fn is None:
            if (train, action) not in self.warned:
                self.warned.add((train, action)); e.addlog("%s : aucune fonction définie pour l’action « %s » (onglet Actions)" % (train, action))
            return False
        a = e.addr_by_name.get(train)
        if a is None: return False
        e._loco({"addr": a, "func": fn, "on": mode != "off", "_int": True})
        if mode == "impulsion": self.off.append((time.time() + duree, train, fn))
        e.addlog("%s : %s (F%d%s)%s" % (train, action, fn, ", %.1f s" % duree if mode == "impulsion" else ", " + mode, " " + why if why else ""))
        return True

    def tick(self, now):
        e = self.env
        for o in [x for x in self.off if x[0] <= now]:
            self.off.remove(o); a = e.addr_by_name.get(o[1])
            if a is not None: e._loco({"addr": a, "func": o[2], "on": False, "_int": True})
        if not self.d["marqueurs"]: return
        for tr, h in list(e.hx.items()):
            b, x = h
            if tr not in e.tracker.trains or b not in e.tracker.trains[tr]["blocks"] or not e.moving(tr): continue
            me = e.tracker.moving_end(tr, b)
            if me is None: continue
            s = "A" if me == 1 else "B"; done = self.fired.setdefault(tr, set())
            for m in self.d["marqueurs"]:
                if m["canton"] == b and s in m["sens"] and m["id"] not in done and x >= m["cm"]:
                    done.add(m["id"]); self.fire(tr, m["action"], m["mode"], m["duree"], "à %.0f cm dans %s (sens %s)" % (m["cm"], b, s))

    def snapshot(self): return self.d
