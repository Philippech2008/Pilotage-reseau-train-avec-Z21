"""Marqueurs d'action : declenchent une fonction du decodeur (sifflet, cloche, phares...) quand la loco atteint un point d'un canton.

actions.json = {"catalogue": [noms d'actions], "locos": {loco: {action: numero de fonction}}, "marqueurs": [...],
                "sons": {action: {"fichier": nom dans sons/, "texte": phrase lue a voix haute}},
                "sons_locos": {loco: {action: {"fichier", "texte"}}}}   (son propre a un train : remplace le son commun)
Une action peut commander une fonction du decodeur (DCC), jouer un son sur l'ordinateur (fichier audio et/ou annonce
lue par la synthese vocale du navigateur), ou les deux. Le texte peut contenir {train}, {convoi}, {canton}, {gare},
{destination}, {heure} : l'annonce correspond ainsi au train qui la declenche.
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
        def son(x):
            x = x or {}
            f = str(x.get("fichier") or "").strip(); t = str(x.get("texte") or "").strip()[:400]
            return {"fichier": f, "texte": t} if (f or t) else None
        sons = {a: v for a, v in ((a, son(x)) for a, x in (d.get("sons") or {}).items()) if a in cat and v}
        sl = {}
        for n, m in (d.get("sons_locos") or {}).items():
            mm = {a: v for a, v in ((a, son(x)) for a, x in (m or {}).items()) if a in cat and v}
            if mm: sl[n] = mm
        return {"catalogue": cat, "locos": locos, "marqueurs": mq, "sons": sons, "sons_locos": sl}

    def save(self, d):
        new = self._clean({**self.d, **d})
        for m in new["marqueurs"]:
            if m["canton"] not in self.env.links: return "Canton inconnu : « %s »." % m["canton"]
        self.d = new
        json.dump(new, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return None

    # ---- declenchement ---------------------------------------------------------
    def on_move(self, train): self.fired[train] = set()

    def son(self, train, action):
        """Son de l'action pour ce train : le sien s'il en a un, sinon le son commun, sinon None."""
        return (self.d["sons_locos"].get(train) or {}).get(action) or self.d["sons"].get(action)

    def fire(self, train, action, mode="impulsion", duree=2.0, why="", canton=None):
        e = self.env
        fn = (self.d["locos"].get(train) or {}).get(action)
        son = self.son(train, action)
        if son and mode != "off" and hasattr(e, "annonce"): e.annonce(train, action, son, canton, why)
        if fn is None:
            if not son and (train, action) not in self.warned:
                self.warned.add((train, action)); e.addlog("%s : ni fonction ni son définis pour l’action « %s » (onglet Actions)" % (train, action))
            return bool(son)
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
                    done.add(m["id"]); self.fire(tr, m["action"], m["mode"], m["duree"], "à %.0f cm dans %s (sens %s)" % (m["cm"], b, s), canton=b)

    def snapshot(self): return self.d
