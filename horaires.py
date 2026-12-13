"""Table horaire : departs de trajets ou de sequences a une heure virtuelle, avec une horloge acceleree.

horaires.json = {"tables": [{"name", "lignes": [{"id", "heure": "HH:MM", "loco", "type": "trajet" | "sequence", "ref": nom, "label"}]}],
                 "facteur": 6, "retard_max": 30 (minutes virtuelles), "heure_debut": "HH:MM", "table": nom de la derniere table choisie}
Horloge : heure virtuelle v (secondes depuis minuit) = v0 + (maintenant - t0) * facteur, tant qu'elle tourne.
Un depart est lance de facon que le train s'ebranle a l'heure : si le trajet a un delai avant le depart (annonce, sifflet...),
il est lance ce delai (en temps reel) plus tot. S'il ne peut pas partir (loco absente du canton de depart, deja occupee...),
il est retente toutes les quelques secondes et accumule du retard ; au-dela du retard maximal il est supprime.
Les pauses des sequences restent en temps reel. L'horloge s'arrete apres le dernier depart, quand tous ses trains ont fini.
"""
import json, os, re, time

RETRY_S = 3.0


def hm(v):
    v = int(v) % 86400
    return "%02d:%02d" % (v // 3600, v // 60 % 60)


def parse_hm(s):
    m = re.match(r"^\s*(\d{1,2})\s*[:h]\s*(\d{2})\s*$", str(s or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59: return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60


class Horaires:
    def __init__(self, env, path):
        self.env, self.path = env, path
        self.d = {"tables": [], "facteur": 6.0, "retard_max": 30, "heure_debut": "06:00", "table": ""}
        try:
            if os.path.exists(path): self.d.update(json.load(open(path, encoding="utf-8")))
        except Exception: pass
        self.etat = "arret"            # arret | marche | pause
        self.v0 = 0.0; self.t0 = 0.0; self.table = ""; self.deps = []; self.fin = ""

    # ---- definitions ---------------------------------------------------------------
    def _save(self): json.dump(self.d, open(self.path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def save_table(self, t, old=None):
        e = self.env
        name = str(t.get("name") or "").strip()[:60]
        if not name: return "Donnez un nom à la table horaire."
        if name != old and any(x["name"] == name for x in self.d["tables"]): return "Une table « %s » existe déjà." % name
        lignes = []
        for i, l in enumerate(t.get("lignes") or []):
            h = parse_hm(l.get("heure")); typ = l.get("type") if l.get("type") in ("trajet", "sequence") else "trajet"
            ref = str(l.get("ref") or ""); lo = str(l.get("loco") or "")
            n = "ligne %d" % (i + 1)
            if h is None: return "%s : heure invalide (HH:MM)." % n
            if typ == "trajet" and not e.trajdef(ref): return "%s : trajet « %s » introuvable." % (n, ref)
            if typ == "sequence" and not e.seqdef(ref): return "%s : séquence « %s » introuvable." % (n, ref)
            if typ == "sequence" and not lo: lo = e.seqdef(ref)["train"]
            if lo not in e.addr_by_name: return "%s : choisissez la loco." % n
            lignes.append({"id": str(l.get("id") or "L%d" % (i + 1)), "heure": hm(h), "loco": lo, "type": typ, "ref": ref, "label": str(l.get("label") or "").strip()[:60]})
        ids = set()
        for i, l in enumerate(lignes):                  # identifiants uniques
            if l["id"] in ids: l["id"] = "L%d_%d" % (i + 1, int(time.time() * 1000) % 100000)
            ids.add(l["id"])
        lignes.sort(key=lambda l: parse_hm(l["heure"]))
        tabs = [x for x in self.d["tables"] if x["name"] not in (name, old)]
        self.d["tables"] = tabs + [{"name": name, "lignes": lignes}]
        if self.d.get("table") == old: self.d["table"] = name
        self._save(); return None

    def delete_table(self, name):
        if self.etat != "arret" and self.table == name: return "Cette table est en service : arrêtez d’abord l’horloge."
        self.d["tables"] = [x for x in self.d["tables"] if x["name"] != name]; self._save(); return None

    def reglages(self, b):
        try:
            f = float(str(b.get("facteur", self.d["facteur"])).replace(",", "."))
            r = int(float(str(b.get("retard_max", self.d["retard_max"])).replace(",", ".")))
        except (TypeError, ValueError): return "Valeur invalide."
        if not 1 <= f <= 60: return "Facteur d’accélération entre 1 et 60."
        if not 0 <= r <= 600: return "Retard maximal entre 0 et 600 minutes."
        if self.etat != "arret" and f != self.d["facteur"]:     # changement de vitesse en marche : l'heure virtuelle courante est conservee
            if self.etat == "marche": self.v0 = self.now_v(); self.t0 = time.time()
        self.d["facteur"] = f; self.d["retard_max"] = r
        if b.get("heure_debut") is not None:
            if parse_hm(b["heure_debut"]) is None: return "Heure de début invalide (HH:MM)."
            self.d["heure_debut"] = hm(parse_hm(b["heure_debut"]))
        if b.get("table") is not None: self.d["table"] = str(b["table"])
        self._save(); return None

    # ---- horloge -------------------------------------------------------------------
    def now_v(self, now=None):
        if self.etat != "marche": return self.v0
        return self.v0 + ((now or time.time()) - self.t0) * self.d["facteur"]

    def start(self, table, heure):
        e = self.env
        if self.etat != "arret": return "L’horloge tourne déjà : arrêtez-la d’abord."
        t = next((x for x in self.d["tables"] if x["name"] == table), None)
        if not t: return "Choisissez une table horaire."
        if not t["lignes"]: return "La table « %s » est vide." % table
        v = parse_hm(heure)
        if v is None: return "Heure de début invalide (HH:MM)."
        self.d["table"] = table; self.d["heure_debut"] = hm(v); self._save()
        self.table = table; self.v0 = float(v); self.t0 = time.time(); self.etat = "marche"; self.fin = ""
        self.deps = []
        for l in t["lignes"]:
            h = parse_hm(l["heure"])
            self.deps.append(dict(l, h=h, etat="avant" if h < v else "prevu", msg="", t_try=0.0, v_lance=None, n0=0, retard=0))
        n = sum(1 for d in self.deps if d["etat"] == "prevu")
        e.addlog("Table horaire « %s » : horloge démarrée à %s (×%g), %d départ(s)%s" % (
            table, hm(v), self.d["facteur"], n, ", %d antérieur(s) à l’heure de début ignoré(s)" % (len(self.deps) - n) if n < len(self.deps) else ""))
        return None

    def pause(self):
        if self.etat == "marche": self.v0 = self.now_v(); self.etat = "pause"; self.env.addlog("Table horaire : horloge en pause à %s" % hm(self.v0))
        elif self.etat == "pause": self.t0 = time.time(); self.etat = "marche"; self.env.addlog("Table horaire : horloge relancée à %s" % hm(self.v0))

    def stop(self, why="arrêtée", now=None):
        if self.etat == "arret": return
        self.v0 = self.now_v(now); self.etat = "arret"; self.fin = why
        for d in self.deps:
            if d["etat"] in ("prevu", "attente"): d["etat"] = "non_joue"
        self.env.addlog("Table horaire « %s » : horloge %s à %s" % (self.table, why, hm(self.v0)))

    def suspend(self, why):
        """Arret d'urgence / voie coupee : l'horloge se met en pause (les trajets sont annules par ailleurs)."""
        if self.etat == "marche":
            self.v0 = self.now_v(); self.etat = "pause"; self.env.addlog("Table horaire : horloge en pause (%s) à %s" % (why, hm(self.v0)))

    # ---- departs -------------------------------------------------------------------
    def _avance(self, d):
        """Delai avant depart du trajet (s reels) : le lancement est avance d'autant pour s'ebranler a l'heure."""
        e = self.env
        if d["type"] == "trajet": td = e.trajdef(d["ref"])
        else:
            sq = e.seqdef(d["ref"]); st = (sq or {}).get("steps") or [{}]
            td = e.trajdef(st[0].get("name")) if st[0].get("t") == "traj" else None
        pre = e.clean_pre((td or {}).get("pre"))
        return pre["delai"] if pre else 0.0

    def _try(self, d, v, now):
        e = self.env; lo = d["loco"]
        if lo in e.traj.runs: return "%s a encore un trajet en cours" % lo
        for r in e.seq.runs.values():
            if r["train"] == lo: return "%s est occupée par la séquence « %s »" % (lo, r["seq"]["name"])
        if d["type"] == "trajet":
            td = e.trajdef(d["ref"])
            if not td: return "trajet « %s » introuvable" % d["ref"]
            res = e.traj.res.get(lo); d["n0"] = res[1] if res else 0
            return e.go_trajet(lo, td)
        sq = e.seqdef(d["ref"])
        if not sq: return "séquence « %s » introuvable" % d["ref"]
        if d["ref"] in e.seq.runs: return "la séquence « %s » tourne déjà" % d["ref"]
        st = sq.get("steps") or []
        if st and st[0].get("t") == "traj" and not e.start_ok(e.trajdef(st[0].get("name")) or {}, e.train_blocks(lo)):
            return "%s n’est pas au départ du premier trajet de la séquence" % lo
        if st and st[0].get("t") == "choix" and not any(e.start_ok(e.trajdef(n) or {}, e.train_blocks(lo)) for n in st[0].get("names", [])):
            return "%s n’est au départ d’aucun trajet du premier choix de la séquence" % lo
        e.seq.last_err.pop(d["ref"], None)
        return e.seq.start(dict(sq, train=lo))

    def tick(self, now):
        if self.etat == "arret" or not self.deps: return
        e = self.env; v = self.now_v(now); f = self.d["facteur"]; rmax = self.d["retard_max"] * 60
        for d in self.deps:
            if d["etat"] in ("prevu", "attente"):
                if self.etat != "marche": continue
                if d["etat"] == "attente": d["retard"] = max(0, int((v - d["h"]) // 60))
                if v + self._avance(d) * f < d["h"] or now < d["t_try"]: continue
                if v - d["h"] > rmax:
                    d["etat"] = "supprime"
                    e.addlog("Table horaire : %s %s (%s) supprimé, retard supérieur à %d min%s" % (d["heure"], d["label"] or d["ref"], d["loco"], self.d["retard_max"], " — " + d["msg"] if d["msg"] else ""))
                    continue
                err = self._try(d, v, now)
                if err:
                    if d["etat"] == "prevu": e.addlog("Table horaire : %s %s (%s) retardé : %s" % (d["heure"], d["label"] or d["ref"], d["loco"], err))
                    d["etat"] = "attente"; d["msg"] = err; d["t_try"] = now + RETRY_S; d["retard"] = max(0, int((v - d["h"]) // 60))
                    continue
                d["v_lance"] = v; d["retard"] = max(0, int((v + self._avance(d) * f - d["h"]) // 60)); d["msg"] = ""
                d["etat"] = "parti"
                e.addlog("Table horaire : départ %s %s — %s %s%s" % (d["heure"], d["label"] or "", d["type"], d["ref"],
                         " (%s)" % d["loco"] + (" avec %d min de retard" % d["retard"] if d["retard"] >= 1 else " à l’heure")))
            elif d["etat"] == "parti":
                if d["type"] == "trajet":
                    if d["loco"] not in e.traj.runs:
                        res = e.traj.res.get(d["loco"])
                        if res and res[1] > d["n0"]:
                            d["etat"] = {"ok": "arrive", "cancel": "annule"}.get(res[0], "interrompu"); d["v_fin"] = v
                else:
                    if d["ref"] not in e.seq.runs:
                        d["etat"] = "interrompu" if d["ref"] in e.seq.last_err else "termine"; d["v_fin"] = v
                        if d["etat"] == "interrompu": d["msg"] = e.seq.last_err[d["ref"]]
        if self.etat == "marche" and all(d["etat"] not in ("prevu", "attente", "parti") for d in self.deps):
            self.stop("arrêtée : fin de service", now)

    def snapshot(self):
        v = self.now_v()
        return {"etat": self.etat, "heure": hm(v), "v": v, "facteur": self.d["facteur"], "table": self.table, "fin": self.fin,
                "departs": [{k: d.get(k) for k in ("id", "heure", "loco", "type", "ref", "label", "etat", "msg", "retard")} for d in self.deps],
                "tables": self.d["tables"], "reglages": {k: self.d[k] for k in ("facteur", "retard_max", "heure_debut", "table")}}
