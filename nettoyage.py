"""Train de nettoyage : une loco parcourt sans fin tous les cantons libres du reseau (ou ceux qui se liberent avec le trafic).

Chaque etape est un trajet ordinaire (attentes, reservations, aiguilles, enclenchement : tout est gere par les trajets).
Choix de la destination : parmi les cantons pas encore nettoyes dans le tour, libres et non reserves par un autre train,
celui dont le chemin traverse le plus de cantons non nettoyes (a egalite, le plus court). Tout canton parcouru compte.
Si le train attend plus de ATTENTE_S qu'un canton se libere, la destination est abandonnee (reprise plus tard).
Un tour est fini quand tous les cantons atteignables ont ete parcourus ; on recommence (ou on s'arrete : « un seul tour »).
Les zones de detection sous aiguilles ne sont pas des destinations (elles sont traversees).
"""
import time
from trajets import plan_route

ATTENTE_S = 30.0          # attente maximale (s) avant d'abandonner une destination occupee
REPRISE_S = 120.0         # une destination abandonnee n'est pas reprise avant (s)


class Nettoyage:
    def __init__(self, env):
        self.env = env; self.on = False; self.train = None; self.vit = None; self.un_tour = False
        self.vu = {}; self.injoignable = {}; self.report = {}; self.tour = 0; self.dest = None
        self.msg = ""; self.t_hold = None; self.t_next = 0.0; self.etapes = 0

    def cantons(self):
        return [b["name"] for b in self.env.cfg.get("blocks", []) if not b.get("zone")]

    def start(self, train, canton, vit, un_tour=False):
        e = self.env
        if self.on: return "Le nettoyage tourne déjà (%s) : arrêtez-le d’abord." % self.train
        if train not in e.addr_by_name: return "Choisissez la loco du train de nettoyage."
        if not e.can_drive(train): return "Cette loco n’a pas de courbe de vitesse (étalonnage nécessaire)."
        if train in e.traj.runs: return "Cette loco a déjà un trajet en cours."
        if any(r["train"] == train for r in e.seq.runs.values()): return "Cette loco est occupée par une séquence."
        blocks = e.train_blocks(train)
        if not blocks: return "Placez d’abord la loco sur le canton de départ (clic droit sur le TCO)."
        if canton and canton not in blocks: return "La loco n’est pas sur %s mais sur %s : placez-la sur le canton de départ (clic droit sur le TCO)." % (canton, ", ".join(blocks))
        try: vit = float(str(vit).replace(",", "."))
        except (TypeError, ValueError): return "Vitesse invalide."
        vm = e.vmax_loco(train) or 200
        if not 5 <= vit <= vm: return "Vitesse entre 5 et %g km/h." % vm
        self.on = True; self.train = train; self.vit = vit; self.un_tour = bool(un_tour)
        self.vu = {b: time.time() for b in blocks}; self.injoignable = {}; self.report = {}
        self.tour = 1; self.dest = None; self.msg = ""; self.t_hold = None; self.t_next = 0.0; self.etapes = 0
        e.addlog("Nettoyage : %s part de %s à %g km/h (%d cantons à parcourir%s)" % (train, ", ".join(blocks), vit, len(self.cantons()), ", un seul tour" if un_tour else ""))
        return None

    def stop(self, why="arrêté", annuler=True):
        if not self.on: return
        self.on = False; t = self.train
        if annuler and t in self.env.traj.runs: self.env.traj.cancel(t)
        self.dest = None; self.msg = why
        self.env.addlog("Nettoyage %s (%s : %d étape(s), tour %d, %d/%d cantons parcourus dans ce tour)" % (
            why, t, self.etapes, self.tour, len(set(self.vu) & set(self.cantons())), len(self.cantons())))

    def _libre(self, b):
        e = self.env; o = e.occupant(b)
        if o and o != self.train: return False
        if not o and e.sensor_occupied(b): return False
        r = e.traj.reserved.get(b)
        return r in (None, self.train)

    def _choisir(self, start, now):
        e = self.env; T = self.train
        a_faire = [c for c in self.cantons() if c not in self.vu and c not in self.injoignable and self.report.get(c, 0) <= now and c != start]
        def cost(b):
            return 1.0 + (0.0 if self._libre(b) else 30.0)
        notes = []
        for c in a_faire:
            if not self._libre(c): continue
            r = plan_route(e.links, start, [c], cost, e.turnout_state)
            if not r: self.injoignable[c] = "aucun chemin"; continue
            p = r[0]
            if any(cost(b) >= 30 for b in p[1:]): continue            # chemin occupe pour l'instant
            neufs = sum(1 for b in p[1:] if b not in self.vu)
            notes.append((-neufs, len(p), c))
        notes.sort()
        return [c for _, _, c in notes]

    def tick(self, now):
        if not self.on: return
        e = self.env; T = self.train
        for b in e.train_blocks(T): self.vu.setdefault(b, now)
        run = e.traj.runs.get(T)
        if run and not run.get("nettoyage"): self.msg = "loco occupée par un autre trajet"; return
        if run:
            for b in run["path"][:run["idx"] + 1]: self.vu.setdefault(b, now)
            if run["state"] == "HOLD" and run.get("kind") == "occ":
                if self.t_hold is None: self.t_hold = now
                elif now - self.t_hold > ATTENTE_S and self.dest:
                    self.report[self.dest] = now + REPRISE_S
                    e.addlog("Nettoyage : %s attend depuis %d s (%s), destination %s remise à plus tard" % (T, ATTENTE_S, run.get("why") or "voie occupée", self.dest))
                    e.traj.cancel(T); self.t_hold = None; self.t_next = now + 1.0
            else: self.t_hold = None
            self.msg = "vers %s" % self.dest if self.dest else ""
            return
        if now < self.t_next: return
        blocks = e.train_blocks(T)
        if not blocks: return self.stop("arrêté : la loco n’est plus suivie sur le réseau", annuler=False)
        if len(blocks) > 1: self.msg = "attend d’être sur un seul canton (%s)" % ", ".join(blocks); self.t_next = now + 1.0; return
        start = blocks[0]
        tous = self.cantons()
        reste = [c for c in tous if c not in self.vu and c not in self.injoignable]
        if not reste:
            e.addlog("Nettoyage : tour %d terminé par %s (%d cantons parcourus%s)" % (
                self.tour, T, len(set(self.vu) & set(tous)), ", %d inaccessibles : %s" % (len(self.injoignable), ", ".join(sorted(self.injoignable))) if self.injoignable else ""))
            if self.un_tour: return self.stop("terminé (un tour)", annuler=False)
            self.tour += 1; self.vu = {start: now}; self.injoignable = {}; self.report = {}
            reste = [c for c in tous if c != start]
        for c in self._choisir(start, now)[:6]:
            err = e.traj.start(T, c, vmax=self.vit, now=now)
            if err and "marqueur" in err:                              # pas de marqueur d'arret : on s'arrete simplement en entrant
                err = e.traj.start(T, c, vmax=self.vit, now=now, mesure=True)
                if not err: e.traj.runs[T]["vmax"] = self.vit
            if not err:
                self.dest = c; self.etapes += 1; self.msg = "vers %s" % c; e.traj.runs[T]["nettoyage"] = True; return
            self.injoignable[c] = err
        self.dest = None; self.t_next = now + 3.0
        self.msg = "en attente : aucun canton restant n’est libre pour l’instant (%d restant(s))" % len([c for c in reste if c not in self.injoignable])

    def snapshot(self):
        tous = self.cantons(); vus = [c for c in tous if c in self.vu]
        return {"on": self.on, "train": self.train, "vit": self.vit, "tour": self.tour, "etapes": self.etapes, "dest": self.dest,
                "msg": self.msg, "un_tour": self.un_tour, "faits": len(vus), "total": len(tous),
                "restants": [c for c in tous if c not in self.vu and c not in self.injoignable],
                "inaccessibles": {c: v for c, v in self.injoignable.items()}}
