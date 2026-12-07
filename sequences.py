"""Sequences de trajets : enchainement de trajets enregistres, pauses et choix, pour une loco, avec repetition."""
import random, time

RETRY_S = 5.0
MAX_TRIES = 12


class Sequences:
    def __init__(self, env, traj):
        self.env, self.traj = env, traj
        self.runs = {}            # nom de sequence -> etat
        self.last_err = {}

    # ---- commandes -------------------------------------------------------------
    def start(self, sq):
        e = self.env; name = sq["name"]
        if name in self.runs: return "La séquence « %s » tourne déjà." % name
        tr = sq["train"]
        if not sq.get("steps"): return "La séquence « %s » est vide." % name
        for r in self.runs.values():
            if r["train"] == tr: return "La loco %s est déjà utilisée par la séquence « %s »." % (tr, r["seq"]["name"])
        if tr in self.traj.runs: return "La loco %s a déjà un trajet en cours." % tr
        self.runs[name] = dict(seq=sq, train=tr, i=0, count=0, state="IDLE", t=0.0, tries=0, msg="", n0=0, label="")
        e.addlog("Séquence « %s » démarrée avec %s" % (name, tr))
        return None

    def stop(self, name, cancel=True):
        r = self.runs.pop(name, None)
        if not r: return
        if cancel and r["state"] == "TRAJET": self.traj.cancel(r["train"])
        self.env.addlog("Séquence « %s » arrêtée" % name)

    def stop_all(self):
        for n in list(self.runs): self.stop(n)

    def cancel_all(self):                       # arret d'urgence : les trajets sont deja annules
        for n in list(self.runs): self.runs.pop(n, None)

    # ---- boucle ------------------------------------------------------------------
    def tick(self, now):
        for name in list(self.runs):
            r = self.runs.get(name)
            if not r: continue
            st = r["state"]
            if st == "IDLE" or (st == "RETRY" and now >= r["t"]): self._launch(name, r, now)
            elif st == "TRAJET":
                if r["train"] not in self.traj.runs:
                    res = self.traj.res.get(r["train"])
                    if res and res[1] > r["n0"]:
                        if res[0] == "ok": self._after_trajet(r, now)
                        else: self._error(name, "trajet %s : %s" % (r["label"], "annulé" if res[0] == "cancel" else "interrompu"))
            elif st == "PAUSE" and now >= r["t"]: self._next(name, r, now)

    def _step(self, r): return r["seq"]["steps"][r["i"]]

    def _launch(self, name, r, now):
        e = self.env; s = self._step(r); t = s.get("t")
        if t == "pause":
            r["state"] = "PAUSE"; r["t"] = now + float(s.get("s", 0)); r["label"] = "pause %.0f s" % float(s.get("s", 0)); return
        if t == "choix":
            cur = e.train_blocks(r["train"])
            ok = [n for n in s.get("names", []) if e.start_ok(e.trajdef(n) or {}, cur)]
            if not ok:
                return self._retry(name, r, now, "aucun trajet du choix ne part d’ici (%s)" % ", ".join(cur) or "position inconnue")
            nm = random.choice(ok)
        else:
            nm = s.get("name")
        d = e.trajdef(nm)
        if not d: return self._error(name, "trajet « %s » introuvable" % nm)
        r["label"] = nm
        res = self.traj.res.get(r["train"]); r["n0"] = res[1] if res else 0
        err = e.go_trajet(r["train"], d)
        if err: return self._retry(name, r, now, err)
        r["state"] = "TRAJET"; r["tries"] = 0; r["msg"] = ""

    def _retry(self, name, r, now, msg):
        r["tries"] += 1; r["msg"] = msg
        if r["tries"] > MAX_TRIES: return self._error(name, msg)
        r["state"] = "RETRY"; r["t"] = now + RETRY_S

    def _after_trajet(self, r, now):
        r["state"] = "PAUSE"; r["t"] = now + float(r["seq"].get("dwell", 3) or 0)

    def _next(self, name, r, now):
        sq = r["seq"]; r["i"] += 1
        if r["i"] >= len(sq["steps"]):
            loop = int(sq.get("loop", 0) or 0); r["count"] += 1
            if loop == -1 or r["count"] < max(loop, 1):
                r["i"] = 0
            else:
                self.env.addlog("Séquence « %s » terminée" % name); self.runs.pop(name, None); return
        r["state"] = "IDLE"

    def _error(self, name, msg):
        self.runs.pop(name, None); self.env.addlog("Séquence « %s » interrompue : %s" % (name, msg))
        self.last_err[name] = msg

    def snapshot(self):
        out = {}
        for n, r in self.runs.items():
            out[n] = {"train": r["train"], "etat": r["state"], "i": r["i"], "n": len(r["seq"]["steps"]), "label": r["label"],
                      "tour": r["count"] + 1, "loop": r["seq"].get("loop", 0), "msg": r["msg"]}
        return {"en_cours": out, "erreurs": dict(self.last_err)}
