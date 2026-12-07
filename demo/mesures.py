"""Mesure des distances entre entrees de cantons, en faisant rouler une loco a vitesse constante.

Pour chaque passage d'un canton A au canton suivant B, on mesure la distance parcourue par la tete du train
entre l'entree dans A et l'entree dans B : distance = vitesse reelle (courbe d'etalonnage) x temps.
"""
import json, os, statistics, threading

REFERENCES = {}      # troncon de reference (canton de mesure -> sortie : cm), fixe par le circuit d'etalonnage (onglet Reseau)


class Mesures:
    def __init__(self, path, speed_cm_s):
        self.path = path
        self.speed_cm_s = speed_cm_s       # (adresse, cran, avant) -> cm/s ou None
        self.lock = threading.RLock()
        self.active = None                 # nom du train en cours de mesure
        self.hist = {}                     # adresse -> [(t, cran, avant)]
        self.last = {}                     # train -> (canton, t) derniere entree observee
        self.data = {}                     # "A>B" -> [distances en cm]
        self.settle = 0.0                  # mesure automatique : secondes de vitesse stable exigees avant l'entree dans le canton
        if os.path.exists(path):
            try: self.data = json.load(open(path, encoding="utf-8"))
            except Exception: self.data = {}

    def _save(self):
        try: json.dump(self.data, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except OSError: pass

    def on_loco(self, addr, cran, avant, t):
        with self.lock:
            h = self.hist.setdefault(addr, [])
            if not h or (h[-1][1], h[-1][2]) != (cran, avant):
                h.append((t, cran, avant)); del h[:-200]

    def distance(self, addr, t0, t1):
        """Distance (cm) parcourue entre t0 et t1, si la vitesse est restee constante et non nulle."""
        h = self.hist.get(addr, [])
        before = [s for s in h if s[0] <= t0]
        if not before: return None
        ref = before[-1]
        if self.settle and t0 - ref[0] < self.settle: return None      # la loco n'a pas encore atteint sa vitesse de regime
        if any(t0 < s[0] <= t1 for s in h): return None          # la consigne a change pendant le trajet
        v = self.speed_cm_s(addr, ref[1], ref[2])
        if not v: return None
        return v * (t1 - t0)

    def on_move(self, train, addr, frm, to, t):
        with self.lock:
            if self.active != train: return
            last = self.last.get(train)
            if last and last[0] == frm:
                d = self.distance(addr, last[1], t)
                if d: self.data.setdefault("%s>%s" % (frm, to), []).append(round(d, 1)); self._save()
            self.last[train] = (to, t)

    def start(self, train):
        with self.lock: self.active = train; self.last.pop(train, None)

    def stop(self):
        with self.lock: self.active = None

    # paire "a>b" encore valable sur le plan actuel (les deux cantons existent et se suivent) ; remplace par l'application
    valid = staticmethod(lambda a, b: True)
    # paire "a>b" qui mesure bien la longueur de a (le train a pu traverser a de bout en bout) ; remplace par l'application
    traverse = staticmethod(lambda a, b: True)

    def reset(self):
        with self.lock: self.data = {}; self._save()

    def delete(self, pair):
        with self.lock:
            if pair in self.data: del self.data[pair]; self._save(); return True
        return False

    def obsolete(self):
        with self.lock: return sorted(k for k in self.data if not self.valid(*k.split(">")))

    def purge(self):
        """Supprime les mesures des paires qui n'existent plus sur le plan (cantons supprimes, renommes ou qui ne se suivent plus)."""
        with self.lock:
            old = [k for k in self.data if not self.valid(*k.split(">"))]
            for k in old: del self.data[k]
            if old: self._save()
            return len(old)

    def lengths(self, legacy=None, manual=None):
        """Longueur de chaque canton (entree -> entree suivante) : mediane des passages, ou valeur manuelle.
        legacy = anciennes distances (distances.json), utilisees si aucun passage n'a ete mesure."""
        vals = {}
        with self.lock:
            for k, v in self.data.items():
                a, b = k.split(">")
                if self.valid(a, b) and self.traverse(a, b): vals.setdefault(a, []).extend(v)   # paires obsoletes / impasses ignorees
        out = {}
        for a, v in vals.items():
            m = statistics.median(v)
            out[a] = {"cm": round(m, 1), "n": len(v), "min": min(v), "max": max(v), "src": "mesure",
                      "ecart": round(100.0 * (max(v) - min(v)) / m, 1) if m else 0}
        for k, d in (legacy or {}).items():
            if ">" in k and not (self.valid(*k.split(">", 1)) and self.traverse(*k.split(">", 1))): continue   # paire obsolete ou impasse
            a = k.split(">")[0]
            if a not in out and d.get("cm"):
                out[a] = {"cm": d["cm"], "n": int(d.get("n_locos") or 1), "min": d.get("min", d["cm"]), "max": d.get("max", d["cm"]), "src": "étalonnage",
                          "ecart": round(100.0 * (d.get("max", d["cm"]) - d.get("min", d["cm"])) / d["cm"], 1) if d["cm"] else 0}
        for a, cm in (manual or {}).items():
            out[a] = {"cm": cm, "n": 1, "min": cm, "max": cm, "src": "manuel", "ecart": 0}
        return out

    def summary(self):
        with self.lock:
            out = []
            for k, v in sorted(self.data.items()):
                a, b = k.split(">"); m = statistics.mean(v)
                if not self.valid(a, b): continue
                ref = REFERENCES.get((a, b)) or REFERENCES.get((b, a))
                out.append({"pair": k, "from": a, "to": b, "n": len(v), "moy": round(m, 1), "min": min(v), "max": max(v),
                            "ecart": round(100.0 * (max(v) - min(v)) / m, 1) if m else 0, "ref": ref,
                            "impasse": not self.traverse(a, b)})
            return out
