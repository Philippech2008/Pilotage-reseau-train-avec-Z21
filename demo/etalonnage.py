"""Etalonnage de la vitesse d'une loco par aller-retour sur le canton de reference (circuit choisi dans l'onglet Reseau).
Les noms ci-dessous sont ceux de l'ancien reseau (depart Canton 28, mesure Canton 29, sortie Canton 34), a titre d'exemple.

Methode (comme Train Controller) : la loco part du Canton 28, face au Canton 29, a une centaine de cm de la limite.
 - ALLER   : depart au cran voulu ; temps entre l'entree dans le Canton 29 et l'entree dans le Canton 34 -> vitesse en marche avant ;
             la loco continue d'environ 1 m dans le Canton 34, puis s'arrete.
 - RETOUR  : meme cran en marche arriere ; temps entre l'entree dans le Canton 29 et l'entree dans le Canton 28 -> vitesse en marche arriere ;
             la loco continue d'environ 1 m dans le Canton 28 et s'arrete : elle est prete pour le cran suivant.
Un seul passage mesure donc les deux sens. La longueur du Canton 29 (mesuree a la main, valeur precise) est celle de la reference.
"""
import statistics

REF_LEN = 284.0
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
STOP_WAIT = 5.0
ELAN = 100.0              # distance (cm) parcourue apres le second detecteur = elan du passage suivant
LIBRE = ("IDLE", "DONE", "ERROR")


def _attente(v, longueur, mini):
    """Delai maxi (s) pour parcourir 'longueur' cm a v cm/s : tres genereux (la vitesse reelle peut etre bien plus faible que l'estimation)."""
    return max(6.0 * longueur / max(v, 0.3) + 30.0, mini)


class Etalonnage(_Circuit):
    def __init__(self, drive, turnout, check_placed, on_done, log, is_free=lambda b: True):
        self.drive, self.turnout, self.check_placed, self.on_done, self.log = drive, turnout, check_placed, on_done, log
        self.is_free = is_free
        self.state, self.msg = "IDLE", ""
        self.name = None
        self.plan = []; self.idx = 0
        self.f = {}; self.b = {}                      # cran -> [vitesses cm/s] (avant, arriere)
        self.est = {True: {}, False: {}}
        self.t1 = None; self.t_next = 0.0; self.t_stop = 0.0; self.deadline = None; self.cur = 0
        self.res_f = []; self.res_b = []
        self.ref = REF_LEN; self.elan = ELAN

    @property
    def results(self): return self.res_f + self.res_b
    @property
    def avant(self): return True

    # ---- commandes ------------------------------------------------------
    def start(self, name, crans, est_f, est_b, cont, passes, now, ref_len=REF_LEN, elan=ELAN, circuit=None):
        """est_f / est_b : cran -> vitesse estimee (cm/s) avant / arriere ; cont = {True: (cran, cm/s), False: (cran, cm/s)} :
        allure de deplacement apres le second detecteur."""
        if self.state not in LIBRE: return "Un étalonnage est déjà en cours."
        self._circuit(circuit)
        err = self.check_placed(name, True)
        if err: return err
        for blk in (self.bm, self.bf):
            if not self.is_free(blk): return "%s est occupé : dégagez-le avant de lancer l’étalonnage." % blk
        crans = sorted(set(int(c) for c in crans))
        if not crans: return "Aucune vitesse à mesurer."
        self.name, self.cont, self.ref, self.elan = name, cont, float(ref_len), float(elan)
        self.est = {True: est_f, False: est_b}
        self.plan = [c for c in crans for _ in range(max(1, int(passes)))]
        self.idx, self.f, self.b, self.res_f, self.res_b = 0, {}, {}, [], []
        self.state, self.t_next, self.deadline = "PREP", now + 4.0, None
        self.msg = self._set_turnouts()
        self.log("Étalonnage de %s : %d passage(s) aller-retour, référence %.1f cm" % (name, len(self.plan), self.ref))
        return None

    def abort(self, reason):
        if self.state in LIBRE: return
        self.drive(self.name, True, 0)
        self.state, self.msg = "ERROR", reason
        self.log("Étalonnage interrompu : " + reason)

    def stop(self): self.abort("arrêté par l'utilisateur")

    # ---- evenements ------------------------------------------------------
    def on_block(self, block, occ, now):
        if not occ: return
        s = self.state
        if s == "F0" and block == self.bm:
            self.t1, self.state = now, "F1"
            self.deadline = now + _attente(self._v(True), self.ref, 600)
            self.msg = "Aller : mesure sur %s (cran %d)…" % (self.bm, self.cur)
        elif s == "F1" and block == self.bf:
            dt = now - self.t1
            if dt <= 0: return
            self.f.setdefault(self.cur, []).append(self.ref / dt)
            self.log("Étalonnage cran %d avant : %.1f cm/s" % (self.cur, self.ref / dt))
            self._continue(now, True, "FC")
        elif s == "B0" and block == self.bm:
            self.t1, self.state = now, "B1"
            self.deadline = now + _attente(self._v(False), self.ref, 600)
            self.msg = "Retour : mesure sur %s (cran %d)…" % (self.bm, self.cur)
        elif s == "B1" and block == self.bb:
            dt = now - self.t1
            if dt <= 0: return
            self.b.setdefault(self.cur, []).append(self.ref / dt)
            self.log("Étalonnage cran %d arrière : %.1f cm/s" % (self.cur, self.ref / dt))
            self._continue(now, False, "BC")

    def tick(self, now):
        s = self.state
        if s in LIBRE: return
        if self.deadline and now > self.deadline:
            return self.abort("délai dépassé (%s) : la loco est-elle bloquée ou un canton n'a-t-il pas été détecté ?" % s)
        if s == "PREP" and now >= self.t_next: self._launch_f(now)
        elif s in ("FC", "BC") and now >= self.t_stop:                 # fin de l'elan : arret
            self.drive(self.name, s == "FC", 0)
            self.state, self.t_next = ("FW" if s == "FC" else "BW"), now + STOP_WAIT
            self.deadline = None
        elif s == "FW" and now >= self.t_next: self._launch_b(now)
        elif s == "BW" and now >= self.t_next:
            self.idx += 1; self._launch_f(now)

    # ---- interne ---------------------------------------------------------
    def _v(self, fwd):
        return max(self.est[fwd].get(self.cur, 5.0), 0.3)

    def _continue(self, now, fwd, nxt):
        cran, v = self.cont[fwd]
        self.drive(self.name, fwd, cran)
        self.t_stop = now + self.elan / max(v, 1.0)
        self.state, self.deadline = nxt, self.t_stop + 30
        self.msg = "%s : on continue d'environ %d cm…" % ("Aller" if fwd else "Retour", self.elan)

    def _launch_f(self, now):
        if self.idx >= len(self.plan): return self._finish()
        for blk in (self.bm, self.bf):
            if not self.is_free(blk): return self.abort("%s est occupé : la loco n'est pas entièrement dans %s" % (blk, self.bb))
        self.cur = self.plan[self.idx]; self.t1 = None
        self.drive(self.name, True, self.cur); self.state = "F0"
        self.deadline = now + _attente(self._v(True), self.elan + 150, 900)
        self.msg = "Aller au cran %d (passage %d/%d)…" % (self.cur, self.idx + 1, len(self.plan))

    def _launch_b(self, now):
        for blk in (self.bm, self.bb):
            if not self.is_free(blk):
                if now - self.t_next > 60: return self.abort("%s est resté occupé après l’aller" % blk)
                return                                              # on attend (tick suivant)
        self.t1 = None
        self.drive(self.name, False, self.cur); self.state = "B0"
        self.deadline = now + _attente(self._v(False), self.elan + 150, 900)
        self.msg = "Retour au cran %d (passage %d/%d)…" % (self.cur, self.idx + 1, len(self.plan))

    @staticmethod
    def _rows(samples):
        return [{"cran": c, "cm_s": round(statistics.mean(v), 2), "n": len(v),
                 "ecart": round(100.0 * (max(v) - min(v)) / statistics.mean(v), 1)} for c, v in sorted(samples.items())]

    def _finish(self):
        self.drive(self.name, True, 0)
        self.res_f, self.res_b = self._rows(self.f), self._rows(self.b)
        self.state, self.msg, self.deadline = "DONE", "Étalonnage terminé : courbes avant et arrière enregistrées.", None
        if self.res_f: self.on_done(self.name, True, self.res_f)
        if self.res_b: self.on_done(self.name, False, self.res_b)

    def snapshot(self):
        return {"etat": self.state, "loco": self.name, "avant": True, "message": self.msg,
                "progres": [min(self.idx, len(self.plan)), len(self.plan)], "cran": self.cur,
                "resultats": self.results}
