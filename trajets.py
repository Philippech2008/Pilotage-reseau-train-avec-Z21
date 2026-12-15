"""Trajets automatiques : recherche de chemin sur le graphe des cantons, aiguilles, reservation, vitesse, arret.

links[canton][extremite] = [{"to": canton voisin, "end": extremite du voisin par laquelle on y entre, "cond": [[aiguille, pos], ...]}]
Une etape du chemin est (canton, extremite de sortie). On sort par l'extremite e, on entre dans le voisin par lk["end"]
et on en ressort par l'autre extremite.
"""
import heapq, itertools, time

OTHER = {1: 2, 2: 1}
STALL_S = 240.0          # aucun changement de canton pendant ce temps alors que la loco roule : on arrete
TURN_GRACE = 3.0         # delai laisse a une aiguille pour prendre position apres l'entree dans le canton (sans arreter la loco)
VUE_KMH = 20.0          # marche a vue : vitesse maximale (km/h)
VUE_PAUSE_S = 2.0       # marche a vue : arret complet avant de repartir (s) ; reglable par canton (champ 'vue_pause' de marqueurs.json / boite de dialogue du canton)
VUE_GAP = 20.0          # marche a vue : distance laissee devant la queue du train arrete (cm)
PREP_S = 20.0            # delai pour que les aiguilles prennent leur position


# aiguille talonnable -> position de repos ("*" = inconnue) ; None = aiguille pilotee. Remplace par l'application.
PASSIVE = lambda tid: "*" if tid.startswith("H") else None


def find_path(links, start, out_end, targets, cost_block=lambda b: 1.0, turnout_pos=lambda t: None, max_expand=200000, arr=None):
    """Chemin de (start, out_end) jusqu'a la suite de cantons 'targets' (le dernier = arrivee, les autres = passages obliges).
    Retourne (cantons, sorties, exigences_aiguilles) ou None."""
    blocks, outs, req, cur_b, cur_o = [start], [], {}, start, out_end
    for i, tgt in enumerate(targets):
        r = _segment(links, cur_b, cur_o, tgt, req, set(blocks), cost_block, turnout_pos, max_expand, arr if i == len(targets) - 1 else None)
        if not r: return None
        sb, so, req, cur_o = r
        outs += so; blocks += sb[1:]; cur_b = tgt
    return blocks, outs, req


def _segment(links, start, out_end, target, req0, used, cost_block, turnout_pos, max_expand, arr=None):
    cnt = itertools.count()
    pq = [(0.0, next(cnt), start, out_end, (start,), (), tuple(sorted(req0.items())))]
    seen = set(); n = 0
    while pq:
        c, _, b, oe, path, outs, req = heapq.heappop(pq)
        if b == target and len(path) > 1 and (arr is None or oe == arr):
            return list(path), list(outs), dict(req), oe
        key = (b, oe, req)
        if key in seen: continue
        seen.add(key); n += 1
        if n > max_expand: return None
        for lk in links.get(b, {}).get(str(oe), []):
            nb = lk["to"]
            if nb in path or nb in used: continue
            rq = dict(req); bad = False; extra = 0.0
            for tid, pos in lk["cond"]:
                rep = PASSIVE(tid)
                if rep:                                   # talonnable : en talon, toujours franchissable ; en pointe, seulement vers sa position de repos
                    if tid in lk.get("pointe", ()) and rep != "*" and pos != rep: bad = True; break
                    continue
                if rq.get(tid, pos) != pos: bad = True; break
                if tid not in rq and turnout_pos(tid) not in (None, pos): extra += 0.3
                rq[tid] = pos
            if bad: continue
            heapq.heappush(pq, (c + cost_block(nb) + extra, next(cnt), nb, OTHER[lk["end"]],
                                path + (nb,), outs + (oe,), tuple(sorted(rq.items()))))
    return None


def sens_at(links, path, outs, j):
    """Sens de marche ('A' = vers l'extremite 1, 'B' = vers l'extremite 2) dans le canton path[j] ; outs[j] = extremite de sortie (None pour le dernier)."""
    o = outs[j] if j < len(outs) else None
    if o is None and j > 0:
        for lk in links.get(path[j - 1], {}).get(str(outs[j - 1]), []):
            if lk["to"] == path[j]: o = OTHER[lk["end"]]
    return {1: "A", 2: "B"}.get(o)


def plan_route(links, start, targets, cost_block=lambda b: 1.0, turnout_pos=lambda t: None, only_out=None, arr=None):
    """Essaie les deux sens de sortie du canton de depart. Retourne le meilleur (cantons, sorties, aiguilles) ou None."""
    best = None
    for oe in ((only_out,) if only_out else (1, 2)):
        r = find_path(links, start, oe, targets, cost_block, turnout_pos, arr=arr)
        if r:
            cst = sum(cost_block(b) for b in r[0][1:]) + 0.3 * len(r[2])
            if best is None or cst < best[0]: best = (cst, r)
    return best[1] if best else None


class Trajets:
    def __init__(self, env, appr):
        self.env, self.appr = env, appr
        self.runs = {}                # train -> run
        self.post = []                # actions a l'arrivee programmees : [(heure, train, action, mode, duree)]
        self.aig = {}                 # enclenchement : aiguille -> train dont le trajet l'a positionnee (jusqu'a ce qu'il l'ait franchie)
        self.reserved = {}            # canton -> train
        self.res = {}                 # train -> (statut, numero) du dernier trajet termine (ok / fail / cancel)
        self.serial = 0
        self.dead_seen = set()
        self.last = {}                # train -> derniere execution terminee (pour l'affichage)

    # ---- demarrage ---------------------------------------------------------
    def start(self, train, dest, via=(), vmax=None, now=None, sens=None, mesure=False, sens_arr=None, pre=None):
        e = self.env; now = now or time.time()
        if train in self.runs: return "Cette loco a déjà un trajet en cours."
        if not e.can_drive(train): return "Cette loco n’a pas de courbe de vitesse (nécessaire pour rouler en km/h)."
        blocks = e.train_blocks(train)
        if not blocks: return "Placez d’abord la loco sur un canton (clic droit sur le TCO)."
        if len(blocks) > 1: return "La loco chevauche plusieurs cantons (%s) : attendez qu’elle soit sur un seul." % ", ".join(blocks)
        start = blocks[0]
        cands = e.gare_cantons(dest)                 # arrivee = gare : le logiciel choisit parmi ses cantons
        gare = dest if cands else None
        if not gare and start == dest and not via: return "La loco est déjà dans ce canton."

        def cost(b):
            o = e.occupant(b)
            return 1.0 + (30.0 if (o and o != train) or e.sensor_occupied(b) and not o or self.reserved.get(b, train) != train else 0.0)
        only = {"A": 1, "B": 2}.get(sens); arr = {"A": 1, "B": 2}.get(sens_arr)
        best, errs = None, []
        for c in (cands or [dest]):
            if gare and c == start: continue
            r = plan_route(e.links, start, list(via) + [c], cost, e.turnout_state, only, arr)
            if not r:
                errs.append("Aucun chemin entre %s et %s%s (aiguilles non pilotées, ou chemin impossible)." % (start, c, (" en partant vers le sens %s" % sens if only else "") + (" et en arrivant vers le sens %s" % sens_arr if arr else ""))); continue
            p_, o_, rq_ = r; o_ = o_ + [None]
            entry = None
            for lk in e.links.get(p_[-2], {}).get(str(o_[-2]), []):
                if lk["to"] == c: entry = lk["end"]
            me_arr = OTHER[entry] if entry else None
            mk = e.marker(c, me_arr)
            if not mesure and (not mk or e.stop_for(train, mk) is None):
                errs.append("Pas de marqueur d’arrêt dans %s dans le sens d’arrivée (%s) : renseignez-le dans l’onglet Marqueurs." % (c, "A" if me_arr == 1 else "B")); continue
            cst = sum(cost(x) for x in p_[1:])
            if best is None or cst < best[0]: best = (cst, c, p_, o_, rq_)
        if not best:
            if not errs: return "Aucun canton disponible dans la gare %s." % gare
            return errs[0] if len(errs) == 1 else "Aucun canton de la gare %s n’est utilisable : %s" % (gare, " ".join(errs[:3]))
        _, dest, path, outs, req = best
        if mesure:           # mesure des longueurs : allure constante sur tout le trajet (la plus basse des limites des cantons traverses)
            lims = [v for v in [vmax, e.vmax_loco(train)] + [e.vmax_block(b, sens_at(e.links, path, outs, k)) for k, b in enumerate(path)] if v]
            vmax = min(lims) if lims else vmax
        face = e.face(train, start)
        me_out = outs[0]
        avant = (me_out == face)
        run = dict(train=train, path=path, outs=outs, idx=0, state="PREP", req=req, dest=dest, vmax=vmax, avant=avant,
                   t_start=now, t_move=now, msg="", name=None, mesure=mesure, hold=False, via=list(via), why="", kind="", t_try=0.0, gare=gare,
                   pre=(pre if pre and not mesure else None), pre_done=0)
        self.runs[train] = run
        self.reserved[start] = train
        self._reserve(run)
        self._prepare(run)
        e.addlog("%s : trajet %s → %s%s par %s (%d aiguille(s)), départ vers le sens %s, loco en marche %s" % (
            train, start, dest, " (gare %s)" % gare if gare else "", " > ".join(path[1:-1]) or "—", len(req), "A" if me_out == 1 else "B", "avant" if avant else "arrière"))
        pr = run["pre"]
        if pr and (pr["delai"] or pr["actions"]):
            e.addlog("%s : départ dans %g s%s" % (train, pr["delai"], (" ; avant le départ : " + ", ".join("%s à %g s" % (a["action"], a["t"]) for a in pr["actions"])) if pr["actions"] else ""))
        if pr and (pr.get("fin") or pr.get("eteindre")):
            e.addlog("%s : à l’arrivée : %s" % (train, ", ".join(["%s %s à %g s" % (a["action"], {"on": "marche", "off": "arrêt"}.get(a["mode"], "impulsion"), a["t"]) for a in pr.get("fin") or []]
                                                          + (["arrêt des fonctions mises en marche au départ"] if pr.get("eteindre") else []))))
        return None

    def _pre_tick(self, run, now):
        """Avant le depart : declenche les actions programmees (fonctions sonores de la loco) ; True tant que le delai n'est pas ecoule."""
        pre = run.get("pre")
        if not pre: return False
        el = now - run["t_start"]; acts = pre["actions"]
        while run["pre_done"] < len(acts) and el >= acts[run["pre_done"]]["t"]:
            a = acts[run["pre_done"]]; run["pre_done"] += 1
            act = getattr(self.env, "act", None)
            if act: act.fire(run["train"], a["action"], a["mode"], a["duree"], why="(avant le départ)")
        return el < pre["delai"]

    # ---- evenements ---------------------------------------------------------
    def on_move(self, train, frm, to):
        run = self.runs.get(train)
        if not run or run["state"] in ("PREP",): return
        path = run["path"]; i = run["idx"]
        if i + 1 < len(path) and to == path[i + 1]: run["idx"] = i + 1
        elif to in path[i + 1:]: run["idx"] = path.index(to, i + 1)
        else:
            self._fail(train, "est entrée dans %s, hors du trajet prévu : arrêt" % to); return
        run["t_move"] = time.time(); i = run["idx"]
        run["x"] = 0.0; run["antic"] = None; run["t_x"] = time.time()
        self._free_behind(run)
        if run.get("vue") and run["idx"] > run["vue"]["idx"]: run.pop("vue")
        self._speed(run)
        self._prepare(run)
        if i == len(path) - 1:
            run["state"] = "ARRIVEE"; run["hold"] = False
            if run.get("mesure"): self.env.set_kmh(train, 0.0)        # mesure : pas de marqueur, on s'arrete simplement (avec l'inertie logicielle)
            else: self.appr.arm(train, run["dest"])
        elif not self._next_ok(run):
            if not (run["kind"] == "occ" and self._reroute(run)): self._hold(run)

    def after_move(self, train, started):
        """Appele apres _appr_move : si l'arret demande n'a pas pu demarrer (pas de marqueur), on arrete tout de suite."""
        run = self.runs.get(train)
        if not run: return
        if (run["state"] == "ARRIVEE" or run["hold"]) and not started and train in self.appr.armed:
            self.appr.cancel(train); self.env.stop(train)
            self.env.addlog("%s : pas de marqueur dans %s, arrêt immédiat" % (train, run["path"][run["idx"]]))

    # ---- boucle -------------------------------------------------------------
    def tick(self, now):
        e = self.env
        if self.post:
            act = getattr(e, "act", None)
            for p in sorted([x for x in self.post if x[0] <= now], key=lambda x: x[0]):
                self.post.remove(p)
                if act: act.fire(p[1], p[2], p[3], p[4], why="(à l’arrivée)")
        self._aig_release()
        for train in list(self.runs):
            run = self.runs.get(train)
            if not run: continue
            st = run["state"]
            if st != "PREP": self._track_x(run, now)
            if st == "PREP":
                conflit = self._prepare(run)                # voie prise par un autre trajet : pas d'ordre d'aiguille, le depart se fera en attente (HOLD)
                waiting = self._pre_tick(run, now)          # delai avant depart (annonce, sifflet, corne...)
                if conflit or all(e.turnout_state(t) == p for t, p, _ in self._needed(run)):
                    if waiting: run["why"] = "départ dans %d s" % max(1, round(run["pre"]["delai"] - (now - run["t_start"]))); continue
                    run["t_move"] = now; self._begin(run)
                elif now - run["t_start"] > PREP_S:
                    self._fail(train, "aiguilles non en position après %d s : trajet annulé (%s)" % (PREP_S, run["why"] or getattr(e, "lockwhy", "")))
            elif st == "RUN":
                self._anticipate(run, now)
                if run.get("gare") and now - run["t_try"] > 1.0: run["t_try"] = now; self._retarget(run)
                self._reserve(run)
                if run["hold"] is False and now - run["t_move"] > (60.0 if run.get("mesure") else STALL_S):
                    self._fail(train, "aucun changement de canton depuis %d s : arrêt" % STALL_S)
                elif not self._next_ok(run):
                    if not (run["kind"] == "occ" and self._reroute(run)): self._hold(run)
            elif st == "HOLD":
                self._reserve(run)
                if run.get("gare") and now - run["t_try"] > 2.0: self._retarget(run)
                if self._next_ok(run, strict=True):
                    self.appr.cancel(train); run["hold"] = False; run["state"] = "RUN"; run["t_move"] = now
                    e.addlog("%s : voie libre, reprise" % train); self._speed(run, force=True)
                elif run["kind"] == "occ" and now - run["t_try"] > 2.0:
                    run["t_try"] = now
                    if self._reroute(run):
                        self.appr.cancel(train); run["hold"] = False; run["state"] = "RUN"; run["t_move"] = now
                        self._speed(run, force=True)
                if st == "HOLD" and run["state"] == "HOLD" and run["kind"] == "occ" and not run.get("vue"): self._vue_start(run, now)
            elif st == "ARRIVEE":
                if train not in self.appr.armed and train not in self.appr.act:
                    self._finish(train, "arrivé en %s" % run["dest"])
            self._free_behind(run)
        cyc = {frozenset(c) for c in self.deadlocks()}
        for c in cyc - self.dead_seen:
            self.env.addlog("BLOCAGE MUTUEL : %s s’attendent les uns les autres" % ", ".join(sorted(c)))
        self.dead_seen = cyc

    def deadlocks(self):
        """Cycles d'attente : A attend B qui attend A (circulation en sens inverse sur une voie unique...)."""
        wait = {t: r.get("blocker") for t, r in self.runs.items() if r["state"] == "HOLD" and r["kind"] == "occ" and r.get("blocker") in self.runs}
        cycles = []; seen = set()
        for t in wait:
            path = [t]; x = wait.get(t)
            while x in wait and x not in path: path.append(x); x = wait[x]
            if x in path and frozenset(path[path.index(x):]) not in seen:
                seen.add(frozenset(path[path.index(x):])); cycles.append(path[path.index(x):])
        return cycles

    # ---- internes -------------------------------------------------------------
    def _begin(self, run):
        train = run["train"]; self.env.set_dir(train, run["avant"])
        if self._next_ok(run, strict=True):
            run["state"] = "RUN"; self._speed(run, force=True)
        elif run["kind"] == "occ" and self._reroute(run):
            run["state"] = "RUN"; self._speed(run, force=True)
        else:
            run["state"] = "HOLD"; run["hold"] = True
            self.env.addlog("%s : départ retardé : %s" % (train, run["why"]))

    def _target(self, run, b, j=None):
        e = self.env; j = run["idx"] if j is None else j
        vue = run.get("vue"); lim = VUE_KMH if (vue and j in (vue["idx"] - 1, vue["idx"])) or run.get("vue_cap") == j else 999.0
        return min(x for x in (run["vmax"], e.vmax_loco(run["train"]), e.vmax_block(b, sens_at(e.links, run["path"], run["outs"], j)), lim, 999.0) if x)

    def _track_x(self, run, now):
        """Distance parcourue dans le canton actuel (estimee avec la vitesse commandee), depuis l'entree de la tete du train."""
        dt = min(max(now - run.get("t_x", now), 0.0), 1.0); run["t_x"] = now
        run["x"] = run.get("x", 0.0) + (self.env.cm_s_now(run["train"]) or 0.0) * dt

    def _anticipate(self, run, now):
        """Avant un canton plus lent : on commence a ralentir dans le canton actuel pour entrer a la bonne allure."""
        e = self.env
        if not e.anticipation_on() or run.get("mesure"): return
        i = run["idx"]; path = run["path"]; v_cm = e.cm_s_now(run["train"])
        if run.get("antic") or i + 1 >= len(path) or run["hold"]: return
        j = i + 1
        while j < len(path) - 1 and e.is_zone(path[j]): j += 1        # les zones gardent l'allure : on vise le prochain vrai canton
        if e.is_zone(path[j]): return
        vn = self._target(run, path[j], j); vc = e.kmh_now(run["train"]); rate = e.dec_rate()
        L = e.block_len(path[i])
        if not L or rate <= 0 or vn >= vc - 1.0 or e.is_zone(path[i]): return
        t_need = (vc - vn) / rate
        dist = (vc + vn) / 2.0 / 3.6 * 100.0 / 87.1 * t_need
        margin = 0.3 * (vc / 3.6 * 100.0 / 87.1) + 5.0
        w = e.wagons_ahead(run["train"])       # refoulement : les wagons de tete franchissent la limite avant que la loco soit detectee
        if L - run["x"] - w <= dist + margin:
            run["antic"] = j; run["v"] = vn
            e.set_kmh(run["train"], vn)
            e.addlog("%s : ralentissement anticipé avant %s (%.0f → %.0f km/h)" % (run["train"], path[j], vc, vn))

    def _speed(self, run, force=False):
        e = self.env; b = run["path"][run["idx"]]
        if e.is_zone(b) and run.get("v") and not force:      # zone d'aiguille : pas de vitesse propre, on garde l'allure
            return
        v = run.get("v") if e.is_zone(b) and run.get("v") else self._target(run, b)
        run["v"] = v
        e.set_kmh(run["train"], v)

    def _hold(self, run):
        """Le canton suivant n'est pas disponible : on s'arrete au marqueur du canton actuel."""
        if run["state"] == "HOLD": return
        run["state"] = "HOLD"; run["hold"] = True
        train = run["train"]
        self.env.addlog("%s : arrêt dans %s, en attente : %s" % (train, run["path"][run["idx"]], run["why"]))
        self.appr.arm(train, run["path"][run["idx"]])
        started = self.env.try_approach(train, run["path"][run["idx"]])
        if not started: self.appr.cancel(train); self.env.stop(train)

    def _blocked(self, run, b):
        """Raison pour laquelle le canton b n'est pas utilisable par ce train, ou None."""
        e = self.env; train = run["train"]; o = e.occupant(b)
        run["_bl"] = None
        if o and o != train: run["_bl"] = o; return "occupé par %s" % o
        if not o and e.sensor_occupied(b): return "occupé (détecteur, train non identifié)"
        rv = self.reserved.get(b)
        if rv and rv != train: run["_bl"] = rv; return "réservé pour le trajet de %s" % rv
        return None

    def _vue_info(self, run):
        """Marche a vue : le canton suivant W est occupe par la queue d'un train ARRETE dont la tete est dans un canton derriere W
        (celui du trajet, ou une voie voisine partant de la meme aiguille). Retourne (train_precedent, distance d'arret depuis l'entree de W, canton de sa tete)
        ou (None, raison, None)."""
        e = self.env; path = run["path"]; i = run["idx"]; train = run["train"]
        if i + 1 >= len(path): return None, "pas de canton suivant", None
        W = path[i + 1]
        if not e.vue_ok(W): return None, "marche à vue non autorisée dans %s" % W, None
        ex = {"A": 1, "B": 2}.get(sens_at(e.links, path, run["outs"] + ([None] if len(run["outs"]) < len(path) else []), i + 1))
        cands = []
        for lk in e.links.get(W, {}).get(str(ex), []):
            c = lk["to"]; hops = 0
            while e.is_zone(c) and hops < 3:
                nx = [x for x in e.links.get(c, {}).get(str(OTHER[lk["end"]]), [])]
                if not nx: break
                lk = nx[0]; c = lk["to"]; hops += 1
            if c not in cands: cands.append(c)
        T = c = None; moving = None
        for b in cands:
            o = e.occupant(b)
            if not o or o == train: continue
            if e.moving(o): moving = o; continue
            h = e.hx.get(o)
            if h and h[0] == b: T, c = o, b; break
        if T is None:
            return None, ("%s n'est pas arrêté" % moving if moving else "pas de train arrêté derrière %s (%s)" % (W, ", ".join(cands) or "?")), None
        o = e.occupant(W)
        if o and o not in (T, train): return None, "%s occupé par %s" % (W, o), None
        ov = e.trail_len(T) - e.hx[T][1]                                  # queue de T qui deborde sur W
        L = e.canton_len(W)
        if L is None: return None, "longueur de %s inconnue (ni marqueur d'arrêt, ni longueur mesurée)" % W, None
        if ov <= 1.0:                          # W est occupe alors que la queue calculee n'y deborde pas : on ne sait pas ou elle est -> prudence
            ov = L - 30.0 - VUE_GAP
            if not run.get("_vue_lost"): run["_vue_lost"] = True; e.addlog("%s : queue de %s non localisée dans %s (longueur du convoi à renseigner ?) : marche à vue prudente, 30 cm seulement" % (train, T, W))
        d = L - max(ov, 0.0) - VUE_GAP
        if d < 5.0: return None, "pas assez de place dans %s" % W, None
        return T, d, c

    def _vue_leader_ok(self, run):
        """Le train precedent est-il toujours arrete derriere W ? Sinon la marche a vue prend fin (la vitesse reste limitee jusqu'a la sortie de W)."""
        v = run.get("vue")
        if not v: return False
        e = self.env; T = e.occupant(v["cand"])
        if T != v["leader"] or e.moving(T):
            e.addlog("%s : marche à vue terminée (%s)" % (run["train"], "le train précédent repart" if T == v["leader"] else "%s a quitté %s" % (v["leader"], v["cand"])))
            run["vue_cap"] = v["idx"]; run.pop("vue", None); return False
        return True

    def _vue_valid(self, run, m):
        v = run.get("vue")
        return bool(v and v["idx"] == m and self._vue_leader_ok(run))

    def _vue_start(self, run, now):
        e = self.env; train = run["train"]
        if run.get("vue") or e.moving(train): run.pop("_vue_t0", None); return False
        T, d, cand = self._vue_info(run)
        if T is None:
            if d != run.get("_vue_why") and e.vue_ok(run["path"][run["idx"] + 1]):
                e.addlog("%s : marche à vue impossible pour l'instant : %s" % (train, d))          # diagnostic (une fois par raison)
            run["_vue_why"] = d; run.pop("_vue_t0", None)
            return False
        run["_vue_why"] = None
        pause = (e.marq.get(run["path"][run["idx"] + 1]) or {}).get("vue_pause")
        pause = VUE_PAUSE_S if pause is None else float(pause)
        t0 = run.setdefault("_vue_t0", now)
        if now - t0 < pause:                                     # arret complet avant de repartir
            if not run.get("_vue_wait"): run["_vue_wait"] = True; e.addlog("%s : arrêt complet %.1f s avant la marche à vue dans %s" % (train, pause, run["path"][run["idx"] + 1]))
            return False
        run.pop("_vue_wait", None)
        run.pop("_vue_t0", None)
        W = run["path"][run["idx"] + 1]
        run["vue"] = {"block": W, "idx": run["idx"] + 1, "dstop": d, "leader": T, "cand": cand}
        self.reserved[W] = train
        self.appr.cancel(train); run["hold"] = False; run["state"] = "RUN"; run["t_move"] = now
        e.addlog("%s : marche à vue dans %s derrière %s (arrêté) : %d km/h, arrêt à %.0f cm de l’entrée (queue de %s à ~%.0f cm)" % (train, W, T, VUE_KMH, d, T, d + VUE_GAP))
        self._speed(run, force=True)
        return True

    def _reach(self, run):
        """Indice du premier canton apres l'actuel ou le train peut s'arreter : les cantons sans marqueur d'arret (zones, cantons tres courts)
        sont traverses sans s'y arreter, donc doivent etre libres en meme temps que le suivant. Le dernier canton du trajet compte toujours."""
        e = self.env; path = run["path"]; k = run["idx"] + 1
        while k < len(path) - 1 and e.no_stop(path[k]): k += 1
        return k

    def _reserve(self, run):
        """Reservation glissante : canton actuel et deux suivants, tant qu'ils sont libres."""
        train = run["train"]; path = run["path"]; i = run["idx"]
        far = max([path.index(af, i) for _, _, af in self._needed(run) if af in path[i:]] or [i])   # refoulement : aiguilles commandees plus loin
        for j in range(i, min(max(i + 3, self._reach(run) + 1, far + 1), len(path))):
            b = path[j]
            if self.reserved.get(b) == train: continue
            if j > i and self._blocked(run, b): break
            self.reserved[b] = train

    def _needed(self, run):
        """Aiguilles a positionner pour sortir du canton actuel (et des zones sans detection qui suivent).
        En refoulement (marche arriere) les wagons de tete sont deja engages devant la loco : quand ils atteignent (ou depassent) la fin du canton,
        on positionne aussi les aiguilles de sortie du canton suivant, etc."""
        e = self.env; path, outs = run["path"], run["outs"]; need = []; j = run["idx"]
        w = e.wagons_ahead(run["train"]); pos = run.get("x", 0.0) + w; ext = 0
        while j + 1 < len(path):
            for lk in e.links.get(path[j], {}).get(str(outs[j]), []):
                if lk["to"] == path[j + 1]:
                    need += [(tid, pos_, path[j + 1]) for tid, pos_ in lk["cond"] if e.controllable(tid)]
            if e.is_zone(path[j + 1]): j += 1; continue
            if w <= 0 or ext >= 2: break
            L = e.block_len(path[j])
            if L is not None and pos < L - 15.0: break          # la tete des wagons est encore dans ce canton
            if L is not None: pos -= L
            j += 1; ext += 1
        return need

    def owner(self, tid):
        """Train dont le trajet a reserve l'aiguille (enclenchement), ou None."""
        o = self.aig.get(tid)
        return o if o in self.runs else None

    def _command(self, run, tid, pos, after):
        """Commande une aiguille pour ce trajet, avec enclenchement. None si l'ordre est parti (ou deja en position),
        sinon (genre, raison, train genant) : genre "occ" = la voie n'est pas (encore) a nous, "turn" = aiguille verrouillee."""
        e = self.env; train = run["train"]
        if self.reserved.get(after) != train:                      # jamais d'ordre tant que la voie au-dela n'est pas reservee pour ce train
            rv = self.reserved.get(after)
            return ("occ", "aiguille %s : %s réservé pour le trajet de %s" % (tid, after, rv) if rv else "aiguille %s : %s non réservé" % (tid, after), rv)
        o = self.owner(tid)
        if o and o != train: return ("occ", "aiguille %s réservée par le trajet de %s (%s)" % (tid, o, self._aig_why(tid, o)), o)
        if e.turnout_state(tid) != pos and not e.set_turnout(tid, pos, train):
            return ("turn", getattr(e, "lockwhy", "aiguille %s verrouillée" % tid), None)
        self.aig[tid] = train
        return None

    def _aig_why(self, tid, t):
        """Pourquoi l'aiguille reste reservee pour le train t (diagnostic du journal)."""
        e = self.env; r = self.runs.get(t)
        if r and tid in {x for x, _, _ in self._needed(r)}: return "itinéraire établi pour lui, il ne l’a pas encore franchie"
        for b in sorted(getattr(e, "touch", {}).get(tid, ())):
            if self.reserved.get(b) == t and e.occupant(b) != t: return "itinéraire établi vers %s" % b
        return "en cours de libération"

    def _aig_release(self):
        """Libere l'enclenchement d'une aiguille des que son train n'en a plus besoin : elle n'est plus sur son itineraire a parcourir
        (ni sortie du canton actuel, ni vers un canton reserve devant lui ou il n'est pas encore entre). Une fois la tete passee,
        c'est le verrouillage physique (train sur l'aiguille : queue estimee d'apres la longueur du train) qui la protege."""
        e = self.env; touch = getattr(e, "touch", {})
        need = {}
        for t, r in self.runs.items():
            for tid, _, _ in self._needed(r): need.setdefault(t, set()).add(tid)
        for tid, t in list(self.aig.items()):
            if t not in self.runs: del self.aig[tid]; continue
            if tid in need.get(t, ()): continue
            if any(self.reserved.get(b) == t and e.occupant(b) != t for b in touch.get(tid, ())): continue
            del self.aig[tid]

    def _prepare(self, run):
        """Positionne les aiguilles au fur et a mesure : a l'entree dans un canton, celles de sa sortie.
        True si une aiguille ne peut pas etre commandee parce que la voie est a un autre trajet (le train devra attendre)."""
        conflit = False
        for tid, pos, after in self._needed(run):
            r = self._command(run, tid, pos, after)
            if r:
                run["kind"], run["why"] = r[0], r[1]
                if r[0] == "occ": run["blocker"] = r[2]; conflit = True
        return conflit

    def _next_ok(self, run, strict=False):
        e = self.env; train = run["train"]; i = run["idx"]; path = run["path"]
        run["kind"] = ""; run["why"] = ""
        v = run.get("vue")
        if v and i == v["idx"] and self._vue_leader_ok(run):         # arrete derriere la queue du train precedent : on attend qu'il parte
            run["why"] = "marche à vue : attend le départ de %s" % v["leader"]; run["kind"] = "vue"; return False
        if i + 1 >= len(path): return True
        self._reserve(run)
        for m in range(i + 1, self._reach(run) + 1):               # canton suivant + cantons de passage jusqu'au premier canton ou l'on peut s'arreter
            nb = path[m]
            if self._vue_valid(run, m): continue                     # marche a vue autorisee dans ce canton
            r = self._blocked(run, nb)
            if r: run["why"] = "%s %s" % (nb, r); run["kind"] = "occ"; run["blocker"] = run.get("_bl"); return False
            if self.reserved.get(nb) != train: run["why"] = "%s non réservé" % nb; run["kind"] = "occ"; return False
        late = strict or time.time() - run["t_move"] > TURN_GRACE
        for tid, pos, after in self._needed(run):
            r = self._command(run, tid, pos, after)
            if r:                                             # voie d'un autre trajet (attente) ou aiguille verrouillee (train a cheval...) : on s'arrete au marqueur
                run["kind"], run["why"] = r[0], r[1]
                if r[0] == "occ": run["blocker"] = r[2]
                return False
            if e.turnout_state(tid) != pos and late:
                run["why"] = "aiguille %s pas encore en position" % tid; run["kind"] = "turn"; return False
        return True

    def _reroute(self, run):
        """Le canton suivant est bloque : cherche un autre chemin vers l'arrivee a partir d'ici (sans faire demi-tour)."""
        e = self.env; train = run["train"]; i = run["idx"]; path = run["path"]
        BIG = 1e6; recent = set(path[max(0, i - 3):i])
        def cost(b): return BIG if (b in recent or self._blocked(run, b)) else 1.0
        targets = [v for v in run["via"] if v not in path[:i + 1]] + [run["dest"]]
        r = find_path(e.links, path[i], run["outs"][i], targets, cost, e.turnout_state)
        if not r: return False
        newp, newo, req = r
        if any(cost(b) >= BIG for b in newp[1:]) : return False
        if newp == path[i:]: return False                    # meme itineraire : ce n'est pas un deroutage, le train doit attendre
        essai = dict(run, path=path[:i] + newp, outs=run["outs"][:i] + newo + [None])
        for tid, pos, after in self._needed(essai):            # les aiguilles du nouvel itineraire doivent etre disponibles
            o = self.owner(tid)
            if (o and o != train) or e.turnout_lock(tid, train): return False
        old = " > ".join(path[i + 1:-1]) or "—"
        run["path"] = path[:i] + newp; run["outs"] = run["outs"][:i] + newo + [None]
        e.addlog("%s : %s, déroutage : %s au lieu de %s" % (train, run["why"], " > ".join(newp[1:-1]) or "—", old))
        run["why"] = ""; run["kind"] = ""
        self._free_behind(run); self._reserve(run); self._prepare(run)
        return True

    def _retarget(self, run):
        """Arrivee = gare : si le canton choisi vient d'etre pris, on en choisit un autre parmi les cantons libres de la gare."""
        e = self.env; i = run["idx"]; path = run["path"]
        if i >= len(path) - 1 or not self._blocked(run, run["dest"]) or run["state"] == "ARRIVEE": return False
        BIG = 1e6; recent = set(path[max(0, i - 3):i])
        def cost(b): return BIG if (b in recent or self._blocked(run, b)) else 1.0
        vias = [v for v in run["via"] if v not in path[:i + 1]]
        best = None
        for c in e.gare_cantons(run["gare"]) or []:
            if c == run["dest"] or c == path[i] or self._blocked(run, c): continue
            r = find_path(e.links, path[i], run["outs"][i], vias + [c], cost, e.turnout_state)
            if not r: continue
            p_, o_, rq_ = r
            if any(cost(b) >= BIG for b in p_[1:]): continue
            mk_ok = False
            for lk in e.links.get(p_[-2], {}).get(str(o_[-1]), []):
                if lk["to"] == c:
                    mk = e.marker(c, OTHER[lk["end"]]); mk_ok = bool(mk and e.stop_for(run["train"], mk) is not None)
            if not mk_ok: continue
            if best is None or len(p_) < len(best[0]): best = (p_, o_, c)
        if not best: return False
        p_, o_, c = best
        e.addlog("%s : %s pris, nouvelle arrivée dans la gare %s : %s" % (run["train"], run["dest"], run["gare"], c))
        run["path"] = path[:i] + p_; run["outs"] = run["outs"][:i] + o_ + [None]; run["dest"] = c
        self._free_behind(run); self._reserve(run); self._prepare(run)
        return True

    def _free_behind(self, run):
        e = self.env; train = run["train"]; i = run["idx"]; keep = set(run["path"][i:i + 3])
        for b, t in list(self.reserved.items()):
            if t == train and b not in keep and e.occupant(b) != train: del self.reserved[b]

    def _release(self, train):
        for b in [b for b, t in self.reserved.items() if t == train]: del self.reserved[b]
        for tid in [k for k, t in self.aig.items() if t == train]: del self.aig[tid]

    def _finish(self, train, msg):
        run = self.runs.pop(train, None); self._release(train)
        if run: self.last[train] = "terminé : " + msg; self.env.addlog("%s : trajet %s" % (train, msg)); self._res(train, "ok"); self._post_arrivee(run)

    def _post_arrivee(self, run):
        """A l'arrivee : actions programmees (t s apres l'arret) et, si demande, arret des fonctions mises en marche avant le depart."""
        pre = run.get("pre")
        if not pre: return
        now = time.time(); t = run["train"]; fin = pre.get("fin") or []
        if pre.get("eteindre"):
            deja = {a["action"] for a in fin}             # une action reglee explicitement a l'arrivee l'emporte
            etat = {}
            for a in pre.get("actions") or []:
                if a["mode"] in ("on", "off"): etat[a["action"]] = a["mode"]
            for a, m in etat.items():
                if m == "on" and a not in deja: self.post.append((now, t, a, "off", 0))
        for a in fin: self.post.append((now + a["t"], t, a["action"], a["mode"], a["duree"]))

    def _fail(self, train, msg):
        self.appr.cancel(train); self.env.stop(train)
        run = self.runs.pop(train, None); self._release(train)
        self.last[train] = "interrompu : " + msg; self.env.addlog("%s : trajet interrompu, %s" % (train, msg)); self._res(train, "fail")

    def cancel(self, train, stop=True):
        if train not in self.runs: return
        self.appr.cancel(train)
        if stop: self.env.stop(train)
        self.runs.pop(train, None); self._release(train)
        self.last[train] = "annulé"; self.env.addlog("%s : trajet annulé" % train); self._res(train, "cancel")

    def _res(self, train, status):
        self.serial += 1; self.res[train] = (status, self.serial)

    def cancel_all(self):
        for t in list(self.runs): self.cancel(t, stop=False)

    def snapshot(self):
        out = {}; res = {}
        for t, r in self.runs.items():
            out[t] = {"etat": r["state"], "de": r["path"][0], "vers": r["dest"] + (" (gare %s)" % r["gare"] if r.get("gare") else ""), "canton": r["path"][r["idx"]],
                      "reste": len(r["path"]) - 1 - r["idx"], "chemin": r["path"], "raison": r["why"]}
            for j in range(r["idx"], min(r["idx"] + 3, len(r["path"]))):
                if self.reserved.get(r["path"][j]) == t: res[r["path"][j]] = {"train": t, "k": j - r["idx"]}
        return {"en_cours": out, "dernier": dict(self.last), "reserv": res, "blocages": self.deadlocks()}
