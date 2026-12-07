"""Arret automatique au marqueur d'un canton.

A l'entree du train dans un canton (detecteur), on connait la distance d'arret (marqueur 'arret') et le debut de
ralentissement ('ralenti'). Le freinage reel de la loco allonge la distance d'arret de extra(v) = offset + tau*v
(etalonnage du freinage), donc on commence la rampe plus tot. Rampe lineaire de v0 a la vitesse minimale, puis arret.
Distances en cm, vitesses en cm/s.
"""
A_MAX = 40.0      # deceleration maximale admise (cm/s2)
T_MIN = 0.4       # duree minimale d'une rampe (s)


def plan(v0, vmin, extra, ds, dstop):
    """Retourne (s, R, ok) : roule a vitesse constante sur s cm, puis rampe de R cm ; ok=False si impossible."""
    ex = extra(v0)
    if v0 <= vmin * 1.1: return max(0.0, dstop - ex), 0.0, True
    R = max(dstop - ds - 1.0, 0.0)
    s = dstop - R - ex
    if s >= 0: return s, R, True
    R_av = dstop - ex
    R_min = max((v0 * v0 - vmin * vmin) / (2 * A_MAX), (v0 + vmin) / 2 * T_MIN)
    if R_av >= R_min: return 0.0, R_av, True
    return 0.0, R_min, False


class Approche:
    def __init__(self, drive, log=lambda t: None):
        self.drive, self.log = drive, log
        self.armed = {}      # train -> canton impose (ou None = prochain canton)
        self.act = {}        # train -> etat de l'approche en cours

    def arm(self, train, block=None):
        self.act.pop(train, None); self.armed[train] = block

    def cancel(self, train):
        if train is None: return
        self.armed.pop(train, None); self.act.pop(train, None)

    def cancel_all(self):
        self.armed.clear(); self.act.clear()

    def on_entry(self, train, block, now, m):
        if train not in self.armed: return
        want = self.armed[train]
        if want and want != block: return
        s, R, ok = plan(m["v0"], m["vmin"], m["extra"], m["ds"], m["dstop"])
        del self.armed[train]
        v0, vmin = m["v0"], m["vmin"]
        T = 2 * R / (v0 + vmin) if R > 0 else 0.0
        if not ok: self.log("%s : %s : distance trop courte pour freiner à fond, arrêt un peu après le marqueur" % (train, block))
        self.log("%s : approche de %s : %.0f cm à %.0f km/h puis rampe de %.0f cm (%.1f s)" % (
            train, block, s, v0 * 3.6 * 87.1 / 100.0, R, T))
        self.act[train] = dict(block=block, st="WAIT", t_cmd=now + s / v0, t0=None, T=T, v0=v0, vmin=vmin,
                               cran_of=m["cran_of"], avant=m["avant"], cran=None)

    def tick(self, now):
        for tr in list(self.act):
            a = self.act.get(tr)
            if not a: continue
            if a["st"] == "WAIT":
                if now < a["t_cmd"]: continue
                a["st"] = "RAMP"; a["t0"] = a["t_cmd"]
            if a["st"] == "RAMP":
                e = now - a["t0"]
                if a["T"] <= 0 or e >= a["T"]:
                    self.drive(tr, a["avant"], 0); self.act.pop(tr, None)
                    self.log("%s : arrêt commandé (%s)" % (tr, a["block"])); continue
                v = a["v0"] + (a["vmin"] - a["v0"]) * e / a["T"]
                c = a["cran_of"](v)
                if c != a["cran"]:
                    a["cran"] = c; self.drive(tr, a["avant"], c)

    def snapshot(self):
        return {"armes": {t: b for t, b in self.armed.items()},
                "en_cours": {t: a["block"] for t, a in self.act.items()}}
