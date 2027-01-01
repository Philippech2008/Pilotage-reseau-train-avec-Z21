"""Pilotage Z21 - V1 : serveur local + interface web."""
import argparse, base64, collections, json, os, re, shutil, queue, threading, time, urllib.parse, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import z21 as zl
from tracker import Tracker
import vitesse as vit
from mesures import Mesures
import mesures
from etalonnage import Etalonnage
from freinage import EtalonnageFreinage, LR, LIBRE as FLIBRE
from approche import Approche
from trajets import Trajets
OTHER_END = {1: 2, 2: 1}
from sequences import Sequences
from horaires import Horaires
from nettoyage import Nettoyage
from mesure_auto import AutoMesure
from signaux import Signaux
from actions import Actions
import editeur as ed
APP_VERSION = "3.70"          # doit correspondre a PAGE_VERSION dans web/index.html (sinon l'interface demande de relancer)
import liaisons

BASE = os.path.dirname(os.path.abspath(__file__))


SON_RE = r"[A-Za-z0-9_.-]{1,60}\.(mp3|wav|ogg|m4a|MP3|WAV|OGG|M4A)"
SON_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4"}

class App:
    def __init__(self, cfgpath, ip=None):
        self.cfgpath = cfgpath
        self.cfg = json.load(open(cfgpath, encoding="utf-8"))
        self._ip_file = self.cfg["z21"]["ip"]           # adresse ecrite dans le fichier (l'option --ip / --sim ne la remplace qu'en memoire)
        if ip: self.cfg["z21"]["ip"] = ip
        self.lock = threading.RLock()
        self.version = 0
        self.link, self.power, self.estop = False, None, False
        self.sysinfo = {}
        self.locos, self.tstate, self.sub = {}, {}, set()
        self.bstate = {b["name"]: {"occ": None, "since": None} for b in self.cfg["blocks"]}
        self.log = collections.deque(maxlen=300)
        self.tq = queue.Queue()
        c = self.cfg["z21"]
        self.z = zl.Z21(c["ip"], c.get("port", 21105), c.get("turnout_offset", -1), self.on_event)
        # Z21 de traction (facultative) : recoit toutes les commandes de locos ; la principale garde aiguilles, retrosignalisation, signaux
        tr = c.get("traction") or {}
        self.link_t, self.power_t, self.sys_t = False, None, {}
        if tr.get("actif") and tr.get("ip"):
            self.zt = zl.Z21(tr["ip"], int(tr.get("port") or 21105), c.get("turnout_offset", -1), self.on_event_traction)
        else: self.zt = self.z
        mq = os.path.join(BASE, "marqueurs.json")
        self.marq = json.load(open(mq, encoding="utf-8")) if os.path.exists(mq) else {}
        vp = os.path.join(BASE, "vitesses.json")
        self.vit = json.load(open(vp, encoding="utf-8")) if os.path.exists(vp) else {}
        self.vnew_path = os.path.join(BASE, "vitesses_ajoutees.json")      # profils des locos creees dans l'interface (hors Train Controller)
        try: self.vnew = json.load(open(self.vnew_path, encoding="utf-8")) if os.path.exists(self.vnew_path) else {}
        except Exception: self.vnew = {}
        self.vit.update(self.vnew)
        self.name_of = {l["addr"]: l["name"] for l in self.cfg["locos"]}
        self.addr_by_name = {l["name"]: l["addr"] for l in self.cfg["locos"]}
        self.propres_path = os.path.join(BASE, "courbes_propres.json")
        self.propres = json.load(open(self.propres_path, encoding="utf-8")) if os.path.exists(self.propres_path) else {}
        for n, d in self.propres.items():
            if n in self.vit:
                self.vit[n]["propre_avant"] = d.get("avant"); self.vit[n]["propre_arriere"] = d.get("arriere")
        self.frein_path = os.path.join(BASE, "freinage.json")
        self.frein = json.load(open(self.frein_path, encoding="utf-8")) if os.path.exists(self.frein_path) else {}
        for n, d in self.frein.items():
            if n in self.vit:
                self.vit[n]["frein_avant"] = d.get("avant"); self.vit[n]["frein_arriere"] = d.get("arriere")
        dp = os.path.join(BASE, "distances.json")
        self.dist = json.load(open(dp, encoding="utf-8")).get("distances", {}) if os.path.exists(dp) else {}
        self.tcopath = os.path.join(BASE, "tco.json")
        self.tco = json.load(open(self.tcopath, encoding="utf-8")) if os.path.exists(self.tcopath) else None
        if self.tco and self.tco.get("pages"):          # TCO dessine dans l'editeur : liaisons recalculees a chaque lancement
            try:
                nl = liaisons.generate(self.tco, self.cfg["turnouts"])[0]
                if nl != self.tco.get("links"): self.tco["links"] = nl; ed._dump(self.tco, self.tcopath)
            except Exception as e: print("Liaisons non recalculées :", e)
        self.tbyid = {t["id"]: t for t in self.cfg["turnouts"]}
        # aiguilles talonnables : position memorisee (derniere imposee par un train ou reglee au TCO), sinon position normale
        p_tal = os.path.join(BASE, "aiguilles_talonnables.json")
        try: self.tal = json.load(open(p_tal, encoding="utf-8")) if os.path.exists(p_tal) else {}
        except Exception: self.tal = {}
        for t in self.cfg["turnouts"]:
            if not t.get("addr"): self.tstate[t["id"]] = self.tal.get(t["id"]) or t.get("normal") or "droit"
        self.tbyaddr = {t["addr"]: t for t in self.cfg["turnouts"]}
        addr_of = {l["name"]: l["addr"] for l in self.cfg["locos"]}
        self.tracker = Tracker((self.tco or {}).get("links"), os.path.join(BASE, "trains.json"), addr_of,
                               lambda tid: self.tstate.get(tid), lambda ad: self.locos.get(ad),
                               zones={q["name"] for q in (self.tco or {}).get("cantons", []) if q.get("zone") and q.get("name")})
        self.tracker.log = self.addlog
        self.tracker.passive = lambda tid: self.passive(tid) if hasattr(self, "tbyid") else ("*" if tid.startswith("H") else None)
        self.tracker.on_trail = lambda tid, pos: self._trail(tid, pos)
        def cm_s(ad, cran, fwd):                         # vitesse reelle de la loco en cm/s (echelle H0)
            p = self.vit.get(self.name_of.get(ad))
            return vit.kmh(p, cran, fwd) / 3.6 * 100.0 / 87.1 if p else None
        self.mes = Mesures(os.path.join(BASE, "longueurs.json"), cm_s)
        self.mes.valid = lambda a, b: self._pair_ok(a, b)
        self.mes.traverse = lambda a, b: self._pair_traverse(a, b)
        self.appr = Approche(self._appr_drive, self.addlog)
        self._addr_of = addr_of
        self.traj = Trajets(self, self.appr)
        self.seq = Sequences(self, self.traj)
        self.sig = Signaux(self, self.z, os.path.join(BASE, "signaux.json"))
        self.act = Actions(self, os.path.join(BASE, "actions.json"))
        self.lmpath = os.path.join(BASE, "longueurs_manuelles.json")      # longueurs saisies a la main (cantons en impasse...)
        try: self.lman = {k: float(v) for k, v in json.load(open(self.lmpath, encoding="utf-8")).items()} if os.path.exists(self.lmpath) else {}
        except Exception: self.lman = {}
        self.automes = AutoMesure(self, self.traj, self.mes)
        self.pend_occ = {}; self.debounce_s = float(self.cfg.get("z21", {}).get("debounce_s", 1.0))
        self.init_until = time.time() + 30.0                       # fenetre pendant laquelle les premiers rapports des detecteurs sont des etats initiaux
        self.gpath = os.path.join(BASE, "gares.json")
        self.gares = json.load(open(self.gpath, encoding="utf-8")) if os.path.exists(self.gpath) else []
        self.seqpath = os.path.join(BASE, "sequences.json")
        self.hor = Horaires(self, os.path.join(BASE, "horaires.json"))
        self.net = Nettoyage(self)
        self.seqdefs = {"seqs": [], "anims": []}
        if os.path.exists(self.seqpath):
            try: self.seqdefs.update(json.load(open(self.seqpath, encoding="utf-8")))
            except Exception: pass
        self.gov = {}                                   # train -> consigne de vitesse (km/h) atteinte progressivement
        self.inpath = os.path.join(BASE, "inertie.json")
        self.inertie = {"acc_s": 6.0, "dec_s": 4.0}     # secondes pour passer de 0 a 100 km/h (0 = pas d'inertie logicielle)
        if os.path.exists(self.inpath):
            try:
                d = json.load(open(self.inpath, encoding="utf-8"))
                self.inertie.update({k: float(v) for k, v in d.items() if k in ("acc_s", "dec_s")})
                if "anticip" in d: self.inertie["anticip"] = bool(d["anticip"])
            except Exception: pass
        # longueur des trains (loco + wagons) et "queues" : cantons liberes physiquement mais encore occupes par les wagons
        self.lpath = os.path.join(BASE, "longueur_wagons.json")
        self.ltrain = json.load(open(self.lpath, encoding="utf-8")) if os.path.exists(self.lpath) else {}     # nom -> longueur des WAGONS seuls (cm)
        old = os.path.join(BASE, "longueur_train.json")                 # ancien format : longueur totale du convoi -> on retranche la loco
        if not os.path.exists(self.lpath) and os.path.exists(old):
            try:
                tot = json.load(open(old, encoding="utf-8"))
                lens = {l["name"]: l.get("length") for l in self.cfg["locos"]}
                self.ltrain = {n: round(max(0.0, float(v) - (float(lens.get(n)) if isinstance(lens.get(n), (int, float)) and 0 < lens.get(n) < 1000 else 25.0)), 1) for n, v in tot.items()}
                self.ltrain = {n: v for n, v in self.ltrain.items() if v > 0}
                json.dump(self.ltrain, open(self.lpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            except Exception: self.ltrain = {}
        self.tpath = os.path.join(BASE, "types_train.json")
        self.ttype = json.load(open(self.tpath, encoding="utf-8")) if os.path.exists(self.tpath) else {}
        self.cwpath = os.path.join(BASE, "cote_wagons.json")             # train -> "arriere" (defaut) | "avant" : cote de la loco ou sont attelés les wagons
        self.vwpath = os.path.join(BASE, "vitesse_wagons.json")        # nom de loco -> vitesse maxi (km/h) de ses wagons attelés
        try: self.vwag = {k: float(v) for k, v in json.load(open(self.vwpath, encoding="utf-8")).items()} if os.path.exists(self.vwpath) else {}
        except Exception: self.vwag = {}
        self.cwag = json.load(open(self.cwpath, encoding="utf-8")) if os.path.exists(self.cwpath) else {}
        self.tails = {}                                 # canton -> {"train", "cm"} (distance restant a parcourir avant liberation)
        self._tail_t = time.time()
        self.tend = {}                                  # aiguille -> canton -> extremites du canton ou elle se trouve
        self.hx = {}                                    # train -> [canton de tete, distance parcourue depuis l'entree (cm)]
        # au demarrage, la position des trains poses dans leur canton est inconnue : par securite l'aiguille derriere eux est
        # verrouillee (la queue pourrait la chevaucher). L'interface demande si tous les trains sont degages des aiguilles.
        self.ask_unlock = bool(self.tracker.trains)
        self.touch = {}                                 # aiguille -> cantons qu'elle relie
        self._index_links()
        self.tracker.on_release = self._on_release
        self.tracker.tail_of = lambda b: (self.tails.get(b) or {}).get("train")
        self.links = self.tracker.links
        self._tsent = {}
        self.trajpath = os.path.join(BASE, "trajets.json")
        self.trajdefs = json.load(open(self.trajpath, encoding="utf-8")) if os.path.exists(self.trajpath) else []
        self.tracker.on_move = self._on_move
        self.fre = EtalonnageFreinage(self._eta_drive, lambda tid, pos: self.tq.put((self.tbyid[tid], pos)), self._eta_check, self._fre_done, self.addlog, self._is_free)
        self.eta = Etalonnage(self._eta_drive, lambda tid, pos: self.tq.put((self.tbyid[tid], pos)), self._eta_check, self._eta_done, self.addlog, self._is_free)
        self._index_detectors()

    def _cfg_file(self):
        c = json.loads(json.dumps(self.cfg)); c["z21"]["ip"] = self._ip_file; return c

    # ---- tables derivees du plan (recalculees apres une modification dans l'editeur) ----
    def _index_detectors(self):
        self.ln, self.rb, self.can = {}, {}, {}
        for b in self.cfg["blocks"]:
            d = b.get("det") or {"kind": "none"}
            if d["kind"] == "loconet": self.ln.setdefault(d["sensor"], []).append(b["name"])
            elif d["kind"] == "rbus": self.rb.setdefault((d["module"], d["port"]), []).append(b["name"])
            elif d["kind"] == "can": self.can.setdefault((d["module"], d["port"]), []).append(b["name"])

    def _index_links(self):
        self.touch.clear(); self.tend.clear()
        for bk, ends in (self.tracker.links or {}).items():
            for e_, lks in ends.items():
                for lk in lks:
                    for tid, _p in lk["cond"]:
                        self.touch.setdefault(tid, set()).update((bk, lk["to"]))
                        self.tend.setdefault(tid, {}).setdefault(bk, set()).add(int(e_))          # extremites des cantons ou se trouve l'aiguille
                        self.tend[tid].setdefault(lk["to"], set()).add(int(lk["end"]))

    # ---- editeur de TCO : enregistrement + rechargement a chaud ----
    def editor_save(self, b):
        try: tco, blocks, turnouts, warn = ed.validate(b["tco"], b.get("blocks") or [], b.get("turnouts") or [])
        except ValueError as e: return str(e)
        ren = {o: n for o, n in (b.get("renames") or {}).items() if o and n and o != n}
        with self.lock:
            names = {x["name"] for x in blocks}
            for n, d in self.tracker.trains.items():
                lost = [x for x in d["blocks"] if x not in names and x not in ren]
                if lost: return "Le train %s est posé sur « %s », qui n’existe plus dans le dessin : retirez-le d’abord." % (n, lost[0])
            if ren and (self.traj.runs if hasattr(self.traj, "runs") else None): return "Un trajet est en cours : attendez la fin avant de renommer des cantons."
            bk = ed.backup(BASE, ["tco.json", os.path.basename(self.cfgpath)] + list(ed.RENAME_FILES))
            touched = ed.rename_in_files(BASE, ren) if ren else []
            self.cfg["blocks"], self.cfg["turnouts"] = blocks, turnouts
            tco["links_manuels"] = ed._rename_obj(tco.get("links_manuels") or {}, ren)
            tco["links"], _p, issues, loops = liaisons.generate(tco, turnouts)       # liaisons toujours recalculees depuis le dessin
            self.tco = tco
            self._save_cfg(); ed._dump(self.tco, self.tcopath)
            # tables en memoire
            self.tbyid = {t["id"]: t for t in turnouts}
            self.tbyaddr = {t["addr"]: t for t in turnouts if t["addr"]}
            self.tstate = {k: v for k, v in self.tstate.items() if k in self.tbyid}
            for t in turnouts:
                if not t.get("addr"): self.tstate[t["id"]] = self.tal.get(t["id"]) or t.get("normal") or "droit"
            old = self.bstate; self.bstate = {}
            back = {n: o for o, n in ren.items()}
            for x in blocks: self.bstate[x["name"]] = old.get(back.get(x["name"], x["name"]), {"occ": None, "since": None})
            self._index_detectors()
            self.tracker.zones = {x["name"] for x in blocks if x["zone"]}
            for d in self.tracker.trains.values():
                d["blocks"] = [ren.get(x, x) for x in d["blocks"]]; d["face"] = {ren.get(k, k): v for k, v in d.get("face", {}).items()}
            self.tracker.links.clear(); self.tracker.links.update(self.tco["links"]); self._index_links(); self._set_ref()
            if ren:
                self.marq = ed._rename_obj(self.marq, ren); self.gares = ed._rename_obj(self.gares, ren)
                self.trajdefs = ed._rename_obj(self.trajdefs, ren); self.seqdefs = ed._rename_obj(self.seqdefs, ren)
                self.dist = ed._rename_obj(self.dist, ren); self.lman = ed._rename_obj(self.lman, ren)
                for o, n in ren.items(): self.addlog("Canton « %s » renommé « %s »" % (o, n))
            nerr = sum(1 for i in issues if i["niv"] == "erreur")
            self.addlog("TCO enregistré (%d cantons, %d aiguilles, %d liaisons%s) — sauvegarde : %s" % (len(blocks), len(turnouts),
                        sum(len(L) for E in self.tco["links"].values() for L in E.values()) // 2, ", %d incohérence(s)" % nerr if nerr else "", os.path.relpath(bk, BASE)))
            self.bump()
        restart = sorted(set(touched) & set(ed.NEED_RESTART))
        return {"warnings": warn, "restart": restart, "issues": issues}

    def editor_links(self, b):
        """Apercu des liaisons pour l'editeur (rien n'est enregistre)."""
        try: _l, full, issues, loops = liaisons.generate(b["tco"], b.get("turnouts") or [])
        except Exception as e: return "Erreur de génération des liaisons : %s" % e
        return {"links": full, "issues": issues, "boucles": loops}

    # ---- demarrage -----------------------------------------------------
    def start(self):
        self._set_ref()
        import trajets as _tj; _tj.PASSIVE = self.passive          # aiguilles talonnables dans la recherche d'itineraire
        self.z.start()
        if self.zt is not self.z: self.zt.start()
        threading.Thread(target=self._tworker, daemon=True).start()
        threading.Thread(target=self._eta_loop, daemon=True).start()
        threading.Thread(target=self._init_seq, daemon=True).start()

    def _init_seq(self):
        while not self.z.up: time.sleep(0.5)
        time.sleep(0.5)
        for t in self.cfg["turnouts"]:
            if t.get("addr"): self.z.turnout_info(t["addr"]); time.sleep(0.03)
        self.z.rbus_get(0); self.z.rbus_get(1)
        if self.cfg["z21"].get("probe", True): self.z.probe_detectors()
        self.init_until = max(self.init_until, time.time() + 6.0)

    def addlog(self, text):
        self.log.appendleft("%s  %s" % (time.strftime("%H:%M:%S"), text))

    def bump(self):
        self.version += 1

    # ---- evenements Z21 -------------------------------------------------
    def _voisin_actif(self, n):
        """Un canton voisin (zones sans detecteur traversees) est-il occupe ou porte-t-il un train ? Une vraie entree de train vient toujours de la."""
        for end in ("1", "2"):
            for lk in self.links.get(n, {}).get(end, []):
                c = lk["to"]; h = 0; prev = lk
                while self.is_zone(c) and h < 3:
                    nx = self.links.get(c, {}).get(str(OTHER_END[prev["end"]]), [])
                    if not nx: break
                    prev = nx[0]; c = prev["to"]; h += 1
                if c != n and (self.sensor_occupied(c) or self.occupant(c)): return True
        return False

    def _anti_parasite(self, now):
        """Applique les occupations isolees confirmees (restees allumees assez longtemps)."""
        for n, t0 in list(self.pend_occ.items()):
            if now - t0 >= self.debounce_s:
                del self.pend_occ[n]; self.set_block([n], True, _confirm=True)

    def set_block(self, names, occ, _confirm=False):
        for n in names:
            b = self.bstate[n]
            if not occ and n in self.pend_occ:                 # l'occupation isolee s'eteint avant confirmation : parasite
                self.addlog("Occupation parasite ignorée : %s (%.2f s, aucun train voisin)" % (n, time.time() - self.pend_occ.pop(n)))
                continue
            if occ and not _confirm and b["occ"] is not True and b["occ"] is not None and self.debounce_s > 0 and time.time() >= self.init_until and not self._voisin_actif(n):
                self.pend_occ.setdefault(n, time.time()); continue         # apparition isolee : on attend qu'elle se confirme
            if b["occ"] != occ:
                # 1er evenement d'un detecteur : etat initial (rapports de demarrage) seulement pendant la fenetre d'initialisation.
                # Passe ce delai, un detecteur muet depuis le demarrage qui change d'etat est un vrai mouvement.
                first = b["occ"] is None and time.time() < self.init_until
                b["occ"], b["since"] = occ, time.time()
                if first: (self.tracker.free.discard if occ else self.tracker.free.add)(n)   # etat initial : pas un mouvement
                else:
                    self.tracker.on_block(n, occ); self.eta.on_block(n, occ, time.time()); self.fre.on_block(n, occ, time.time())

    def on_event_traction(self, kind, **d):
        """Evenements de la Z21 de traction : liaison, etat de la voie, locos. Le reste (aiguilles, detecteurs) est ignore."""
        if kind == "link":
            with self.lock:
                self.link_t = d["up"]; self.addlog("Z21 traction " + ("connectée" if d["up"] else "injoignable"))
            if d["up"]:
                for a in list(self.sub): self.zt.loco_info(a); time.sleep(0.02)   # re-abonnement aux locos deja suivies
        elif kind == "power":
            with self.lock:
                self.power_t = d["state"]; self.addlog("Voie (traction) : " + d["state"])
            if d["state"] != "on": self.on_event("power", state=d["state"])
            elif getattr(self, "_zero_pending", False): self._zero_pending = False; self.zero_all("retour du courant (traction)", 0)        # coupure cote traction : on arrete tout comme sur la principale
        elif kind == "system":
            with self.lock:
                st = d["state"]; self.power_t = "short" if st & 4 else ("off" if st & 2 else "on")
                self.sys_t = {"mA": d["current"], "temp": d["temp"], "volt": round(d["volt"], 1)}
        elif kind in ("estop", "loco"): self.on_event(kind, **d)

    def on_event(self, kind, **d):
        with self.lock:
            if kind == "link":
                self.link = d["up"]; self.addlog("Z21 " + ("connectée" if d["up"] else "injoignable"))
                if d["up"]: self.init_until = time.time() + 15.0; threading.Thread(target=self._init_seq, daemon=True).start()
            elif kind == "power":
                self.power = d["state"]; self.addlog("Voie : " + d["state"])
                if d["state"] == "on" and getattr(self, "_zero_pending", False): self._zero_pending = False; self.zero_all("retour du courant", 0)
                if d["state"] != "on": self.zero_all("voie coupée"); self.hor.suspend("voie coupée"); self.net.stop("arrêté (voie coupée)", annuler=False); self.eta.abort("voie coupée"); self.fre.abort("voie coupée"); self.appr.cancel_all(); self.automes.stop("interrompue (voie coupée ou arrêt d’urgence)"); self.traj.cancel_all(); self.seq.cancel_all(); self.gov.clear()
            elif kind == "estop":
                if not self.estop: self.zero_all("arrêt d’urgence"); self.hor.suspend("arrêt d’urgence"); self.net.stop("arrêté (arrêt d’urgence)", annuler=False)
                self.estop = True; self.addlog("Arrêt d’urgence actif"); self.eta.abort("arrêt d’urgence"); self.fre.abort("arrêt d’urgence"); self.appr.cancel_all(); self.automes.stop("interrompue (voie coupée ou arrêt d’urgence)"); self.traj.cancel_all(); self.seq.cancel_all(); self.gov.clear()
            elif kind == "system":
                st = d["state"]
                self.power = "short" if st & 4 else ("off" if st & 2 else "on")
                self.estop = bool(st & 1)
                self.sysinfo = {"mA": d["current"], "temp": d["temp"], "volt": round(d["volt"], 1)}
            elif kind == "loco":
                self.locos[d["addr"]] = {"speed": d["speed"], "forward": d["forward"], "funcs": d["funcs"]}
                self.mes.on_loco(d["addr"], d["speed"], d["forward"], time.time())
                if d["speed"] > 0: self.estop = False
            elif kind == "turnout":
                t = self.tbyaddr.get(d["addr"])
                if t and d["zz"] in (1, 2):
                    out = d["zz"] - 1
                    self.tstate[t["id"]] = "droit" if out == self._straight_out(t) else "devie"
            elif kind == "loconet":
                self.addlog("LocoNet capteur %d : %s" % (d["sensor"], "OCCUPÉ" if d["occ"] else "libre"))
                self.set_block(self.ln.get(d["sensor"], []), d["occ"])
            elif kind == "rbus":
                g, data = d["group"], d["data"]
                for (m, port), names in self.rb.items():
                    if (m - 1) // 10 == g and (m - 1) % 10 + 1 <= len(data):
                        self.set_block(names, bool(data[(m - 1) % 10] >> (port - 1) & 1))
            elif kind == "can":
                if d["type"] == 1:                       # etat d'occupation (0x1000 = occupe)
                    occ = bool(d["v1"] & 0x1000)
                    port = d["port"] + self.cfg["z21"].get("can_port_offset", 1)
                    module = d["module"] + self.cfg["z21"].get("can_module_offset", 1)
                    names = self.can.get((module, port))
                    txt = "CAN module %d port %d : %s" % (module, port, "OCCUPÉ" if occ else "libre")
                    if names:
                        if self.bstate[names[0]]["occ"] != occ: self.addlog(txt)
                        self.set_block(names, occ)
                    else:
                        self.addlog(txt + " (non associé)")
            elif kind == "raw":
                self.addlog(d["text"])
            self.bump()

    # ---- etalonnage de la vitesse ------------------------------------------
    def _eta_drive(self, name, avant, cran):
        ad = self.addr_by_name[name]
        self._loco({"addr": ad, "forward": avant}); self._loco({"addr": ad, "speed": cran})

    def _is_free(self, block):
        return self.bstate.get(block, {}).get("occ") is not True

    # ---- circuit d'etalonnage (vitesse et freinage) : depart -> mesure -> sortie, choisi dans l'onglet Reseau ----
    def circuit(self):
        """Retourne (circuit, erreur). Le sens de depart et les aiguilles sont deduits des liaisons du TCO."""
        e = self.cfg.get("etalonnage") or {}
        if not e and all(n in self.links for n in ("Canton 28", "Canton 29", "Canton 34")):     # ancien reseau : valeurs historiques
            e = {"depart": "Canton 28", "mesure": "Canton 29", "sortie": "Canton 34"}
        dep, mes, sor = e.get("depart"), e.get("mesure"), e.get("sortie")
        if not (dep and mes and sor): return None, "Choisissez d’abord le circuit d’étalonnage (onglet Réseau) : canton de départ, de mesure et de sortie."
        for n in (dep, mes, sor):
            if n not in self.links: return None, "Circuit d’étalonnage : le canton « %s » n’existe pas dans le TCO." % n
        if len({dep, mes, sor}) < 3: return None, "Circuit d’étalonnage : il faut trois cantons différents."
        for fe in ("2", "1"):
            for lk in self.links[dep].get(fe, []):
                if lk["to"] != mes: continue
                out = "2" if lk["end"] == 1 else "1"                # on traverse le canton de mesure
                for lk2 in self.links[mes].get(out, []):
                    if lk2["to"] != sor: continue
                    aig = []
                    for t, p in lk["cond"] + lk2["cond"]:
                        if [t, p] not in aig: aig.append([t, p])
                    return {"depart": dep, "mesure": mes, "sortie": sor, "face": int(fe), "aiguilles": aig,
                            "noms": {t: (self.tbyid.get(t) or {}).get("name") or t for t, _p in aig},
                            "longueur": self._ref_len(mes)}, None
        return None, "Circuit d’étalonnage : pas de voie directe %s → %s → %s (les trois cantons doivent se suivre)." % (dep, mes, sor)

    def _eta_check(self, name, avant=True):
        """La loco part seule du canton de depart, face au canton de mesure, a environ 1 m de la limite."""
        c, err = self.circuit()
        if err: return err
        dep, mes = c["depart"], c["mesure"]
        d = self.tracker.trains.get(name)
        if not d or dep not in d["blocks"]:
            return "Placez d’abord la loco dans %s (clic droit sur le TCO), face à %s, à environ 1 m de la limite." % (dep, mes)
        if len(d["blocks"]) != 1: return "La loco doit être seule dans %s (elle est aussi dans : %s)." % (dep, ", ".join(b for b in d["blocks"] if b != dep))
        if d["face"].get(dep) != c["face"]:
            return "La loco est posée dans le mauvais sens : en marche avant elle doit rouler vers %s. Replacez-la avec le bon sens." % mes
        if not c["longueur"]: return "Indiquez la longueur de %s (onglet Réseau, circuit d’étalonnage)." % mes
        return None

    def _ref_len(self, mes=None):
        """Longueur du canton de mesure : celle saisie pour le circuit (onglet Reseau), sinon longueur saisie a la main ou etalonnee.
        Jamais une mesure automatique."""
        e = self.cfg.get("etalonnage") or {}
        if mes is None: c, _ = self.circuit(); mes = c and c["mesure"]
        if e.get("longueur_cm") and (not e.get("mesure") or e.get("mesure") == mes): return float(e["longueur_cm"])
        d = self.lengths().get(mes) if mes else None
        if d and d["src"] in ("manuel", "étalonnage"): return d["cm"]
        return 284.0 if mes == "Canton 29" and not e else None

    def _etal_info(self):
        c, err = self.circuit(); e = self.cfg.get("etalonnage") or {}
        return {"reglage": e, "circuit": c, "erreur": err}

    # ---- onglet Reseau : centrales, circuit d'etalonnage, inventaire, export / import ----
    def reseau_z21(self, b):
        def ip_ok(v):
            parts = str(v or "").strip().split(".")
            return len(parts) == 4 and all(x.isdigit() and 0 <= int(x) <= 255 for x in parts)
        ip = str(b.get("ip") or "").strip()
        if not ip_ok(ip): return "Adresse IP de la Z21 principale invalide."
        tr = b.get("traction") or {}
        tip = str(tr.get("ip") or "").strip()
        if tr.get("actif") and not ip_ok(tip): return "Adresse IP de la Z21 de traction invalide."
        if tr.get("actif") and tip == ip: return "Les deux Z21 doivent avoir des adresses différentes."
        try: port, tport, off = int(b.get("port") or 21105), int(tr.get("port") or 21105), int(b.get("turnout_offset", -1))
        except ValueError: return "Port ou décalage d’adresse : nombre entier attendu."
        with self.lock:
            z = self.cfg["z21"]; self._ip_file = ip; z["port"] = port; z["turnout_offset"] = off
            z["traction"] = {"actif": bool(tr.get("actif")), "ip": tip or "192.168.0.112", "port": tport}
            self._save_cfg(); self.addlog("Centrales Z21 enregistrées (principale %s%s) : relancez l’application pour les appliquer."
                                          % (ip, (", traction %s" % tip) if tr.get("actif") else ""))
        return {"restart": True}

    def reseau_etal(self, b):
        e = {k: (b.get(k) or "").strip() for k in ("depart", "mesure", "sortie")}
        try: L = float(str(b.get("longueur_cm") or "").replace(",", "."))
        except ValueError: return "Longueur : nombre de centimètres attendu."
        if not 20 <= L <= 2000: return "Longueur du canton de mesure : entre 20 et 2000 cm."
        e["longueur_cm"] = L
        with self.lock:
            old = self.cfg.get("etalonnage"); self.cfg["etalonnage"] = e
            c, err = self.circuit()
            if err: self.cfg["etalonnage"] = old; return err
            self._save_cfg(); self._set_ref()
            self.addlog("Circuit d’étalonnage : %s → %s (%g cm) → %s" % (c["depart"], c["mesure"], L, c["sortie"]))
        return {"circuit": c}

    def inventaire_save(self, b):
        """Detecteurs / vitesses des cantons et adresses des aiguilles saisis dans le tableau de l'onglet Reseau."""
        B = {x["name"]: x for x in self.cfg["blocks"]}; T = {x["id"]: x for x in self.cfg["turnouts"]}
        nb, nt = [], []
        try:
            for x in b.get("blocks") or []:
                if x.get("name") not in B: return "Canton inconnu : « %s »." % x.get("name")
                vm = x.get("vmax"); vm = None if vm in (None, "", 0, "0") else ed._int(vm, x["name"] + " : vitesse max", 1, 400)
                nb.append((x["name"], ed.clean_det(x.get("det"), x["name"]), vm))
            for x in b.get("turnouts") or []:
                if x.get("id") not in T: return "Aiguille inconnue : « %s »." % x.get("id")
                nt.append((x["id"], ed._int(x.get("addr") or 0, (T[x["id"]].get("name") or x["id"]) + " : adresse", 0, 2048),
                           bool(x.get("invert")), "devie" if x.get("normal") == "devie" else "droit"))
        except ValueError as e: return str(e)
        with self.lock:
            ed.backup(BASE, [os.path.basename(self.cfgpath)])
            for n, d, vm in nb: B[n]["det"] = d; B[n]["vmax"] = vm
            for i, a, inv, nor in nt:
                T[i]["addr"] = a; T[i]["invert"] = inv; T[i]["normal"] = nor
                if not a: self.tstate[i] = self.tal.get(i) or nor   # talonnable : derniere position connue
            self.tbyaddr = {t["addr"]: t for t in self.cfg["turnouts"] if t.get("addr")}
            self._index_detectors(); self._save_cfg(); self.bump()
            self.addlog("Inventaire enregistré : %d canton(s), %d aiguille(s) mis à jour" % (len(nb), len(nt)))
        return True

    def _data_files(self):
        return sorted(f for f in os.listdir(BASE) if f.endswith(".json") and os.path.isfile(os.path.join(BASE, f)))

    def export_all(self):
        out = {"format": "pilotage_z21", "version": 1, "date": time.strftime("%Y-%m-%d %H:%M:%S"), "fichiers": {}}
        for f in self._data_files():
            try: out["fichiers"][f] = json.load(open(os.path.join(BASE, f), encoding="utf-8"))
            except Exception: pass
        if os.path.basename(self.cfgpath) in out["fichiers"]: out["fichiers"][os.path.basename(self.cfgpath)] = self._cfg_file()
        return out

    def import_all(self, b):
        d = b.get("data") or {}
        if d.get("format") != "pilotage_z21" or not isinstance(d.get("fichiers"), dict): return "Ce fichier n’est pas un export de Pilotage Z21."
        F = d["fichiers"]
        for f in F:
            if not (f.endswith(".json") and f.replace(".json", "").replace("_", "").replace("-", "").isalnum()): return "Nom de fichier refusé dans l’export : %s" % f
        if "reseau.json" not in F or "tco.json" not in F: return "L’export doit contenir au moins reseau.json et tco.json."
        with self.lock:
            bk = ed.backup(BASE, self._data_files())
            for f, o in F.items(): ed._dump(o, os.path.join(BASE, f))
            self.addlog("Import de %d fichier(s) (export du %s) — ancienne version dans %s. Relancez l’application." % (len(F), d.get("date", "?"), os.path.relpath(bk, BASE)))
        return {"restart": True, "n": len(F)}

    def _pair_ok(self, a, b):
        """Mesure a>b encore valable : les deux cantons existent et b suit a (directement ou a travers une zone)."""
        L = self.links
        if a not in L or b not in L: return False
        for E in L[a].values():
            for lk in E:
                if lk["to"] == b: return True
                if lk["to"] in self.tracker.zones:
                    for E2 in L.get(lk["to"], {}).values():
                        if any(x["to"] == b for x in E2): return True
        return False

    def _pair_traverse(self, a, b):
        """La mesure a>b donne la longueur de a seulement si le train a pu entrer dans a par l'extremite opposee a celle
        qui mene a b (sinon a est une impasse : le train est entre et ressorti par le meme bout)."""
        L = self.links.get(a) or {}
        def reach(e):
            for lk in L.get(e, []):
                if lk["to"] == b: return True
                if lk["to"] in self.tracker.zones and any(x["to"] == b for E2 in self.links.get(lk["to"], {}).values() for x in E2): return True
            return False
        return any(reach(e) and L.get("2" if e == "1" else "1") for e in ("1", "2"))

    def _set_ref(self):
        """Troncon de reference pour l'onglet Mesures (mesures.REFERENCES)."""
        c, _ = self.circuit()
        mesures.REFERENCES.clear()
        if c and c["longueur"]: mesures.REFERENCES[(c["mesure"], c["sortie"])] = c["longueur"]

    def _eta_done(self, name, avant, results):
        p = self.vit[name]
        own = {"crans": [r["cran"] for r in results], "kmh": [round(r["cm_s"] * 3.6 * 87.1 / 100.0, 2) for r in results]}
        key = "avant" if avant else "arriere"
        self.propres.setdefault(name, {})[key] = own; p["propre_" + key] = own
        json.dump(self.propres, open(self.propres_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def _eta_rows(self):
        n = self.eta.name; p = self.vit.get(n)
        if not p: return []
        out = []
        for avant, rows in ((True, self.eta.res_f), (False, self.eta.res_b)):
            for r in rows:
                tc = vit.kmh(p, r["cran"], avant, brut=True); mes = r["cm_s"] * 3.6 * 87.1 / 100.0
                out.append({"sens": "avant" if avant else "arrière", "cran": r["cran"], "tc": round(tc, 1), "mes": round(mes, 1),
                            "rapport": round(mes / tc, 3) if tc else None, "n": r["n"], "ecart": r["ecart"]})
        return out

    def _fre_done(self, name, avant, fit, results):
        key = "avant" if avant else "arriere"
        d = {"tau": fit["tau"], "offset": fit["offset"], "lr": LR,
             "points": [{"v0": r["v0"], "extra": r["extra"], "n": r["n"]} for r in results]}
        self.frein.setdefault(name, {})[key] = d; self.vit[name]["frein_" + key] = d
        json.dump(self.frein, open(self.frein_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def _fre_rows(self):
        return [{"sens": "avant" if r.get("avant", True) else "arrière", "kmh": round(r["v0"] * 3.6 * 87.1 / 100.0, 1), "extra": r["extra"], "n": r["n"]} for r in self.fre.results]

    # ---- arret automatique au marqueur ------------------------------------
    def _on_move(self, train, frm, to):
        self.hx[train] = [to, 0.0]; self.act.on_move(train)
        self.mes.on_move(train, self._addr_of.get(train), frm, to, time.time())
        try:
            self.traj.on_move(train, frm, to)
            started = self._appr_move(train, to)
            self.traj.after_move(train, started)
        except Exception as e: self.addlog("Arrêt au marqueur / trajet : erreur %s" % e)

    def _appr_drive(self, name, avant, cran):
        self._loco({"addr": self.addr_by_name[name], "speed": cran, "_int": True})

    def _appr_move(self, train, block):
        if train not in self.appr.armed: return
        ad = self.addr_by_name.get(train); p = self.vit.get(train); cur = self.locos.get(ad)
        if not p or not cur: return
        want = self.appr.armed[train]
        if want and want != block: return
        run = self.traj.runs.get(train)
        vue = run and run.get("vue")
        if vue and vue["block"] == block and run["path"][run["idx"]] == block:       # marche a vue : arret derriere la queue du train precedent
            sf = (vue["dstop"], max(0.0, vue["dstop"] - 60.0), "fret")
        else:
            mk_all = self.marq.get(block)
            if not mk_all:
                self.addlog("%s : pas de marqueur pour %s, l’arrêt reste armé pour le canton suivant" % (train, block)); return
            me = self.tracker.moving_end(train, block)
            mk = mk_all.get("A" if me == 1 else "B") if me else None
            sf = self.stop_for(train, mk or {}, "fret" if run and run["state"] == "HOLD" else None)
            if not sf:
                self.addlog("%s : pas de marqueur d’arrêt dans %s dans ce sens, l’arrêt reste armé" % (train, block)); return
        dstop, ds, kind = sf
        avant = cur["forward"]
        x0 = run.get("x", 0.0) if run and run["state"] == "HOLD" and run["path"][run["idx"]] == block else 0.0
        w = self.wagons_ahead(train)      # refoulement (wagons DEVANT la loco dans le sens de marche, selon le cote d'attelage et le sens) :
        if w > 1:                         # la tete du convoi est le dernier wagon, deja engage de w quand le detecteur voit la loco
            if kind == "voy": dstop -= self.loco_len(train)      # repere voyageurs = attelage : en refoulement c'est l'extremite de la loco cote wagons qui entre en premier
            dstop = max(dstop - w, 5.0); ds = max(0.0, ds - w)
            self.addlog("%s : refoulement (wagons devant la loco), wagons déjà engagés (%.0f cm) pris en compte : arrêt à %.0f cm de l’entrée de %s" % (train, w, dstop, block))
        if x0 > 1:                      # l'arret est demande en cours de canton : les distances du marqueur partent de l'entree
            dstop -= x0; ds = max(0.0, ds - x0)
            self.addlog("%s : arrêt demandé %.0f cm après l’entrée dans %s, distance restante %.0f cm" % (train, x0, block, dstop))
        if kind != "fret": self.addlog("%s : arrêt à quai (%s) à %.0f cm de l’entrée de %s" % (train, "voyageurs" if kind == "voy" else "autorail", dstop, block))
        elif self.ttype.get(train, "fret") != "fret" and not (run and run["state"] == "HOLD"): self.addlog("%s : pas de marqueur %s dans %s, arrêt en bout de canton" % (train, "voyageurs" if self.ttype.get(train) == "voy" else "autorail", block))
        v0 = vit.cm_s(p, cur["speed"], avant)
        if not v0 or v0 <= 0: return
        fr = p.get("frein_avant" if avant else "frein_arriere")
        extra = (lambda v: fr["offset"] + fr["tau"] * v) if fr else (lambda v: 0.4 * v)
        vmin = vit.cm_s(p, vit.seuil_cran(p, avant), avant)
        self.appr.on_entry(train, block, time.time(), dict(
            v0=v0, vmin=vmin, extra=extra, ds=ds, dstop=dstop, avant=avant,
            cran_of=lambda v: vit.cran_pour(p, v * 3.6 * 87.1 / 100.0, avant)))
        return train in self.appr.act

    # ---- interface utilisee par les trajets automatiques --------------------
    def gare_cantons(self, name):
        g = next((x for x in self.gares if x["name"] == name), None)
        return list(g["cantons"]) if g else None
    def start_ok(self, d, cur):
        st = d.get("start")
        if not st: return True
        gc = self.gare_cantons(st)
        return (len(cur) == 1 and cur[0] in gc) if gc else list(cur) == [st]
    def trajdef(self, name): return next((d for d in self.trajdefs if d["name"] == name), None)
    def seqdef(self, name): return next((d for d in self.seqdefs["seqs"] if d["name"] == name), None)
    def go_trajet(self, n, b):
        """Lance un trajet (definition b) pour la loco n. Retourne un message d'erreur ou None."""
        if n not in self.addr_by_name: return "Loco inconnue."
        if not self.start_ok(b, self.train_blocks(n)): return "La loco n’est pas dans le canton (ou la gare) de départ (%s) du trajet." % b.get("start")
        self.appr.cancel(n)
        vm = b.get("vmax")
        return self.traj.start(n, b["dest"], [v for v in b.get("via", []) if v], float(vm) if vm else None, sens=b.get("sens") or None, sens_arr=b.get("sens_arr") or None, pre=self.clean_pre(b.get("pre")))
    def clean_pre(self, p):
        """Delai avant depart d'un trajet : {"delai": s, "actions": [{"t": s apres le declenchement, "action": nom du catalogue, "mode", "duree"}]}"""
        if not isinstance(p, dict): return None
        def num(x, lo, hi, d=0.0):
            try: return max(lo, min(hi, float(str(x).replace(",", "."))))
            except (TypeError, ValueError): return d
        cat = self.act.d["catalogue"]
        def lst(L):
            out = []
            for a in L or []:
                if isinstance(a, dict) and a.get("action") in cat:
                    out.append({"t": num(a.get("t"), 0, 300), "action": a["action"], "mode": a.get("mode") if a.get("mode") in ("impulsion", "on", "off") else "impulsion", "duree": num(a.get("duree"), 0.2, 30, 2.0)})
            return sorted(out, key=lambda x: x["t"])
        acts = lst(p.get("actions")); fin = lst(p.get("fin"))       # fin : actions a l'arrivee (t = secondes apres l'arret)
        delai = num(p.get("delai"), 0, 300)
        if acts: delai = max(delai, max(x["t"] for x in acts))      # le depart attend au moins la derniere action programmee
        eteindre = p.get("eteindre", True) is not False and any(a["mode"] == "on" for a in acts)
        if not delai and not acts and not fin: return None
        return {"delai": max(delai, 0.0), "actions": acts, "fin": fin, "eteindre": eteindre}
    def _save_seq(self): json.dump(self.seqdefs, open(self.seqpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    def provisoire(self, name):
        """Profil cree dans l'interface et pas encore etalonne (vitesse avant ET arriere) : courbe generique, trop imprecise pour les trajets."""
        p = self.vit.get(name) or {}
        return bool(p.get("provisoire")) and not (p.get("propre_avant") and p.get("propre_arriere"))
    def can_drive(self, train): return train in self.vit and train in self.addr_by_name and not self.provisoire(train)
    def train_blocks(self, train): return list(self.tracker.trains.get(train, {}).get("blocks", []))
    def face(self, train, block): return self.tracker.trains[train]["face"].get(block)
    def occupant(self, block):
        """Occupant logique : train suivi sur le canton, ou dont les wagons s'y trouvent encore."""
        tl = self.tails.get(block) or {}
        return self.tracker.occupant(block) or (tl.get("train") if tl.get("logic") else None)
    def passive(self, tid):
        """Aiguille talonnable (non motorisee : adresse 0, ou identifiant « H... » de l'ancien reseau) : None si elle est pilotee,
        sinon sa position actuelle ("droit" / "devie") = celle imposee par le dernier train qui l'a franchie en talon (ou reglee
        a la main au TCO) ; un train qui l'aborde en pointe la suit. "*" = inconnue : on ne controle pas."""
        if tid.startswith("H"): return "*"
        t = self.tbyid.get(tid)
        if t is None or t.get("addr"): return None
        return self.tstate.get(tid) or t.get("normal") or "droit"

    def _trail(self, tid, pos):
        """Un train a franchi en talon l'aiguille talonnable tid par la branche pos : elle reste dans cette position."""
        if self.tstate.get(tid) == pos: return
        self.tstate[tid] = pos; self.tal[tid] = pos; self._save_tal()
        t = self.tbyid.get(tid) or {}
        self.addlog("%s (talonnable) poussée en position %s par le train" % (t.get("name") or tid, "droite" if pos == "droit" else "déviée")); self.bump()

    def _save_tal(self):
        try: ed._dump(self.tal, os.path.join(BASE, "aiguilles_talonnables.json"))
        except Exception: pass

    def controllable(self, tid): return tid in self.tbyid and not self.passive(tid)
    def lengths(self): return self.mes.lengths(self.dist, self.lman)
    def loco_len(self, train):
        v = next((l.get("length") for l in self.cfg["locos"] if l["name"] == train), None)
        return float(v) if isinstance(v, (int, float)) and 0 < v < 1000 else 25.0
    def train_len(self, train): return self.loco_len(train) + float(self.ltrain.get(train) or 0)
    def trail_len(self, train):
        """Longueur du convoi qui suit le point detecte (la loco) : tout le train en marche avant, la loco seule en refoulement."""
        return self.train_len(train) - self.wagons_ahead(train)
    def wagons_len(self, train): return float(self.ltrain.get(train) or 0)
    def wagons_ahead(self, train):
        """Refoulement : longueur des wagons qui precedent la loco (deja engages quand le detecteur voit la loco), sinon 0.
        Wagons attelés a l'arriere de la loco (defaut) : refoulement en marche arriere ; attelés a l'avant : en marche avant."""
        cur = self.locos.get(self.addr_by_name.get(train))
        if not cur: return 0.0
        devant = self.cwag.get(train) == "avant"
        return self.wagons_len(train) if bool(cur["forward"]) == devant else 0.0

    def stop_for(self, train, mk, kind=None):
        """Point d'arret (distance de la TETE du train depuis l'entree du canton) et debut de ralentissement, selon le type de convoi :
        fret = marqueur 'arret' (bout du canton) ; voyageurs = marqueur 'voy' (attelage loco / 1re voiture) + longueur de la loco ;
        autorail = marqueur 'auto' (centre du train) + demi-longueur du train. Retourne (dstop, ds, type) ou None."""
        kind = kind or self.ttype.get(train, "fret"); ar = mk.get("arret"); ra_ = mk.get("ralenti") or 0
        if kind == "voy" and mk.get("voy") is not None: d = mk["voy"] + self.loco_len(train)
        elif kind == "auto" and mk.get("auto") is not None: d = mk["auto"] + self.train_len(train) / 2.0
        else: d, kind = ar, "fret"
        if d is None: return None
        ds = ra_
        if ar is not None and d != ar: ds = max(0.0, d - (ar - ra_)) if ra_ > 0 else 0.0   # meme longueur de rampe que pour l'arret en bout
        return d, ds, kind

    def marge_queue(self):
        """Marge de securite (cm) ajoutee derriere un train en mouvement apres la liberation d'un canton (reglable, 30 cm par defaut)."""
        try: return max(0.0, min(500.0, float((self.cfg.get("reglages") or {}).get("marge_queue_cm", 30))))
        except (TypeError, ValueError): return 30.0

    def _on_release(self, train, block):
        extra = self.wagons_len(train) - self.wagons_ahead(train)       # marche arriere : les wagons sont DEVANT la loco, rien ne traine derriere
        # queue du train : occupation logique si la longueur est connue (wagons + marge reglable) ; dans tous les cas on memorise
        # le canton pour ignorer les remontees furtives du detecteur causees par les wagons (longueur inconnue : marge + 50 cm)
        m = self.marge_queue()
        self.tails[block] = {"train": train, "cm": (extra + m) if extra > 1 else m + 50.0, "logic": extra > 1, "t": time.time()}

    def _tail_tick(self, now):
        dt = min(now - self._tail_t, 1.0); self._tail_t = now
        for tr, h in self.hx.items():
            if self.moving(tr): h[1] += self.cm_s_now(tr) * dt
        for b in list(self.tails):
            tl = self.tails[b]; tr = tl["train"]
            if tr not in self.tracker.trains or b in self.tracker.trains[tr]["blocks"]: del self.tails[b]; continue
            cur = self.locos.get(self.addr_by_name.get(tr)); p = self.vit.get(tr)
            if cur and cur["speed"] > 0:
                v = vit.cm_s(p, cur["speed"], cur["forward"]) if p else 10.0
                tl["cm"] -= (v or 0.0) * dt
                if tl["cm"] <= 0: del self.tails[b]; continue
            if not tl.get("logic") and time.time() - tl.get("t", 0) > 60: del self.tails[b]; continue
            # train a l'arret : plus de marge fictive. La queue n'occupe le canton precedent que si la longueur du train
            # depasse la distance parcourue par la tete depuis l'entree du canton courant.
            if not (cur and cur["speed"] > 0):
                h = self.hx.get(tr); x = h[1] if h and h[0] in self.tracker.trains[tr]["blocks"] else None
                if x is None or x >= self.trail_len(tr) + 5.0: del self.tails[b]

    def moving(self, train):
        cur = self.locos.get(self.addr_by_name.get(train)); return bool(cur and cur["speed"] > 0)

    # ---- sons et annonces (joues par le navigateur des ecrans dont le haut-parleur est active) ----------------
    def sons_dir(self): return os.path.join(BASE, "sons")
    def sons_fichiers(self):
        d = self.sons_dir()
        return sorted(f for f in os.listdir(d) if re.fullmatch(SON_RE, f)) if os.path.isdir(d) else []
    def annonce_vars(self, train, canton=None):
        """Variables des annonces : {train}, {convoi}, {canton}, {gare}, {destination}, {heure}."""
        tb = self.train_blocks(train) if train in self.tracker.trains else []
        canton = canton or (tb[-1] if tb else "")
        gare_de = lambda c: next((g["name"] for g in self.gares if c in g.get("cantons", [])), "")
        convoi = next((d.get("label") for d in getattr(self.hor, "deps", []) if d.get("loco") == train and d.get("etat") == "parti" and d.get("label")), "") or train
        run = self.traj.runs.get(train); dest = ""
        if run: dest = run.get("gare") or gare_de(run["path"][-1]) or run["path"][-1]
        heure = self.hor.snapshot()["heure"] if self.hor.etat != "arret" else time.strftime("%H:%M")
        return {"train": train or "", "convoi": convoi or "", "canton": canton, "gare": gare_de(canton) or canton, "destination": dest, "heure": heure}
    def annonce(self, train, action, son, canton=None, why=""):
        v = self.annonce_vars(train, canton)
        texte = re.sub(r"\{(\w+)\}", lambda m: str(v.get(m.group(1), m.group(0))), son.get("texte") or "")
        self._audio_n = getattr(self, "_audio_n", 0) + 1
        self.audio = [a for a in getattr(self, "audio", []) if time.time() - a["t"] < 120][-19:] + [
            {"id": self._audio_n, "t": time.time(), "train": train, "action": action, "fichier": son.get("fichier") or "", "texte": texte}]
        self.addlog("%s : 🔊 %s%s%s" % (train, action, " — « %s »" % texte if texte else "", " (%s)" % son["fichier"] if son.get("fichier") else "") + (" " + why if why else ""))

    def dist_in(self, o, b):
        """Distance (cm) parcourue par la tete du train o depuis son entree dans le canton b, ou None si inconnue.
        Si la tete est deja plus loin (b n'est occupe que par la queue), elle a traverse tout b : longueur de b
        + chemin fait au-dela (longueur de b inconnue : chemin fait au-dela seulement, valeur prudente)."""
        h = self.hx.get(o)
        if not h: return None
        if h[0] == b: return h[1]
        tb = self.tracker.trains.get(o, {}).get("blocks") or []
        if b in tb and h[0] in tb: return (self.canton_len(b) or 0.0) + h[1]
        return None
    def _near_turnout(self, o, b, tid):
        """Le train o (autre que le demandeur), dans le canton b, peut-il etre sur l'aiguille tid ?
        - il s'en approche (aiguille a l'extremite vers laquelle il avance) : oui s'il roule ;
        - l'aiguille est derriere lui (extremite d'entree) : oui tant que la queue du train n'a pas fini de la franchir,
          c'est-a-dire tant que la distance parcourue depuis l'entree est inferieure a la longueur du train."""
        ends = self.tend.get(tid, {}).get(b)
        me = self.tracker.moving_end(o, b) if o in self.tracker.trains else None
        if not ends or me is None: return self.moving(o)
        x = self.dist_in(o, b)
        behind = len(ends) > 1 or me not in ends
        ahead = me in ends
        if ahead and self.moving(o): return True
        if behind: return x is None or x < self.trail_len(o) + 10.0
        return False

    def turnout_lock(self, tid, train=None):
        """Raison pour laquelle l'aiguille ne doit pas bouger (train a cheval), ou None."""
        own = []
        for b in self.touch.get(tid, ()):
            tl = self.tails.get(b); occ = self.tracker.occupant(b)
            if tl and not tl.get("logic"): tl = None
            if tl and tl["train"] != train: return "les wagons de %s sont encore sur %s" % (tl["train"], b)
            o = occ or (tl or {}).get("train")
            if o and o == train: own.append(b); continue
            if o and o != train and self._near_turnout(o, b, tid): return "%s est sur l’aiguille (canton %s)" % (o, b)
            if not o and self.bstate.get(b, {}).get("occ") is True and train is not None: return "%s est occupé" % b
        if train is not None and len(own) >= 2: return "%s est à cheval sur l’aiguille" % train
        return None
    def sensor_occupied(self, block): return self.bstate.get(block, {}).get("occ") is True
    def turnout_state(self, tid): return self.tstate.get(tid)
    def set_turnout(self, tid, pos, train=None):
        """True si l'ordre est parti (ou deja envoye recemment), False si l'aiguille est verrouillee."""
        if tid not in self.tbyid: return True
        if time.time() - self._tsent.get(tid, 0) < 2.0: return True
        why = self.turnout_lock(tid, train)
        if why: self.lockwhy = "aiguille %s verrouillée : %s" % (tid, why); return False
        self._tsent[tid] = time.time(); self.tq.put((self.tbyid[tid], pos)); return True
    def set_dir(self, train, avant): self._loco({"addr": self.addr_by_name[train], "forward": avant, "_int": True})
    def anticipation_on(self): return bool(self.inertie.get("anticip", True)) and self.inertie["dec_s"] > 0
    def dec_rate(self): return 100.0 / self.inertie["dec_s"] if self.inertie["dec_s"] > 0 else 0.0
    def kmh_now(self, train):
        g = self.gov.get(train)
        if g: return g["v"]
        cur = self.locos.get(self.addr_by_name.get(train)); p = self.vit.get(train)
        return vit.kmh(p, cur["speed"], cur["forward"]) if cur and p else 0.0
    def cm_s_now(self, train):
        return self.kmh_now(train) / 3.6 * 100.0 / 87.1
    def canton_len(self, block):
        """Longueur du canton (cm) : marqueur d'arret, sinon longueur mesuree (onglet Mesures), sinon None."""
        v = self.block_len(block)
        if v: return v
        m = self.lengths().get(block)
        return float(m["cm"]) if m and m.get("cm") else None
    def vue_ok(self, block): return bool((self.marq.get(block) or {}).get("vue"))
    def block_len(self, block):
        m = self.marq.get(block) or {}
        v = [(m.get(s) or {}).get("arret") for s in ("A", "B")]; v = [x for x in v if x]
        return max(v) if v else None
    def is_zone(self, block): return block in self.tracker.zones
    def no_stop(self, block):
        """Canton ou aucun arret n'est possible : zone sans detection propre, ou canton sans aucun marqueur d'arret (canton de passage)."""
        if self.is_zone(block): return True
        m = self.marq.get(block) or {}
        return not any((m.get(s) or {}).get(k) is not None for s in ("A", "B") for k in ("arret", "voy", "auto"))
    def set_kmh(self, train, kmh):
        if self.inertie["acc_s"] <= 0 and self.inertie["dec_s"] <= 0:
            self._loco({"addr": self.addr_by_name[train], "kmh": kmh, "_int": True}); return
        g = self.gov.get(train)
        if g: g["target"] = float(kmh)
        else:
            p = self.vit.get(train); cur = self.locos.get(self.addr_by_name[train]) or {"speed": 0, "forward": True}
            v = vit.kmh(p, cur["speed"], cur["forward"]) if p else 0.0
            self.gov[train] = {"target": float(kmh), "t": time.time(), "v": v}
    def stop(self, train):
        self.gov.pop(train, None); self._loco({"addr": self.addr_by_name[train], "speed": 0, "_int": True})

    def _gov_tick(self, now):
        for tr in list(self.gov):
            g = self.gov[tr]; ad = self.addr_by_name.get(tr); cur = self.locos.get(ad); p = self.vit.get(tr)
            if tr in self.appr.act or not cur or not p: self.gov.pop(tr, None); continue
            dt = max(0.0, min(now - g["t"], 1.0)); g["t"] = now
            v, tg = g["v"], g["target"]                  # vitesse virtuelle en flottant (les crans sont trop espaces pour suivre une petite pente)
            sec = self.inertie["acc_s"] if tg > v else self.inertie["dec_s"]
            rate = 100.0 / sec if sec > 0 else 0.0
            nv = tg if rate <= 0 else (min(tg, v + rate * dt) if tg > v else max(tg, v - rate * dt))
            if v <= 0 < nv: nv = max(nv, vit.kmh(p, vit.seuil_cran(p, cur["forward"]), cur["forward"]))   # au depart : directement la vitesse minimale de roulage
            g["v"] = nv
            c = vit.cran_pour(p, nv, cur["forward"]) if nv > 0 else 0
            if c != cur["speed"]: self._loco({"addr": ad, "speed": c, "_int": True})
            if abs(nv - tg) < 1e-6: self.gov.pop(tr, None)
    def vmax_loco(self, train):
        """Vitesse maxi (km/h) du convoi : celle de la loco, limitee par celle de ses wagons s'il en a (longueur des wagons > 0)."""
        v = next((l.get("vmax") for l in self.cfg["locos"] if l["name"] == train), None)
        w = self.vwag.get(train) if self.wagons_len(train) > 0 else None
        return min(x for x in (v, w) if x) if (v or w) else None
    def vmax_block(self, block, sens=None):
        """Vitesse maxi (km/h) du canton, dans le sens 'A' (vers l'extremite 1) ou 'B' ; vmax_A / vmax_B sinon la valeur commune 'vmax'."""
        m = self.marq.get(block) or {}
        v = m.get("vmax_" + sens) if sens in ("A", "B") else None
        return v if v else m.get("vmax")
    def marker(self, block, me): return (self.marq.get(block) or {}).get("A" if me == 1 else "B")
    def try_approach(self, train, block): return bool(self._appr_move(train, block))

    def _eta_loop(self):
        while True:
            time.sleep(0.1)
            try:
                with self.lock: self._anti_parasite(time.time())
                self.eta.tick(time.time()); self.fre.tick(time.time()); self.appr.tick(time.time()); self.traj.tick(time.time()); self.automes.tick(time.time()); self._gov_tick(time.time()); self._tail_tick(time.time()); self.seq.tick(time.time()); self.hor.tick(time.time()); self.net.tick(time.time()); self.sig.tick(time.time()); self.act.tick(time.time())
            except Exception as e: self.addlog("Étalonnage : erreur %s" % e)

    # ---- aiguilles ------------------------------------------------------
    def _straight_out(self, t):
        return 0 if t.get("invert") else 1       # droit = sortie 2 par defaut (a valider)

    def _tworker(self):
        while True:
            t, pos = self.tq.get()
            if not t.get("addr"):                        # aiguille talonnable (adresse 0) : position reglee a la main, memorisee
                with self.lock: self.tstate[t["id"]] = pos; self.tal[t["id"]] = pos; self._save_tal(); self.bump()
                continue
            out = self._straight_out(t) if pos == "droit" else 1 - self._straight_out(t)
            self.z.turnout(t["addr"], out, True); time.sleep(0.12)
            self.z.turnout(t["addr"], out, False); time.sleep(0.08)
            with self.lock:
                self.tstate[t["id"]] = pos; self.bump()

    # ---- API ----------------------------------------------------------------
    def snapshot(self):
        with self.lock:
            return {"v": self.version, "app_v": APP_VERSION, "link": self.link, "power": self.power, "estop": self.estop,
                    "q_aig": sorted(self.tracker.trains) if self.ask_unlock and self.tracker.trains else None,
                    "traction": ({"link": self.link_t, "power": self.power_t, "sys": self.sys_t,
                                  "ip": self.cfg["z21"]["traction"]["ip"]} if self.zt is not self.z else None),
                    "sys": self.sysinfo, "locos": {ad: dict(s, kmh=self._kmh(ad, s)) for ad, s in self.locos.items()}, "turnouts": self.tstate,
                    "blocks": self.bstate, "invert": {t["id"]: t.get("invert", False) for t in self.cfg["turnouts"]},
                    "log": list(self.log)[:80],
                    "trains": self.tracker.snapshot(),
                    "mesure": {"active": self.mes.active, "pairs": self.mes.summary(), "obsoletes": len(self.mes.obsolete())},
                    "automes": dict(self.automes.snapshot(), longueurs=self.lengths()),
                    "etalonnage": dict(self.eta.snapshot(), resultats=self._eta_rows()),
                    "propres": {n: sorted(d) for n, d in self.propres.items() if d},
                    "provisoires": [n for n in self.vnew if self.provisoire(n)], "ajoutees": list(self.vnew),
                    "freinage": dict(self.fre.snapshot(), resultats=self._fre_rows()),
                    "approche": self.appr.snapshot(),
                    "trajets": dict(self.traj.snapshot(), defs=self.trajdefs, inertie=self.inertie),
                    "tails": {b: t["train"] for b, t in self.tails.items() if t.get("logic")},
                    "gares": self.gares, "signaux": self.sig.snapshot(), "actions": self.act.snapshot(),
                    "ttype": {l["name"]: self.ttype.get(l["name"], "fret") for l in self.cfg["locos"]},
                    "cwag": {l["name"]: self.cwag.get(l["name"], "arriere") for l in self.cfg["locos"]},
                    "seq": dict(self.seq.snapshot(), defs=self.seqdefs["seqs"], anims=self.seqdefs["anims"]),
                    "horaires": self.hor.snapshot(),
                    "nettoyage": self.net.snapshot(),
                    "audio": [a for a in getattr(self, "audio", []) if time.time() - a["t"] < 60], "sons_fichiers": self.sons_fichiers(),
                    "ltrain": {l["name"]: self.train_len(l["name"]) for l in self.cfg["locos"]}, "lwagons": {l["name"]: self.wagons_len(l["name"]) for l in self.cfg["locos"]}, "vwagons": self.vwag,
                    "frein_connu": {n: {k: v["tau"] for k, v in d.items()} for n, d in self.frein.items() if d},
                    "occ": {b: t for t, d in self.tracker.trains.items() for b in d["blocks"]}}

    def _kmh(self, addr, s):
        p = self.vit.get(self.name_of.get(addr))
        return round(vit.kmh(p, s["speed"], s["forward"])) if p else None

    def static_cfg(self):
        c = self.cfg
        locos = [dict(l, courbe=l["name"] in self.vit, cran0=vit.seuil_cran(self.vit[l["name"]], True) if l["name"] in self.vit else None) for l in c["locos"]]
        return {"locos": locos, "turnouts": c["turnouts"], "blocks": c["blocks"], "z21": c["z21"], "marq": self.marq,
                "reglages": {"marge_queue_cm": self.marge_queue()}, "etalonnage": self._etal_info(),
                "z21_fichier": dict(c["z21"], ip=self._ip_file), "data_files": self._data_files()}

    def tco_data(self):
        return self.tco

    def assign(self, rid, name):
        with self.lock:
            for q in self.tco["cantons"]:
                if name and q["name"] == name: q["name"] = None; q["check"] = 1      # un nom = un seul rectangle
            for q in self.tco["cantons"]:
                if q["id"] == rid: q["name"] = name or None; q["check"] = 0
            json.dump(self.tco, open(self.tcopath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def zero_all(self, why, delay=0.3):
        """Remet a 0 la vitesse memorisee de TOUTES les locos (Z21 de traction) : sans cela la Z21 renvoie
        leur dernier cran au retour du courant et les trains repartent seuls. Locos en mouvement d'abord."""
        self._zero_pending = True
        if delay and time.time() - getattr(self, "_zero_t", 0) < 2: return      # deja demande (bouton puis confirmation de la Z21)
        self._zero_t = time.time()
        def run():
            time.sleep(delay)
            addrs = {l["addr"] for l in self.cfg.get("locos", [])} | set(self.locos)
            moving = [a for a in addrs if (self.locos.get(a) or {}).get("speed")]
            for a in moving + [a for a in addrs if a not in moving]:
                try: self.zt.drive(a, 0, (self.locos.get(a) or {}).get("forward", True))
                except Exception: pass
                time.sleep(0.02)
            self.addlog("Vitesse de toutes les locos remise à 0 (%s)" % why)
        threading.Thread(target=run, daemon=True).start()

    def post(self, path, b):
        if path == "/api/power":
            self.z.power(bool(b["on"]))
            if self.zt is not self.z: self.zt.power(bool(b["on"]))
        elif path == "/api/stop":
            self.zt.stop()                                # traction d'abord : c'est elle qui fait rouler les trains
            if self.zt is not self.z: self.z.stop()
            self.addlog("ARRÊT D’URGENCE envoyé"); self.zero_all("arrêt d’urgence"); self.hor.suspend("arrêt d’urgence"); self.net.stop("arrêté (arrêt d’urgence)", annuler=False); self.eta.abort("arrêt d’urgence"); self.fre.abort("arrêt d’urgence"); self.appr.cancel_all(); self.automes.stop("interrompue (voie coupée ou arrêt d’urgence)"); self.traj.cancel_all(); self.seq.cancel_all(); self.gov.clear()
        elif path == "/api/loco": self._loco(b)
        elif path == "/api/turnout":
            why = self.turnout_lock(b["id"], None) if not b.get("force") else None
            if why: return "Aiguille verrouillée : " + why + "."
            o = self.traj.owner(b["id"])
            if o and not b.get("force"): return "Aiguille verrouillée : elle est réservée pour le trajet en cours de %s." % o
            self.tq.put((self.tbyid[b["id"]], b["pos"]))
        elif path == "/api/turnouts/normal":
            pris = [t["id"] for t in self.cfg["turnouts"] if self.traj.owner(t["id"])]
            for t in self.cfg["turnouts"]:
                if t["id"] not in pris: self.tq.put((t, t["normal"]))
            self.addlog("Toutes les aiguilles en position normale" + (" sauf %s (réservée(s) par un trajet en cours)" % ", ".join(pris) if pris else ""))
        elif path == "/api/tco/assign": self.assign(b["id"], b.get("name"))
        elif path == "/api/reglages":
            try: v = float(str(b.get("marge_queue_cm", "")).replace(",", "."))
            except ValueError: return "Marge : nombre de centimètres attendu."
            if not 0 <= v <= 500: return "Marge : entre 0 et 500 cm."
            with self.lock:
                self.cfg.setdefault("reglages", {})["marge_queue_cm"] = v; self._save_cfg()
                self.addlog("Marge de sécurité derrière les trains : %g cm" % v)
        elif path == "/api/demarrage/aiguilles":
            with self.lock:
                if not self.ask_unlock: return True                  # deja repondu (autre fenetre)
                self.ask_unlock = False
                if b.get("degagees"):
                    for t, d in self.tracker.trains.items():
                        if d["blocks"]: self.hx[t] = [d["blocks"][-1], 1e6]      # queue reputee degagee de l'aiguille d'entree
                    self.addlog("Démarrage : trains déclarés dégagés des aiguilles, aiguilles déverrouillées")
                else: self.addlog("Démarrage : verrouillage de sécurité des aiguilles derrière les trains conservé")
                self.bump()
        elif path == "/api/mesure/del":
            if not self.mes.delete(b.get("pair", "")): return "Mesure introuvable."
            self.addlog("Mesures : paire %s supprimée" % b["pair"].replace(">", " → "))
        elif path == "/api/mesure/purge":
            n = self.mes.purge(); self.addlog("Mesures : %d paire(s) de cantons obsolète(s) supprimée(s)" % n)
        elif path == "/api/reseau/z21": return self.reseau_z21(b)
        elif path == "/api/reseau/etalonnage": return self.reseau_etal(b)
        elif path == "/api/inventaire/save": return self.inventaire_save(b)
        elif path == "/api/import": return self.import_all(b)
        elif path == "/api/editeur/save": return self.editor_save(b)
        elif path == "/api/editeur/liens": return self.editor_links(b)
        elif path == "/api/editeur/fond":
            try: return {"file": ed.save_fond(BASE, b.get("page"), b.get("data"))}
            except ValueError as e: return str(e)
        elif path == "/api/train/assign":
            self.tracker.assign(b["block"], b.get("train"), b.get("face", 2))
            with self.lock: self.bump()
        elif path == "/api/automesure/start":
            return self.automes.start(b.get("train"), b.get("kmh", 40), b.get("passes", 2), b.get("manual"), b.get("sens", "avant"))
        elif path == "/api/automesure/stop": self.automes.stop()
        elif path == "/api/longueur_canton":
            blk = b.get("block"); v = b.get("cm")
            if blk not in self.tracker.links: return "Canton inconnu."
            if v in (None, ""): self.lman.pop(blk, None)
            else:
                try: x = float(v)
                except (TypeError, ValueError): return "Valeur invalide."
                if not 5 <= x <= 2000: return "Longueur invraisemblable (5 à 2000 cm)."
                self.lman[blk] = x
            json.dump(self.lman, open(self.lmpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/mesure/start":
            if self.automes.active: return "La mesure automatique est en cours : arrêtez-la d’abord."
            n = b["train"]; ad = next(l["addr"] for l in self.cfg["locos"] if l["name"] == n)
            self.mes.start(n); self._loco({"addr": ad, "forward": True}); self._loco({"addr": ad, "kmh": float(b.get("kmh", 40))})
            self.addlog("Mesure des distances : %s à %s km/h" % (n, b.get("kmh", 40)))
        elif path == "/api/mesure/stop":
            n = self.mes.active
            if n:
                ad = next(l["addr"] for l in self.cfg["locos"] if l["name"] == n); self._loco({"addr": ad, "speed": 0})
            self.mes.stop(); self.addlog("Mesure arrêtée")
        elif path == "/api/mesure/reset": self.mes.reset()
        elif path == "/api/approche/arm":
            n = b["train"]; p = self.vit.get(n)
            if not p: return "Cette loco n’a pas de courbe de vitesse : l’arrêt au marqueur n’est pas possible."
            if n not in self.tracker.trains: return "Placez d’abord la loco sur un canton (clic droit sur le TCO) pour qu’elle soit suivie."
            self.appr.arm(n, b.get("block")); self.addlog("%s : arrêt armé (%s)" % (n, b.get("block") or "prochain canton"))
        elif path == "/api/marqueur":
            blk, sens = b["block"], b["sens"]
            if blk not in self.bstate or sens not in ("A", "B"): return "Canton ou sens inconnu."
            def num(v):
                v = str(v).strip().replace(",", ".")
                return None if v == "" else float(v)
            ar, ra = num(b.get("arret")), num(b.get("ralenti"))
            if ar is not None and (ar < 0 or (ra is not None and ra > ar)): return "Le début du ralentissement doit être avant l’arrêt (0 ≤ ralenti ≤ arrêt)."
            mq = os.path.join(BASE, "marqueurs.json")
            if os.path.exists(mq) and not os.path.exists(mq + ".bak"): shutil.copy(mq, mq + ".bak")
            m = self.marq.setdefault(blk, {"A": {}, "B": {}, "vmax": None, "flags": [], "note": ""})
            old = dict(m.get(sens) or {})
            old.update({"arret": ar, "ralenti": ra, "rampe": (ar - (ra or 0) - 1) if ar is not None and ra else None})
            if "voy" in b: old["voy"] = num(b.get("voy"))
            if "auto" in b: old["auto"] = num(b.get("auto"))
            m[sens] = old
            json.dump(self.marq, open(mq, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.addlog("Marqueur %s sens %s : arrêt %s cm, ralentissement %s cm" % (blk, sens, ar, ra))
        elif path == "/api/canton_vmax":
            blk = b.get("block")
            if blk not in self.bstate: return "Canton inconnu."
            def nv(x):
                x = str(x if x is not None else "").strip().replace(",", ".")
                if x == "": return None
                v = float(x)
                if not 5 <= v <= 400: raise ValueError
                return v
            try: va, vb = nv(b.get("A")), nv(b.get("B"))
            except ValueError: return "Vitesse invraisemblable (5 à 400 km/h, ou vide = pas de limite)."
            mq = os.path.join(BASE, "marqueurs.json")
            if os.path.exists(mq) and not os.path.exists(mq + ".bak"): shutil.copy(mq, mq + ".bak")
            m = self.marq.setdefault(blk, {"A": {}, "B": {}, "vmax": None, "flags": [], "note": ""})
            m["vue"] = bool(b.get("vue"))
            try: vp = str(b.get("vue_pause", "")).strip().replace(",", ".")
            except Exception: vp = ""
            m["vue_pause"] = max(0.0, min(30.0, float(vp))) if vp else None
            m["vmax_A"], m["vmax_B"] = va, vb
            m["vmax"] = va if va == vb else None          # valeur commune seulement si les deux sens sont identiques
            json.dump(self.marq, open(mq, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.addlog("%s : vitesse maxi sens A %s km/h, sens B %s km/h" % (blk, va or "—", vb or "—"))
        elif path == "/api/trajet/go":
            err = self.go_trajet(b["train"], b)
            if err: return err
        elif path == "/api/gare/save":
            nm = b["name"].strip(); cs = [c for c in b.get("cantons", []) if c in self.bstate]
            if not nm: return "Donnez un nom à la gare."
            if nm in self.bstate: return "Ce nom est déjà celui d’un canton."
            if len(cs) < 2: return "Choisissez au moins 2 cantons pour une gare."
            self.gares = [g for g in self.gares if g["name"] != nm] + [{"name": nm, "cantons": cs}]
            json.dump(self.gares, open(self.gpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.addlog("Gare « %s » : %s" % (nm, ", ".join(cs)))
        elif path == "/api/signal/save":
            err = self.sig.save(b.get("signaux", []))
            if err: return err
            with self.lock: self.bump()
        elif path == "/api/actions/save":
            err = self.act.save(b.get("data", {}))
            if err: return err
            with self.lock: self.bump()
        elif path == "/api/actions/ajout":        # action a libelle libre (trajets) : ajoutee au catalogue, fonction eventuelle pour la loco
            a = str(b.get("action") or "").strip()[:40]; lo = b.get("loco")
            if not a: return "Libellé vide."
            d = {"catalogue": list(self.act.d["catalogue"]), "locos": {k: dict(v) for k, v in self.act.d["locos"].items()}}
            if a not in d["catalogue"]: d["catalogue"].append(a)
            if lo in self.addr_by_name and b.get("fn") not in (None, ""):
                try: f = int(b["fn"])
                except (TypeError, ValueError): return "Numéro de fonction invalide."
                if not 0 <= f <= 28: return "Numéro de fonction entre 0 et 28."
                d["locos"].setdefault(lo, {})[a] = f
            err = self.act.save(d)
            if err: return err
            with self.lock: self.bump()
            return {"action": a, "fn": (self.act.d["locos"].get(lo) or {}).get(a)}
        elif path == "/api/actions/test":
            if b.get("loco") not in self.addr_by_name: return "Loco inconnue."
            if not self.act.fire(b["loco"], b.get("action"), b.get("mode") or "impulsion", float(b.get("duree") or 2), "(test)"):
                return "Ni fonction ni son définis pour cette action sur cette loco."
            with self.lock: self.bump()
        elif path == "/api/sons/test":            # essai d'un son (onglet Actions), avec un train pour les variables
            son = {"fichier": b.get("fichier") or "", "texte": b.get("texte") or ""}
            if not (son["fichier"] or son["texte"]): return "Ni fichier ni texte."
            self.annonce(b.get("loco") or "Train d’essai", b.get("action") or "Essai", son, None, "(test)")
            with self.lock: self.bump()
        elif path == "/api/sons/envoi":
            m = re.match(r"data:[^;,]*;base64,(.*)$", b.get("data") or "", re.S)
            nom = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(str(b.get("nom") or "")))[:60]
            if not m or not re.fullmatch(SON_RE, nom): return "Fichier non reconnu : MP3, WAV, OGG ou M4A."
            raw = base64.b64decode(m.group(1))
            if len(raw) > 20 * 1024 * 1024: return "Fichier trop lourd (20 Mo maximum)."
            os.makedirs(self.sons_dir(), exist_ok=True)
            with open(os.path.join(self.sons_dir(), nom), "wb") as f: f.write(raw)
            self.addlog("Son ajouté : %s (%d ko)" % (nom, len(raw) // 1024))
            with self.lock: self.bump()
            return {"fichier": nom}
        elif path == "/api/sons/supprimer":
            nom = str(b.get("nom") or "")
            if not re.fullmatch(SON_RE, nom) or nom not in self.sons_fichiers(): return "Fichier inconnu."
            os.remove(os.path.join(self.sons_dir(), nom)); self.addlog("Son supprimé : %s" % nom)
            with self.lock: self.bump()
        elif path == "/api/signal/mode":
            err = self.sig.set_mode(b.get("id"), b.get("mode"), b.get("aspect"))
            if err: return err
            with self.lock: self.bump()
        elif path == "/api/signal/test":
            err = self.sig.raw(b.get("id"), b.get("sortie", 0))
            if err: return err
        elif path == "/api/gare/delete":
            self.gares = [g for g in self.gares if g["name"] != b["name"]]
            json.dump(self.gares, open(self.gpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/seq/save":
            d = {"name": b["name"].strip(), "train": b["train"], "steps": b.get("steps", []), "loop": int(b.get("loop", 0)), "dwell": float(b.get("dwell", 3) or 0)}
            if not d["name"]: return "Donnez un nom à la séquence."
            if not d["steps"]: return "Ajoutez au moins une étape."
            self.seqdefs["seqs"] = [x for x in self.seqdefs["seqs"] if x["name"] != d["name"]] + [d]; self._save_seq()
        elif path == "/api/seq/delete":
            self.seq.stop(b["name"]); self.seqdefs["seqs"] = [x for x in self.seqdefs["seqs"] if x["name"] != b["name"]]
            for an in self.seqdefs["anims"]: an["seqs"] = [s for s in an["seqs"] if s != b["name"]]
            self._save_seq()
        elif path == "/api/seq/start":
            sq = next((x for x in self.seqdefs["seqs"] if x["name"] == b["name"]), None)
            if not sq: return "Séquence inconnue."
            err = self.seq.start(sq)
            if err: return err
        elif path == "/api/seq/stop": self.seq.stop(b["name"])
        elif path == "/api/seq/stopall": self.seq.stop_all()
        elif path == "/api/nettoyage/start":
            err = self.net.start(b.get("loco"), b.get("canton") or None, b.get("vitesse"), b.get("un_tour"))
            if err: return err
            with self.lock: self.bump()
        elif path == "/api/nettoyage/stop":
            self.net.stop("arrêté")
            with self.lock: self.bump()
        elif path.startswith("/api/horaires/"):
            H = self.hor; act = path.rsplit("/", 1)[1]
            if act == "save": err = H.save_table(b.get("table") or {}, b.get("old"))
            elif act == "delete": err = H.delete_table(b.get("name"))
            elif act == "reglages": err = H.reglages(b)
            elif act == "start":
                err = H.reglages(b) or H.start(b.get("table"), b.get("heure"))
            elif act == "pause": err = H.pause()
            elif act == "stop": err = H.stop()
            else: err = "Commande inconnue."
            if err: return err
            with self.lock: self.bump()
        elif path == "/api/anim/save":
            d = {"name": b["name"].strip(), "seqs": list(b.get("seqs", []))}
            if not d["name"] or not d["seqs"]: return "Donnez un nom et cochez au moins une séquence."
            self.seqdefs["anims"] = [x for x in self.seqdefs["anims"] if x["name"] != d["name"]] + [d]; self._save_seq()
        elif path == "/api/anim/delete":
            self.seqdefs["anims"] = [x for x in self.seqdefs["anims"] if x["name"] != b["name"]]; self._save_seq()
        elif path == "/api/anim/start":
            an = next((x for x in self.seqdefs["anims"] if x["name"] == b["name"]), None)
            if not an: return "Animation inconnue."
            errs = []
            for sn in an["seqs"]:
                sq = next((x for x in self.seqdefs["seqs"] if x["name"] == sn), None)
                err = self.seq.start(sq) if sq else "séquence « %s » introuvable" % sn
                if err: errs.append(err)
            if errs: return "Animation partiellement lancée : " + " ".join(errs)
        elif path == "/api/inertie":
            num = lambda k: max(0.0, float(str(b.get(k, 0)).replace(",", ".") or 0))
            self.inertie = {"acc_s": num("acc"), "dec_s": num("dec"), "anticip": bool(b.get("anticip", True))}
            json.dump(self.inertie, open(self.inpath, "w"), indent=1)
            self.addlog("Inertie : 0→100 km/h en %.1f s, 100→0 en %.1f s, anticipation %s" % (self.inertie["acc_s"], self.inertie["dec_s"], "oui" if self.inertie["anticip"] else "non"))
        elif path == "/api/type_train":
            n = b["train"]; k = b.get("type")
            if n not in self.addr_by_name or k not in ("fret", "voy", "auto"): return "Type invalide."
            self.ttype[n] = k; json.dump(self.ttype, open(self.tpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.addlog("%s : type de convoi %s" % (n, {"fret": "marchandises / standard", "voy": "voyageurs tractés", "auto": "autorail"}[k]))
        elif path == "/api/cote_wagons":
            n = b["train"]; k = b.get("cote")
            if n not in self.addr_by_name or k not in ("avant", "arriere"): return "Côté invalide."
            if k == "avant": self.cwag[n] = k
            else: self.cwag.pop(n, None)
            ed._dump(self.cwag, self.cwpath)
            self.addlog("%s : wagons attelés %s de la loco (elle les pousse en marche %s)" % (n, "à l’AVANT" if k == "avant" else "à l’arrière", "avant" if k == "avant" else "arrière"))
        elif path == "/api/longueur_train":
            n = b["train"]; cm = float(str(b.get("cm", 0)).replace(",", ".") or 0)
            if n not in self.addr_by_name or cm < 0 or cm > 1500: return "Longueur invalide."
            if cm: self.ltrain[n] = cm
            else: self.ltrain.pop(n, None)
            if "vmax" in b:
                try: vw = float(str(b.get("vmax") or 0).replace(",", "."))
                except ValueError: return "Vitesse des wagons invalide."
                if vw and not 5 <= vw <= 400: return "Vitesse des wagons entre 5 et 400 km/h (vide = pas de limite)."
                if vw: self.vwag[n] = vw
                else: self.vwag.pop(n, None)
                ed._dump(self.vwag, self.vwpath)
            json.dump(self.ltrain, open(self.lpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.addlog("%s : wagons %.0f cm + loco %.0f cm = convoi %.0f cm%s" % (n, self.wagons_len(n), self.loco_len(n), self.train_len(n),
                        " ; vitesse maxi des wagons %g km/h" % self.vwag[n] if self.vwag.get(n) and self.wagons_len(n) > 0 else ""))
        elif path == "/api/trajet/cancel": self.traj.cancel(b["train"])
        elif path == "/api/trajet/save":
            d = {"name": b["name"].strip(), "start": b.get("start") or "", "dest": b["dest"], "via": [v for v in b.get("via", []) if v],
                 "vmax": float(b["vmax"]) if b.get("vmax") else None, "sens": b.get("sens") or ""}
            d["start"] = b.get("start") or ""
            pr = self.clean_pre(b.get("pre"))
            if pr: d["pre"] = pr
            if not d["name"]: return "Donnez un nom au trajet."
            self.trajdefs = [x for x in self.trajdefs if x["name"] != d["name"]] + [d]
            json.dump(self.trajdefs, open(self.trajpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/trajet/delete":
            self.trajdefs = [x for x in self.trajdefs if x["name"] != b["name"]]
            json.dump(self.trajdefs, open(self.trajpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/approche/cancel": self.appr.cancel(b["train"]); self.addlog("%s : arrêt annulé" % b["train"])
        elif path == "/api/freinage/start":
            n = b["train"]; p = self.vit.get(n)
            if self.eta.state not in ("IDLE", "DONE", "ERROR"): return "Un étalonnage de vitesse est en cours."
            if not p or not (p.get("propre_avant") and p.get("propre_arriere")):
                return "Faites d’abord l’étalonnage de la vitesse de cette loco (marche avant et arrière)."
            if b.get("crans"): crans = [int(c) for c in b["crans"]]
            else: crans = [vit.cran_pour(p, float(k), True) for k in b["kmh"]]
            par = {}
            for av in (True, False):
                own = p["propre_" + ("avant" if av else "arriere")]
                creep = min(own["crans"], key=lambda c: abs(own["kmh"][own["crans"].index(c)] - 20.0))
                cc = vit.cran_pour(p, 40.0, av)
                par[av] = {"cm_s": (lambda c, av=av: vit.cm_s(p, c, av)), "cran_of": (lambda v, av=av: vit.cran_pour(p, v * 3.6 * 87.1 / 100.0, av)),
                           "vmin": vit.cm_s(p, vit.seuil_cran(p, av), av), "creep": creep, "v_creep": vit.cm_s(p, creep, av), "cont": (cc, vit.cm_s(p, cc, av))}
            c, cerr = self.circuit()
            if cerr: return cerr
            err = self.fre.start(n, crans, par, int(b.get("passes", 2)), time.time(), c["longueur"] or 0, float(b.get("elan", 100)), circuit=c)
            if err: return err
        elif path == "/api/freinage/stop": self.fre.stop()
        elif path == "/api/freinage/reset":
            n = b["train"]
            for key in (("avant", "arriere") if b.get("dir") in (None, "both") else ("avant" if b["dir"] == "avant" else "arriere",)):
                self.frein.get(n, {}).pop(key, None); self.vit.get(n, {}).pop("frein_" + key, None)
            json.dump(self.frein, open(self.frein_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/etalonnage/start":
            n = b["train"]; p = self.vit.get(n)
            if not p: return "Cette loco n’a pas de courbe de départ (créez-la dans l’onglet Locos)."
            if self.fre.state not in FLIBRE: return "Un étalonnage du freinage est en cours."
            if b.get("crans"): crans = [max(1, min(126, int(c))) for c in b["crans"]]
            else: crans = [vit.cran_pour(p, float(k), True, brut=True) for k in b["kmh"]]
            est = {av: {c: vit.cm_s(p, c, av, brut=True) for c in crans} for av in (True, False)}
            cont = {}
            for av in (True, False):
                cc = max(vit.cran_pour(p, 40.0, av, brut=True), vit.seuil_cran(p, av) + 3)
                cont[av] = (cc, vit.cm_s(p, cc, av, brut=True))
            c, cerr = self.circuit()
            if cerr: return cerr
            err = self.eta.start(n, crans, est[True], est[False], cont, int(b.get("passes", 2)), time.time(), c["longueur"] or 0, float(b.get("elan", 100)), circuit=c)
            if err: return err
        elif path == "/api/loco_def/save":
            err = self._loco_save(b)
            if err: return err
        elif path == "/api/loco_def/delete":
            err = self._loco_delete(b)
            if err: return err
        elif path == "/api/etalonnage/stop": self.eta.stop()
        elif path == "/api/etalonnage/reset":
            n = b["train"]
            for key in (("avant", "arriere") if b.get("dir") in (None, "both") else ("avant" if b["dir"] == "avant" else "arriere",)):
                self.propres.get(n, {}).pop(key, None); self.vit.get(n, {}).pop("propre_" + key, None)
            json.dump(self.propres, open(self.propres_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        elif path == "/api/train/clear":
            self.tracker.clear_train(b["train"])
            for k in [k for k, v in self.tails.items() if v["train"] == b["train"]]: del self.tails[k]
            with self.lock: self.bump()
        elif path == "/api/turnout_invert":
            self.tbyid[b["id"]]["invert"] = bool(b["invert"])
            json.dump(self._cfg_file(), open(self.cfgpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.z.turnout_info(self.tbyid[b["id"]]["addr"])
        else: return False
        return True

    # ---- parc de locos : creation / modification / suppression a chaud ---------
    def _save_cfg(self): json.dump(self._cfg_file(), open(self.cfgpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    def _save_vnew(self):
        clean = {n: {k: v for k, v in p.items() if not k.startswith(("propre_", "frein_"))} for n, p in self.vnew.items()}
        json.dump(clean, open(self.vnew_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    @staticmethod
    def _profil_generique(addr, vmax, longueur, cran_seuil):
        """Courbe de depart lineaire (15 points aux crans 0, 9 ... 126, valeurs negatives = non mesurees). Corrigee ensuite par l'etalonnage."""
        pts = [0.0] + [-round(vmax * i / 14.0, 2) for i in range(1, 15)]
        s = round((cran_seuil - 0.5) * 1000.0 / 126.0, 1)
        return {"addr": addr, "seuil_avant": s, "seuil_arriere": s, "vmax_etalonnage": vmax, "vmax": vmax, "longueur_cm": longueur,
                "avant": list(pts), "arriere": list(pts), "provisoire": True}

    def _loco_save(self, b):
        name = str(b.get("name") or "").strip(); old = b.get("old")
        if not name: return "Donnez un nom à la loco."
        try:
            addr = int(b.get("addr")); vmax = float(b.get("vmax") or 100); length = float(b.get("length") or 20)
            seuil = int(b.get("seuil") or 10)
        except (TypeError, ValueError): return "Adresse, vitesse maximale, longueur ou cran de démarrage invalide."
        if not 1 <= addr <= 9999: return "Adresse DCC invalide (1 à 9999)."
        if not 10 <= vmax <= 400: return "Vitesse maximale invraisemblable (10 à 400 km/h d’échelle)."
        if not 3 <= length <= 150: return "Longueur invraisemblable (3 à 150 cm)."
        if not 1 <= seuil <= 60: return "Premier cran de roulage invraisemblable (1 à 60)."
        fn = {}
        for part in str(b.get("functions") or "").replace("\n", ";").split(";"):
            if "=" in part:
                k, v = part.split("=", 1); k = k.strip().upper().lstrip("F")
                if k.isdigit() and v.strip(): fn[k] = v.strip()
        typ = b.get("type") if b.get("type") in ("Locomotive", "Wagon avec décodeur") else "Locomotive"
        for l in self.cfg["locos"]:
            if l["name"] != old and l["name"] == name: return "Une loco porte déjà ce nom."
            if l["name"] != old and l["addr"] == addr: return "L’adresse %d est déjà utilisée par « %s »." % (addr, l["name"])
        if old and old not in self.addr_by_name: return "Loco à modifier introuvable."
        if old and old != name and (old in self.tracker.trains or old in self.vit):
            return "Le nom d’une loco existante ne peut pas être changé (elle a un historique : position, courbes…). Supprimez-la et recréez-la."
        ent = {"name": name, "addr": addr, "type": typ, "vmax": vmax, "length": length, "functions": fn}
        with self.lock:
            if old:
                i = next(i for i, l in enumerate(self.cfg["locos"]) if l["name"] == old)
                self.cfg["locos"][i] = dict(self.cfg["locos"][i], **ent)
            else: self.cfg["locos"].append(ent)
            self._save_cfg()
            self.name_of = {l["addr"]: l["name"] for l in self.cfg["locos"]}
            self.addr_by_name = {l["name"]: l["addr"] for l in self.cfg["locos"]}
            self._addr_of.clear(); self._addr_of.update({l["name"]: l["addr"] for l in self.cfg["locos"]})
            p = self.vit.get(name)
            if p is None and typ == "Locomotive":                    # nouvelle loco : courbe generique provisoire
                p = self.vnew[name] = self.vit[name] = self._profil_generique(addr, vmax, length, seuil); self._save_vnew()
            elif p is not None:
                p["addr"] = addr; p["vmax"] = vmax; p["longueur_cm"] = length
                if name in self.vnew:
                    s = self._profil_generique(addr, vmax, length, seuil)
                    p["seuil_avant"] = p["seuil_arriere"] = s["seuil_avant"]
                    if not (p.get("propre_avant") or p.get("propre_arriere")):          # pas encore etalonnee : on remet l'echelle a jour
                        p["avant"], p["arriere"] = list(s["avant"]), list(s["arriere"]); p["vmax_etalonnage"] = vmax
                    self._save_vnew()
            self.bump()
        self.addlog("Loco %s : %s (adresse %d)" % (name, "modifiée" if old else "ajoutée", addr))
        return None

    def _loco_delete(self, b):
        name = b.get("name")
        if name not in self.addr_by_name: return "Loco introuvable."
        if name in self.tracker.trains: return "Cette loco est posée sur le réseau : retirez-la d’abord (clic droit sur son canton)."
        if self.addr_by_name[name] in self.locos and self.locos[self.addr_by_name[name]].get("speed"): return "Arrêtez d’abord cette loco."
        with self.lock:
            self.cfg["locos"] = [l for l in self.cfg["locos"] if l["name"] != name]; self._save_cfg()
            self.name_of = {l["addr"]: l["name"] for l in self.cfg["locos"]}
            self.addr_by_name = {l["name"]: l["addr"] for l in self.cfg["locos"]}
            self._addr_of.clear(); self._addr_of.update(self.addr_by_name)
            self.vit.pop(name, None)
            if self.vnew.pop(name, None) is not None: self._save_vnew()
            for d, path in ((self.propres, self.propres_path), (self.frein, self.frein_path)):
                if d.pop(name, None) is not None: json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self.bump()
        self.addlog("Loco %s supprimée du parc" % name)
        return None

    def _loco(self, b):
        a = int(b["addr"])
        if not b.get("_int") and ("speed" in b or "kmh" in b): (self.appr.cancel(self.name_of.get(a)), self.traj.cancel(self.name_of.get(a), stop=False), self.gov.pop(self.name_of.get(a), None))
        if a not in self.sub:
            self.sub.add(a); self.zt.loco_info(a)
        cur = self.locos.setdefault(a, {"speed": 0, "forward": True, "funcs": 0})
        if "kmh" in b:                                   # consigne en vitesse d'echelle (km/h)
            p = self.vit.get(self.name_of.get(a))
            if p:
                cur["speed"] = vit.cran_pour(p, float(b["kmh"]), cur["forward"]); self.zt.drive(a, cur["speed"], cur["forward"])
        if "speed" in b:                                 # jamais de cran entre 1 et le seuil de roulage
            p = self.vit.get(self.name_of.get(a))
            cur["speed"] = vit.cran_valide(p, b["speed"], cur["forward"]) if p else max(0, min(126, int(b["speed"])))
            self.zt.drive(a, cur["speed"], cur["forward"])
        if "forward" in b and bool(b["forward"]) != cur["forward"]:
            cur["speed"], cur["forward"] = 0, bool(b["forward"]); self.zt.drive(a, 0, cur["forward"])
        if "func" in b:
            n = int(b["func"]); on = bool(b["on"])
            cur["funcs"] = (cur["funcs"] | (1 << n)) if on else (cur["funcs"] & ~(1 << n))
            self.zt.func(a, n, on)
        with self.lock: self.bump()


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/state"): return self._json(app.snapshot())
            if self.path == "/api/config": return self._json(app.static_cfg())
            if self.path == "/api/tco": return self._json(app.tco_data())
            if self.path.split("?")[0] == "/api/export":
                body = json.dumps(app.export_all(), ensure_ascii=False, indent=1).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=pilotage_z21_export_%s.json" % time.strftime("%Y%m%d_%H%M"))
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path == "/api/mesures.csv":
                rows = ["Depuis;Vers;Passages;Moyenne (cm);Min (cm);Max (cm);Ecart (%);Reference (cm)"] + \
                       ["%s;%s;%d;%s;%s;%s;%s;%s" % (p["from"], p["to"], p["n"], p["moy"], p["min"], p["max"], p["ecart"], p["ref"] or "") for p in app.mes.summary()]
                body = ("\n".join(rows)).replace(".", ",").encode("utf-8-sig")
                self.send_response(200); self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=distances_cantons.csv")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path == "/api/longueurs_cantons.csv":
                L = app.lengths(); rows = ["Canton;Longueur (cm);Passages;Min (cm);Max (cm);Ecart (%);Source"] + \
                       ["%s;%s;%d;%s;%s;%s;%s" % (k, d["cm"], d["n"], d["min"], d["max"], d["ecart"], d["src"]) for k, d in sorted(L.items())]
                body = ("\n".join(rows)).replace(".", ",").encode("utf-8-sig")
                self.send_response(200); self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=longueurs_cantons.csv")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path.startswith("/sons/"):
                nom = urllib.parse.unquote(self.path[6:].split("?")[0])
                if not re.fullmatch(SON_RE, nom) or nom not in app.sons_fichiers(): return self.send_error(404)
                body = open(os.path.join(app.sons_dir(), nom), "rb").read()
                self.send_response(200); self.send_header("Content-Type", SON_MIME[nom.rsplit(".", 1)[1].lower()])
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path.startswith("/fonds/"):
                p, mime = ed.fond_path(BASE, self.path[7:].split("?")[0])
                if not p: return self.send_error(404)
                body = open(p, "rb").read()
                self.send_response(200); self.send_header("Content-Type", mime); self.send_header("Cache-Control", "max-age=86400")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path.split("?")[0] in ("/tco_dessin.js", "/editeur.js", "/reseau.js"):
                body = open(os.path.join(BASE, "web", self.path.split("?")[0][1:]), "rb").read()
                self.send_response(200); self.send_header("Content-Type", "text/javascript; charset=utf-8"); self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path == "/tco.png":
                if not os.path.exists(os.path.join(BASE, "web", "tco.png")): return self.send_error(404)   # ancien format (TCO sur image)
                body = open(os.path.join(BASE, "web", "tco.png"), "rb").read()
                self.send_response(200); self.send_header("Content-Type", "image/png"); self.send_header("Cache-Control", "max-age=3600")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if self.path.split("?")[0] in ("/", "/index.html"):          # ?vue=... : fenetres detachees
                body = open(os.path.join(BASE, "web", "index.html"), "rb").read()
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            self.send_error(404)

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                ok = app.post(self.path, body)
                if isinstance(ok, str): return self._json({"ok": False, "error": ok})
                self._json({"ok": ok}, 200 if ok else 404)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(BASE, "reseau.json"))
    ap.add_argument("--ip"); ap.add_argument("--web-port", type=int, default=8080)
    ap.add_argument("--sim", action="store_true", help="utilise une Z21 simulée")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if a.sim:
        import sim
        threading.Thread(target=sim.run, daemon=True).start(); time.sleep(0.3); a.ip = "127.0.0.1"
        cf = json.load(open(a.config, encoding="utf-8")); tr = (cf.get("z21") or {}).get("traction") or {}
        if tr.get("actif"):                              # Z21 de traction simulee elle aussi (port 21106)
            threading.Thread(target=sim.run, args=("127.0.0.1", 21106), daemon=True).start(); time.sleep(0.3); a.sim_traction = True
    app = App(a.config, a.ip)
    if getattr(a, "sim_traction", False) and app.zt is not app.z: app.zt.addr = ("127.0.0.1", 21106)
    app.start()
    srv = ThreadingHTTPServer(("0.0.0.0", a.web_port), make_handler(app)); srv.daemon_threads = True
    url = "http://localhost:%d" % a.web_port
    print("Interface : %s   (Z21 : %s)" % (url, app.cfg["z21"]["ip"]))
    if not a.no_browser: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt:
        app.z.stop_client()
        if app.zt is not app.z: app.zt.stop_client()


if __name__ == "__main__":
    main()
