"""Conversion vitesse d'echelle (km/h) <-> cran DCC (0..126) a partir des profils de Train Controller.

Un profil = 15 points repartis sur les crans 0, 9, 18 ... 126. Un signe negatif marque un point non mesure :
la valeur absolue reste la vitesse estimee. Sous le seuil, la loco ne roule pas.
"""
import math

STEP = 126 / 14.0


def _pts(loco, forward):
    return [abs(v) for v in loco["avant" if forward else "arriere"]]


def seuil_cran(loco, forward=True):
    """Premier cran DCC auquel la loco roule sans a-coups."""
    s = loco["seuil_avant" if forward else "seuil_arriere"]
    return max(1, math.ceil(s * 126 / 1000.0))


def _tc(loco, cran, forward):
    p = _pts(loco, forward)
    x = min(max(cran, 0), 126) / STEP
    i = min(int(x), 13)
    return p[i] + (p[i + 1] - p[i]) * (x - i)


def _facteur(loco, cran, forward):
    """Rapport (vitesse mesuree par notre etalonnage) / (courbe Train Controller), interpole entre crans mesures."""
    own = loco.get("propre_avant" if forward else "propre_arriere")
    if not own or not own.get("crans"): return 1.0
    cs, vs = own["crans"], own["kmh"]
    rs = [v / max(_tc(loco, c, forward), 1e-6) for c, v in zip(cs, vs)]
    if cran <= cs[0]: return rs[0]
    if cran >= cs[-1]: return rs[-1]
    for k in range(len(cs) - 1):
        if cs[k] <= cran <= cs[k + 1]:
            f = (cran - cs[k]) / float(cs[k + 1] - cs[k]); return rs[k] + (rs[k + 1] - rs[k]) * f
    return 1.0


def kmh(loco, cran, forward=True, brut=False):
    """Vitesse d'echelle (km/h) pour un cran DCC. brut=True : courbe de Train Controller sans correction."""
    if cran < seuil_cran(loco, forward): return 0.0
    v = _tc(loco, cran, forward)
    return v if brut else v * _facteur(loco, cran, forward)


def vitesse_min(loco, forward=True):
    return kmh(loco, seuil_cran(loco, forward), forward)


def cm_s(loco, cran, forward=True, brut=False, echelle=87.1):
    """Vitesse reelle (cm/s) sur le reseau."""
    return kmh(loco, cran, forward, brut) / 3.6 * 100.0 / echelle


def cran_pour(loco, v, forward=True, brut=False):
    """Cran DCC dont la vitesse est la plus proche de v (km/h). 0 si v <= 0 ; jamais sous le seuil."""
    if v <= 0: return 0
    lo = seuil_cran(loco, forward)
    best, err = lo, abs(kmh(loco, lo, forward, brut) - v)
    for c in range(lo, 127):
        e = abs(kmh(loco, c, forward, brut) - v)
        if e < err: best, err = c, e
    return best


def cran_valide(loco, cran, forward=True):
    """Cran a envoyer reellement : 0 (arret) ou au moins le seuil de roulage.
    Les crans 1 a seuil-1 font seulement grogner le moteur sans faire avancer la loco."""
    cran = max(0, min(126, int(cran)))
    if cran == 0: return 0
    return max(cran, seuil_cran(loco, forward))
