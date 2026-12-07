"""Generation des liaisons entre cantons (tco["links"]) a partir du dessin de l'editeur.

On part de chaque extremite de canton ou de zone et on suit la voie de case en case : voies simples, croisements,
ponts (voie du dessous), aiguilles (une branche par position, avec sa condition), TJD, renvois entre pages.
On s'arrete au premier canton ou zone rencontre (lien), sur un heurtoir (terminus) ou sur une voie qui ne mene
a rien (incoherence signalee).

Format produit (celui de tracker.py / trajets.py / signaux.py) :
  links[canton]["1"|"2"] = [{"to": voisin, "end": 1|2 (extremite d'entree du voisin), "cond": [[aiguille, "droit"|"devie"], ...]}]
Extremite 1 = cote gauche (ou haut pour un canton vertical), 2 = cote droit (ou bas).
Champs supplementaires facultatifs : "xing" = croisements a niveau traverses (un seul train a la fois) ;
"pointe" = aiguilles abordees par le talon (en pointe) : pour une aiguille talonnable (non motorisee), le train suit
alors sa position de repos ; abordee par une branche (en talon), elle se franchit quelle que soit sa position.
"""

DIRS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
V = {"N": (0, -1), "NE": (1, -1), "E": (1, 0), "SE": (1, 1), "S": (0, 1), "SW": (-1, 1), "W": (-1, 0), "NW": (-1, -1)}
OPP = {"N": "S", "S": "N", "E": "W", "W": "E", "NE": "SW", "SW": "NE", "NW": "SE", "SE": "NW"}
QD = {"h": ("W", "E"), "v": ("N", "S"), "dd": ("NW", "SE"), "dm": ("SW", "NE")}
QS = {"h": (0, 1), "v": (1, 0), "dd": (1, 1), "dm": (-1, 1)}
DN = {"N": "haut", "S": "bas", "E": "droite", "W": "gauche", "NE": "haut-droite", "NW": "haut-gauche", "SE": "bas-droite", "SW": "bas-gauche"}
POS = {"droit": "droite", "devie": "déviée"}
MAX_STEPS = 20000


def step(r, c, d): return r + V[d][1], c + V[d][0]


def q_cells(q):
    v = QS.get(q.get("o"), QS["h"])
    return [(q["r"] + v[0] * i, q["c"] + v[1] * i) for i in range(int(q["len"]))]


def q_ends(q):
    C, D = q_cells(q), QD.get(q.get("o"), QD["h"])
    return [(C[0][0], C[0][1], D[0]), (C[-1][0], C[-1][1], D[1])]


def tjd_routes(j):
    """{(port_a, port_b): [[aiguille, pos], ...]} ; lignes droites a-b et c-d, courbes a-d et c-b."""
    if j.get("routes"):
        return {tuple(k.split("-")): v for k, v in j["routes"].items()}
    a, b, c, d = j["ports"]; t1, t2 = j.get("t1"), j.get("t2")
    if t2:
        return {(a, b): [[t1, "droit"], [t2, "droit"]], (c, d): [[t1, "devie"], [t2, "devie"]],
                (a, d): [[t1, "droit"], [t2, "devie"]], (c, b): [[t1, "devie"], [t2, "droit"]]}
    return {(a, b): [[t1, "droit"]], (c, d): [[t1, "droit"]], (a, d): [[t1, "devie"]], (c, b): [[t1, "devie"]]}


def _add_cond(cond, extra):
    """Ajoute des conditions ; None si contradiction (meme aiguille dans deux positions)."""
    out = list(cond)
    for t, p in extra:
        old = next((x for x in out if x[0] == t), None)
        if old is None: out.append([t, p])
        elif old[1] != p: return None
    return out


def _ckey(cond): return tuple(sorted((t, p) for t, p in cond))


class Plan:
    def __init__(self, tco, tnames=None):
        self.tco = tco
        self.tnames = tnames or {}                     # id aiguille -> nom (pour les messages)
        self.pname = {p["id"]: p.get("name", p["id"]) for p in tco.get("pages", [])} or {None: ""}
        self.own = {}                                  # (page, r, c, direction) -> (type, element, extremite)
        self.issues = []
        self.blocks = {}
        for q in tco.get("cantons", []):
            if not q.get("name"): continue
            self.blocks[q["name"]] = q
            for i, (r, c, d) in enumerate(q_ends(q)): self.own[(q.get("p"), r, c, d)] = ("bloc", q, i + 1)
        for t in tco.get("tracks", []):
            for d in t["d"]: self.own[(t.get("p"), t["r"], t["c"], d)] = ("voie", t, None)
        for t in tco.get("turnouts", []):
            for d in (t["stem"], t["straight"], t["diverge"]): self.own[(t.get("p"), t["row"], t["col"], d)] = ("aig", t, None)
        for j in tco.get("tjd", []):
            for d in j["ports"]: self.own[(j.get("p"), j["row"], j["col"], d)] = ("tjd", j, None)
        for b in tco.get("butoirs", []): self.own[(b.get("p"), b["r"], b["c"], b["dir"])] = ("butoir", b, None)
        lab = {}
        for rv in tco.get("renvois", []):
            self.own[(rv.get("p"), rv["r"], rv["c"], rv["dir"])] = ("renvoi", rv, None)
            lab.setdefault((rv.get("label") or "").strip(), []).append(rv)
        self.twin = {}
        for k, L in lab.items():
            if k and len(L) == 2: self.twin[L[0]["id"]], self.twin[L[1]["id"]] = L[1], L[0]

    def where(self, p, r, c):
        return "%sligne %d, colonne %d" % (("page « %s », " % self.pname.get(p, p)) if len(self.pname) > 1 else "", r, c)

    def tn(self, i): return self.tnames.get(i, i)

    def cond_txt(self, cond):
        return ", ".join("%s %s" % (self.tn(t), POS[p]) for t, p in cond) if cond else "sans aiguille"

    def walk(self, p, r, c, d):
        """Suit la voie qui sort de la case (r,c) par la direction d. Retourne une liste de resultats :
        ("bloc", nom, extremite, cond, cases, xing, pointe) | ("butoir", cond) | ("fin", cond, (p,r,c,d)) | ("boucle", cond, (p,r,c))"""
        out, stack, n = [], [(p, r, c, d, [], [], [], frozenset(), [])], 0
        while stack:
            p, r, c, d, cond, cells, xing, seen, pte = stack.pop(); n += 1
            if n > MAX_STEPS: out.append(("boucle", cond, (p, r, c))); break
            r2, c2 = step(r, c, d); din = OPP[d]; k = (p, r2, c2, din)
            own = self.own.get(k)
            if own is None: out.append(("fin", cond, (p, r, c, d))); continue
            if k in seen: out.append(("boucle", cond, (p, r2, c2))); continue
            seen = seen | {k}; cells = cells + [(p, r2, c2)]
            kind, o, end = own
            if kind == "bloc": out.append(("bloc", o["name"], end, cond, cells, xing, pte)); continue
            if kind == "butoir": out.append(("butoir", cond)); continue
            if kind == "voie":
                D = o["d"]
                if len(D) == 2: stack.append((p, r2, c2, D[1] if din == D[0] else D[0], cond, cells, xing, seen, pte))
                else:
                    pair = D[0:2] if din in D[0:2] else D[2:4]
                    stack.append((p, r2, c2, pair[1] if din == pair[0] else pair[0], cond, cells, xing + [o["id"]], seen, pte))
            elif kind == "aig":
                facing = din == o["stem"]
                if facing: br = ((o["straight"], "droit"), (o["diverge"], "devie"))
                else: br = ((o["stem"], "droit" if din == o["straight"] else "devie"),)
                for out_d, pos in br:
                    nc = _add_cond(cond, [[o["id"], pos]])
                    if nc is not None: stack.append((p, r2, c2, out_d, nc, cells, xing, seen, pte + [o["id"]] if facing else pte))
            elif kind == "tjd":
                for (a, b), cc in tjd_routes(o).items():
                    if din not in (a, b): continue
                    nc = _add_cond(cond, cc)
                    if nc is not None: stack.append((p, r2, c2, b if din == a else a, nc, cells, xing, seen, pte))
            elif kind == "renvoi":
                tw = self.twin.get(o["id"])
                if tw is None: out.append(("fin", cond, (p, r2, c2, din))); continue
                stack.append((tw.get("p"), tw["r"], tw["c"], tw["dir"], cond, cells + [(tw.get("p"), tw["r"], tw["c"])], xing, seen, pte))
        return out

    def generate(self, manual=None):
        links = {}
        used_pos, seen_t = set(), set()
        for name, q in self.blocks.items():
            links[name] = {"1": [], "2": []}
            for i, (r, c, d) in enumerate(q_ends(q)):
                e = str(i + 1); found = butoir = signaled = False; dedup = set()
                for res in self.walk(q.get("p"), r, c, d):
                    if res[0] == "bloc":
                        _, to, toe, cond, cells, xing, pte = res
                        key = (to, toe, _ckey(cond))
                        for t, pp in cond: used_pos.add((t, pp)); seen_t.add(t)
                        if key in dedup: continue
                        dedup.add(key); found = True
                        lk = {"to": to, "end": toe, "cond": cond, "_cells": [list(x) for x in cells]}
                        if xing: lk["xing"] = sorted(set(xing))
                        if pte: lk["pointe"] = sorted(set(pte))
                        links[name][e].append(lk)
                    elif res[0] == "butoir":
                        butoir = True
                        for t, pp in res[1]: used_pos.add((t, pp)); seen_t.add(t)
                    elif res[0] == "fin":
                        fp, fr, fc, fd = res[2]
                        self.issue("La voie qui part de %s (extrémité %s)%s s’arrête %s, vers %s, sans heurtoir ni canton."
                                   % (name, e, (" par " + self.cond_txt(res[1])) if res[1] else "", self.where(fp, fr, fc), DN[fd]),
                                   fp, fr, fc, "erreur"); signaled = True
                    elif res[0] == "boucle":
                        bp, br, bc = res[2]
                        self.issue("La voie qui part de %s (extrémité %s) tourne en rond sans rencontrer de canton (%s)."
                                   % (name, e, self.where(bp, br, bc)), bp, br, bc, "erreur"); signaled = True
                if not found and not butoir and not signaled:
                    self.issue("%s, extrémité %s : ne mène à aucun canton." % (name, e), q.get("p"), r, c, "erreur", name)
        self.apply_manual(links, manual or {})
        self.check_symmetry(links)
        self.check_turnouts(used_pos)
        self.loops = self.find_reversing(links)
        return links

    def issue(self, msg, p=None, r=None, c=None, niv="erreur", ref=None):
        it = {"msg": msg, "niv": niv, "p": p, "r": r, "c": c}
        if ref: it["ref"] = ref
        if it not in self.issues: self.issues.append(it)

    def apply_manual(self, links, man):
        for s in man.get("suppr", []):
            a, ea, b, eb = s.get("de"), str(s.get("ext")), s.get("vers"), int(s.get("ext2", 0))
            ck = _ckey(s["cond"]) if s.get("cond") is not None else None
            hit = False
            for (x, ex, y, ey) in ((a, ea, b, eb), (b, str(eb), a, int(ea))):
                L = links.get(x, {}).get(ex)
                if L is None: continue
                keep = [lk for lk in L if not (lk["to"] == y and lk["end"] == ey and (ck is None or _ckey(lk["cond"]) == ck))]
                hit |= len(keep) != len(L); links[x][ex] = keep
            if not hit: self.issue("Correction manuelle sans effet : liaison %s (%s) → %s (%s) introuvable." % (a, ea, b, eb), niv="info")
        for s in man.get("ajouts", []):
            a, ea, b, eb, cond = s.get("de"), str(s.get("ext")), s.get("vers"), int(s.get("ext2", 0)), s.get("cond") or []
            if a not in links or b not in links or ea not in ("1", "2") or eb not in (1, 2):
                self.issue("Correction manuelle invalide : %s (%s) → %s (%s)." % (a, ea, b, eb), niv="erreur"); continue
            for (x, ex, y, ey) in ((a, ea, b, eb), (b, str(eb), a, int(ea))):
                if not any(lk["to"] == y and lk["end"] == ey and _ckey(lk["cond"]) == _ckey(cond) for lk in links[x][ex]):
                    links[x][ex].append({"to": y, "end": ey, "cond": [list(c) for c in cond], "manuel": True})

    def check_symmetry(self, links):
        for a, E in links.items():
            for ea, L in E.items():
                for lk in L:
                    back = links.get(lk["to"], {}).get(str(lk["end"]), [])
                    if not any(x["to"] == a and x["end"] == int(ea) and _ckey(x["cond"]) == _ckey(lk["cond"]) for x in back):
                        self.issue("Liaison à sens unique : %s (%s) → %s (%s) sans retour." % (a, ea, lk["to"], lk["end"]), niv="erreur", ref=a)

    def check_turnouts(self, used):
        for t in self.tco.get("turnouts", []):
            for pos in ("droit", "devie"):
                if (t["id"], pos) not in used:
                    br = "voie directe" if pos == "droit" else "voie déviée"
                    self.issue("%s : la %s ne mène à aucun canton." % (self.tn(t["id"]), br), t.get("p"), t["row"], t["col"], "erreur", t["id"])
        for j in self.tco.get("tjd", []):
            for (a, b), cc in tjd_routes(j).items():
                if not all((t, p) in used for t, p in cc):
                    self.issue("%s : l’itinéraire %s – %s ne mène à aucun canton." % (j.get("name") or j["id"], DN[a], DN[b]),
                               j.get("p"), j["row"], j["col"], "erreur", j["id"])

    def find_reversing(self, links):
        """Boucles de retournement : on oriente chaque canton (+1/-1) pour que les liaisons relient une extremite 2
        a une extremite 1 ; une contradiction = un train peut revenir sur ses pas sans rebrousser = boucle de retournement."""
        sign, loops = {}, []
        for start in links:
            if start in sign: continue
            sign[start] = 1; todo = [start]
            while todo:
                a = todo.pop()
                for ea, L in links[a].items():
                    for lk in L:
                        b = lk["to"]
                        want = sign[a] if int(ea) != lk["end"] else -sign[a]
                        if b not in sign: sign[b] = want; todo.append(b)
                        elif sign[b] != want:
                            pair = tuple(sorted((a, b)))
                            if pair not in [tuple(sorted(x)) for x in loops]: loops.append((a, b))
        for a, b in loops:
            q = self.blocks.get(a) or {}
            self.issue("Boucle de retournement entre %s et %s : prévoir un module d’inversion de polarité (le suivi des trains, lui, gère le changement de sens)."
                       % (a, b) if a != b else "Boucle de retournement autour de %s : prévoir un module d’inversion de polarité." % a,
                       q.get("p"), q.get("r"), q.get("c"), "info", a)
        return loops


def generate(tco, turnouts=None):
    """Retourne (links a enregistrer, links avec les cases parcourues "_cells" pour l'editeur, remarques, boucles)."""
    pl = Plan(tco, {t["id"]: t.get("name") or t["id"] for t in (turnouts or [])})
    full = pl.generate(tco.get("links_manuels"))
    clean = {a: {e: [{k: v for k, v in lk.items() if k != "_cells"} for lk in L] for e, L in E.items()} for a, E in full.items()}
    return clean, full, pl.issues, pl.loops
