"""Etalonnage du freinage : retard (temps mort) de la loco entre l'ordre de ralentir et la vitesse reelle.

Meme principe aller-retour que l'etalonnage de vitesse (Canton 28 -> 29 -> 34 puis retour), la reference etant le Canton 29 (longueur connue) :
la loco roule a vitesse constante ; a l'entree dans le Canton 29 on lui impose une rampe de deceleration de longueur theorique LR jusqu'a la
vitesse minimale, puis on l'arrete. Elle avance ensuite lentement jusqu'au detecteur suivant (Canton 34 a l'aller, Canton 28 au retour).
Comme la longueur du Canton 29 est connue, on en deduit ou elle s'est arretee, donc l'allongement du freinage par rapport a la theorie :
extra = a + tau x v0.   L'aller mesure la marche avant, le retour la marche arriere.
"""
import statistics

B_MID, B_FWD, B_BACK = "Canton 29", "Canton 34", "Canton 28"     # valeurs par defaut (ancien reseau) ; remplacees par le circuit choisi


class _Circuit:
    """Circuit d'etalonnage : depart (bb) -> mesure (bm) -> sortie (bf), aiguilles a positionner avant de partir."""
    bm, bf, bb, aig = B_MID, B_FWD, B_BACK, [("A42", "devie"), ("A50", "devie")]

    def _circuit(self, c):
        if c: self.bm, self.bf, self.bb, self.aig = c["mesure"], c["sortie"], c["depart"], [tuple(x) for x in c.get("aiguilles", [])]
        self.noms = (c or {}).get("noms") or {}

    def _set_turnouts(self):
        for tid, pos in self.aig: self.turnout(tid, pos)
        return ("Préparation : " + ", ".join("%s %s" % (getattr(self, "noms", {}).get(t, t), "droite" if p == "droit" else "déviée") for t, p in self.aig) + ".") if self.aig else "Préparation…"
LR = 100.0               # longueur theorique de la rampe (cm)
TAU_DEMARRAGE = 0.3      # temps pris par la loco pour atteindre la vitesse de rampement (s)
STOP_WAIT = 5.0
ELAN = 100.0
LIBRE = ("IDLE", "DONE", "ERROR")


class EtalonnageFreinage(_Circuit):
    def __init__(self, drive, turnout, check_placed, on_done, log, is_free=lambda b: True):
        self.drive, self.turnout, self.check_placed, self.on_done, self.log = drive, turnout, check_placed, on_done, log
        self.is_free = is_free
        self.state, self.msg = "IDLE", ""
        self.name = None
        self.plan = []; self.idx = 0
        self.samples = {True: [], False: []}
        self.results = []; self.fit = {}
        self.deadline = None; self.t_next = 0.0
        self.fwd = True

    @property
    def avant(self): return True

    # ---- commandes -----------------------------------------------------------
    def start(self, name, crans, par_sens, passes, now, dist, elan=ELAN, circuit=None):
        """par_sens[avant] = dict(cm_s=f(cran), cran_of=f(v), vmin=cm/s au seuil, creep=cran de rampement, cont=(cran, cm/s)) ;
        dist = longueur de reference (Canton 29, cm)."""
        if self.state not in LIBRE: return "Un étalonnage est déjà en cours."
        self._circuit(circuit)
        err = self.check_placed(name, True)
        if err: return err
        for b in (self.bm, self.bf):
            if not self.is_free(b): return "%s est occupé : placez la loco entièrement dans %s." % (b, self.bb)
        crans = sorted(set(int(c) for c in crans))
        if not crans: return "Aucune vitesse à mesurer."
        self.name, self.P, self.dist, self.elan = name, par_sens, float(dist), float(elan)
        self.plan = [c for c in crans for _ in range(max(1, int(passes)))]
        self.idx, self.samples, self.results, self.fit = 0, {True: [], False: []}, [], {}
        self.state, self.t_next, self.deadline = "PREP", now + 4.0, None
        self.msg = self._set_turnouts()
        self.log("Étalonnage du freinage de %s : %d essai(s) aller-retour" % (name, len(self.plan)))
        return None

    def abort(self, reason):
        if self.state in LIBRE: return
        self.drive(self.name, self.fwd, 0)
        self.state, self.msg = "ERROR", reason
        self.log("Freinage interrompu : " + reason)

    def stop(self): self.abort("arrêté par l'utilisateur")

    # ---- evenements ------------------------------------------------------------
    def _target(self):          # detecteur d'arrivee (fin de l'approche lente) selon le sens
        return self.bf if self.fwd else self.bb

    def on_block(self, block, occ, now):
        s = self.state
        if not occ or s in LIBRE: return
        P = self.P[self.fwd]
        if s == "RUN" and block == self.bm:
            self.t0 = now; self.state = "RAMP"; self.last_cran = self.cur
            self.T = 2 * LR / (self.v0 + P["vmin"])
            self.msg = "Freinage au cran %d, %s (essai %d/%d)…" % (self.cur, "avant" if self.fwd else "arrière", self.idx + 1, len(self.plan))
            self.deadline = now + self.T + 3 * STOP_WAIT + 30
        elif s in ("RAMP", "STOPW") and block == self._target():              # a depasse la reference
            self.log("Freinage : la loco a dépassé le détecteur au cran %d (%s) — essai ignoré" % (self.cur, "avant" if self.fwd else "arrière"))
            self._after(now)
        elif s == "CREEP" and block == self._target():
            x = self.dist - P["v_creep"] * max(0.0, now - self.t_c - TAU_DEMARRAGE)
            self.samples[self.fwd].append((self.v0, x))
            self.log("Freinage cran %d %s : arrêt à %.0f cm de l'entrée de %s (théorie %.0f)" % (self.cur, "avant" if self.fwd else "arrière", x, self.bm, LR))
            self._after(now)

    def tick(self, now):
        s = self.state
        if s in LIBRE: return
        if self.deadline and now > self.deadline:
            return self.abort("délai dépassé (%s) : loco bloquée ou canton non détecté ?" % s)
        P = self.P[self.fwd]
        if s == "PREP" and now >= self.t_next: self._launch(now, True)
        elif s == "RAMP":
            e = now - self.t0
            if e >= self.T:
                self.drive(self.name, self.fwd, 0); self.state, self.t_next = "STOPW", now + STOP_WAIT
            else:
                v = self.v0 + (P["vmin"] - self.v0) * e / self.T
                c = P["cran_of"](v)
                if c != self.last_cran: self.last_cran = c; self.drive(self.name, self.fwd, c)
        elif s == "STOPW" and now >= self.t_next:
            self.drive(self.name, self.fwd, P["creep"]); self.t_c = now; self.state = "CREEP"
            self.msg = "Approche lente jusqu'au détecteur…"
            self.deadline = now + max(6 * self.dist / max(P["v_creep"], 0.3) + 30, 600)
        elif s == "AFTER" and now >= self.t_next:                              # arret apres l'approche : on s'elance de ~1 m
            cran, v = P["cont"]
            self.drive(self.name, self.fwd, cran); self.t_stop = now + self.elan / max(v, 1.0)
            self.state, self.deadline = "CONT", self.t_stop + 30
            self.msg = "On continue d'environ %d cm…" % self.elan
        elif s == "CONT" and now >= self.t_stop:
            self.drive(self.name, self.fwd, 0); self.state, self.t_next, self.deadline = "SETTLE", now + STOP_WAIT, None
        elif s == "WAITL": self._launch(now, self.want)
        elif s == "SETTLE" and now >= self.t_next:
            if self.fwd: self._launch(now, False)
            else: self.idx += 1; self._launch(now, True)

    # ---- interne -----------------------------------------------------------------
    def _after(self, now):
        self.drive(self.name, self.fwd, 0)
        self.state, self.t_next, self.deadline = "AFTER", now + STOP_WAIT, None

    def _launch(self, now, fwd):
        if self.idx >= len(self.plan): return self._finish()
        need = (self.bm, self.bf) if fwd else (self.bm, self.bb)
        for b in need:
            if not self.is_free(b):
                if self.state != "WAITL": self.t_wait = now
                if now - self.t_wait > 60: return self.abort("le %s est resté occupé : la loco n'est pas dégagée" % b)
                self.state, self.want = "WAITL", fwd; return              # on reessaie au tick suivant
        self.fwd = fwd
        self.cur = self.plan[self.idx]; self.v0 = self.P[fwd]["cm_s"](self.cur)
        self.drive(self.name, fwd, self.cur)
        self.state = "RUN"; self.msg = "%s au cran %d (essai %d/%d)…" % ("Aller" if fwd else "Retour", self.cur, self.idx + 1, len(self.plan))
        self.deadline = now + max(6 * (self.elan + 150) / max(self.v0, 0.3) + 30, 900)

    def _finish(self):
        self.drive(self.name, True, 0)
        rows_all = []; self.fit = {}
        for avant in (True, False):
            pts = [(v, x - LR) for v, x in self.samples[avant]]
            by = {}
            for v, e in pts: by.setdefault(round(v, 2), []).append(e)
            rows = [{"v0": v, "extra": round(statistics.mean(es), 1), "n": len(es), "avant": avant} for v, es in sorted(by.items())]
            rows_all += rows
            if len({v for v, _ in pts}) >= 2:
                b, a = statistics.linear_regression([v for v, _ in pts], [e for _, e in pts])
                self.fit[avant] = {"tau": round(b, 3), "offset": round(a, 1)}
                self.on_done(self.name, avant, self.fit[avant], [r for r in rows])
        self.results = rows_all
        self.state, self.deadline = "DONE", None
        if self.fit:
            self.msg = "Étalonnage terminé : " + " ; ".join("%s : retard %.2f s, décalage %.1f cm" % ("avant" if k else "arrière", f["tau"], f["offset"]) for k, f in sorted(self.fit.items(), reverse=True))
        else: self.msg = "Terminé : trop peu de mesures valides."

    def snapshot(self):
        return {"etat": self.state, "loco": self.name, "avant": True, "message": self.msg,
                "progres": [min(self.idx, len(self.plan)), len(self.plan)], "resultats": self.results,
                "fit": ({("avant" if k else "arriere"): v for k, v in self.fit.items()} or None) if self.state == "DONE" else None}
