"""Mesure automatique des longueurs de cantons.

Une loco etalonnee enchaine de petits trajets a allure constante : pour chaque canton C a mesurer, elle le traverse en entier
(entree dans C -> entree dans le canton suivant D) ; la distance est vitesse reelle x temps (voir mesures.py).
Seuls les passages a vitesse stable sont retenus (la consigne ne doit pas avoir change, et doit dater de plus de SETTLE secondes).
Les cantons en impasse (une extremite sans liaison) ne peuvent pas etre traverses : ils se saisissent a la main.
"""
import time

SETTLE_S = 3.0          # vitesse de regime exigee avant l'entree dans le canton mesure
PAUSE_S = 2.5           # pause entre deux trajets
MAX_FAILS = 3           # echecs (chemin impossible, trajet interrompu) avant d'abandonner un canton
MAX_VALUES = 6          # nombre maximal de passages enregistres par canton (si les valeurs sont incoherentes)
SPREAD_OK = 8.0         # ecart (max-min)/mediane en % au-dela duquel on repasse une fois de plus


class AutoMesure:
    def __init__(self, env, traj, mes):
        self.env, self.traj, self.mes = env, traj, mes
        self.sens = "avant"             # sens de marche de la loco pendant les mesures : avant | arriere | any
        self.manual_ok = False          # accepter les chemins qui dependent d'aiguilles non pilotees (supposees bien placees)
        self.train = None
        self.kmh = 40.0
        self.passes = 2
        self.fails = {}                 # canton -> nombre d'echecs
        self.why = {}                   # canton -> raison de l'abandon
        self.leg = None                 # trajet de mesure en cours {"c", "d", "serial"}
        self.t_next = 0.0
        self.t_wait = 0.0
        self.state = "arrêtée"
        self.start_len = {}
        self.stuck = 0                  # deplacements successifs sans pouvoir atteindre un canton restant

    # ---- etat -----------------------------------------------------------
    @property
    def active(self): return self.train is not None

    def traversable(self, b):
        """Canton a deux extremites reliees (donc traversable) et qui n'est pas une zone d'aiguille."""
        lk = self.env.links.get(b) or {}
        return bool(lk.get("1")) and bool(lk.get("2")) and not self.env.is_zone(b)

    def impasses(self):
        out = []
        for b, lk in self.env.links.items():
            if self.env.is_zone(b) or b.startswith("H"): continue
            if not (lk.get("1") and lk.get("2")): out.append(b)
        return sorted(out, key=_key)

    def need(self, b, lengths):
        """Nombre de passages encore souhaites pour le canton b (0 = termine)."""
        d = lengths.get(b)
        if d and d["src"] == "manuel": return 0
        n = d["n"] if d else 0
        want = self.passes
        if d and n >= want and d["ecart"] > SPREAD_OK and n < MAX_VALUES: want = n + 1      # valeurs incoherentes : un passage de plus
        return max(0, min(want, MAX_VALUES) - n)

    def todo(self, lengths):
        return [b for b in self.env.links if self.traversable(b) and self.need(b, lengths) > 0 and self.fails.get(b, 0) < MAX_FAILS]

    # ---- commandes ------------------------------------------------------
    def start(self, train, kmh, passes, manual_ok=False, sens="avant"):
        e = self.env
        if self.active: return "Une mesure automatique est déjà en cours."
        if self.mes.active: return "Une mesure manuelle est en cours : arrêtez-la d’abord."
        if not e.can_drive(train): return "Cette loco n’a pas de courbe de vitesse (étalonnage nécessaire)."
        if train in self.traj.runs: return "Cette loco a un trajet en cours."
        blocks = e.train_blocks(train)
        if len(blocks) != 1: return "Placez la loco sur un seul canton (clic droit sur le TCO)."
        self.train, self.kmh, self.passes = train, max(5.0, float(kmh or 40)), max(1, min(3, int(passes or 2)))
        self.fails, self.why, self.leg = {}, {}, None
        self.manual_ok = bool(manual_ok); self.stuck = 0
        self.sens = sens if sens in ("avant", "arriere") else "any"
        self.t_next = time.time() + 1.0; self.t_wait = 0.0
        self.mes.start(train); self.mes.settle = SETTLE_S
        self.state = "en cours"
        n = len(self.todo(e.lengths()))
        e.addlog("Mesure automatique des cantons : %s à %s km/h, %d passage(s) par canton, %d canton(s) à mesurer" % (train, self.kmh, self.passes, n))
        return None

    def stop(self, why="arrêtée"):
        if not self.active: return
        tr = self.train
        if tr in self.traj.runs: self.traj.cancel(tr)
        self.mes.stop(); self.mes.settle = 0.0
        self.train, self.leg, self.state = None, None, why
        self.env.addlog("Mesure automatique des cantons %s" % why)

    # ---- boucle ---------------------------------------------------------
    def tick(self, now):
        if not self.active: return
        e, tr = self.env, self.train
        if self.mes.active != tr: self.train = None; self.state = "interrompue"; return      # arret manuel ailleurs
        if tr in self.traj.runs: return                                                         # trajet de mesure en cours
        if self.leg:                                                                            # un trajet vient de se terminer
            st = self.traj.res.get(tr, (None, 0))
            if st[1] > self.leg["serial"] and st[0] == "cancel":
                self.stop("interrompue : la loco a été reprise en main"); return
            if st[1] > self.leg["serial"] and st[0] != "ok":
                c = self.leg["c"]
                if not self.leg.get("move"):
                    self.fails[c] = self.fails.get(c, 0) + 1
                    self.why[c] = (self.traj.last.get(tr) or "trajet interrompu").replace("interrompu : ", "")
                e.addlog("Mesure automatique : trajet vers %s interrompu (échec %d/%d)" % (c, self.fails.get(c, 0), MAX_FAILS))
            self.leg = None; self.t_next = now + PAUSE_S
        if now < self.t_next: return
        if e.moving(tr): return
        blocks = e.train_blocks(tr)
        if len(blocks) != 1:
            if not self.t_wait: self.t_wait = now
            if now - self.t_wait > 60: self.stop("interrompue : la loco ne se trouve plus sur un seul canton")
            return
        self.t_wait = 0.0
        L = e.lengths(); todo = self.todo(L)
        if not todo:
            ok = [b for b in e.links if self.traversable(b) and self.need(b, L) == 0]
            ko = sorted((b for b in e.links if self.traversable(b) and self.fails.get(b, 0) >= MAX_FAILS), key=_key)
            self.stop("terminée : %d canton(s) mesuré(s)%s" % (len(ok), ", non mesurés : " + ", ".join(ko) if ko else ""))
            return
        start = blocks[0]
        plans = []
        for c in todo:
            if c == start: continue
            r = self._plan(start, c)
            if r: plans.append(r)
        if not plans:
            self._relocate(start, todo, now); return
        self.stuck = 0
        plans.sort(key=lambda p: p[0])
        self._go(plans[0])

    # ---- choix du trajet ------------------------------------------------
    def _free_path(self, r):
        """Le chemin r = (cantons, sorties, exigences) n'exige aucune aiguille non pilotee (sauf si manual_ok)."""
        if self.manual_ok: return True
        e = self.env; blocks, outs = r[0], r[1]
        for i, oe in enumerate(outs):
            for lk in e.links.get(blocks[i], {}).get(str(oe), []):
                if lk["to"] == blocks[i + 1] and any(t not in e.tbyid and not (hasattr(e, "passive") and e.passive(t)) for t, _ in lk["cond"]): return False
        return True

    def _nexts(self, c, start):
        """Cantons (hors zones d'aiguille) qui suivent c : voisins directs, ou voisins apres une ou plusieurs zones."""
        e = self.env; out = []; seen = {c}
        frontier = [c]
        for _ in range(3):
            nxt = []
            for b in frontier:
                for end in ("1", "2"):
                    for lk in e.links.get(b, {}).get(end, []):
                        d = lk["to"]
                        if d in seen: continue
                        seen.add(d)
                        if e.is_zone(d): nxt.append(d)
                        elif d != start and d not in out: out.append(d)
            frontier = nxt
            if not frontier: break
        return out

    def _only(self, start):
        """Extremite de sortie imposee au depart pour respecter le sens de marche voulu (None = indifferent)."""
        face = self.env.face(self.train, start)
        if self.sens == "any" or face not in (1, 2): return None
        return face if self.sens == "avant" else (2 if face == 1 else 1)

    def _plan(self, start, c):
        """(cout, canton, suivant) : trajet start -> ... -> c -> d, ou d est un canton qui suit c (apres d'eventuelles zones)."""
        from trajets import plan_route
        e = self.env; best = None
        cost = lambda b: 1.0 + (30.0 if (e.occupant(b) and e.occupant(b) != self.train) or e.sensor_occupied(b) else 0.0)
        for d in self._nexts(c, start):
            r = plan_route(e.links, start, [c, d], cost, e.turnout_state, self._only(start))
            if not r or r[0].index(c) + 1 >= len(r[0]) or not self._free_path(r): continue
            cst = sum(cost(b) for b in r[0][1:]) + 0.3 * len(r[2])
            if best is None or cst < best[0]: best = (cst, c, d)
        return best

    def _relocate(self, start, todo, now):
        """Aucun canton restant n'est atteignable depuis ici (sens oblige, aiguille...) : on deplace la loco ailleurs et on reessaie."""
        import random
        e = self.env
        if self.stuck >= 4:
            for c in todo: self.fails[c] = MAX_FAILS; self.why[c] = ("aucun chemin " + ("sans aiguille manuelle " if not self.manual_ok else "") + "dans le sens de marche choisi (sens obligé, impasse ou aiguille non pilotée)")
            e.addlog("Mesure automatique : %d canton(s) inaccessible(s) : %s" % (len(todo), ", ".join(sorted(todo, key=_key))))
            self.t_next = now + 1.0; return
        self.stuck += 1
        from trajets import plan_route
        cost = lambda b: 1.0 + (30.0 if (e.occupant(b) and e.occupant(b) != self.train) or e.sensor_occupied(b) else 0.0)
        cands = [b for b in e.links if not e.is_zone(b) and b != start and not b.startswith("H")]
        random.shuffle(cands)
        # on privilegie les cantons restants eux-memes comme point de depart d'une prochaine tentative
        cands.sort(key=lambda b: 0 if b in todo else 1)
        for b in cands[:25]:
            r = plan_route(e.links, start, [b], cost, e.turnout_state)
            if r and self._free_path(r):
                err = self.traj.start(self.train, b, (), self.kmh, mesure=True)
                if not err:
                    self.mes.last.pop(self.train, None); self.leg = {"c": b, "d": b, "serial": self.traj.serial, "move": True}
                    e.addlog("Mesure automatique : déplacement vers %s pour atteindre les cantons restants" % b); return
        self.t_next = now + 1.0

    def _go(self, plan):
        _, c, d = plan; tr = self.train; e = self.env
        before = self.traj.serial
        only = self._only(e.train_blocks(tr)[0])
        err = self.traj.start(tr, d, [c], self.kmh, sens={1: "A", 2: "B"}.get(only), mesure=True)
        if err:
            self.fails[c] = self.fails.get(c, 0) + 1
            e.addlog("Mesure automatique : %s impossible (%s) — échec %d/%d" % (c, err, self.fails[c], MAX_FAILS))
            self.t_next = time.time() + 1.0; return
        self.mes.last.pop(tr, None)
        self.leg = {"c": c, "d": d, "serial": before}
        e.addlog("Mesure automatique : traversée de %s (puis %s)" % (c, d))

    # ---- affichage ------------------------------------------------------
    def snapshot(self):
        e = self.env; L = e.lengths()
        todo = self.todo(L) if self.active else []
        trav = [b for b in e.links if self.traversable(b)]
        return {"active": self.active, "train": self.train, "etat": self.state, "kmh": self.kmh, "passes": self.passes, "sens": self.sens,
                "cible": self.leg["c"] if self.leg else None, "reste": len(todo), "total": len(trav),
                "faits": sum(1 for b in trav if self.need(b, L) == 0), "echecs": {b: self.why.get(b, "échec") for b, n in self.fails.items() if n >= MAX_FAILS},
                "impasses": self.impasses(),
                "cantons": sorted((b for b, lk in e.links.items() if not e.is_zone(b) and not b.startswith("H")), key=_key)}


def _key(n):
    import re
    m = re.match(r"^(\D*)(\d+)(.*)$", n)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (n, 0, "")
