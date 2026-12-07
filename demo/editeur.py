"""Editeur de TCO : enregistrement du dessin (tco.json) et des cantons / aiguilles de reseau.json,
fonds d'image par page, renommage des cantons dans les fichiers de donnees, sauvegardes horodatees."""
import base64, json, os, re, shutil, time

DIRS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
DET_KINDS = ("none", "loconet", "rbus", "can")
# fichiers de donnees ou un nom de canton peut apparaitre (cle ou valeur exacte)
RENAME_FILES = ("marqueurs.json", "gares.json", "trains.json", "distances.json", "trajets.json", "sequences.json",
                "signaux.json", "actions.json", "longueurs_manuelles.json", "longueurs.json")
NEED_RESTART = ("signaux.json", "actions.json", "longueurs.json")


def _dump(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def backup(base, files):
    """Copie les fichiers dans sauvegardes/AAAAMMJJ_HHMMSS/ ; retourne le dossier."""
    d = os.path.join(base, "sauvegardes", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(d, exist_ok=True)
    for f in files:
        p = os.path.join(base, f)
        if os.path.exists(p): shutil.copy2(p, d)
    return d


def _rename_obj(o, ren):
    if isinstance(o, str): return ren.get(o, o)
    if isinstance(o, list): return [_rename_obj(x, ren) for x in o]
    if isinstance(o, dict): return {ren.get(k, k): _rename_obj(v, ren) for k, v in o.items()}
    return o


def rename_in_files(base, ren):
    """Remplace les noms de cantons (exacts) dans les fichiers de donnees. Retourne la liste des fichiers modifies."""
    done = []
    for f in RENAME_FILES:
        p = os.path.join(base, f)
        if not os.path.exists(p): continue
        try: o = json.load(open(p, encoding="utf-8"))
        except Exception: continue
        n = _rename_obj(o, ren)
        if n != o: _dump(n, p); done.append(f)
    return done


def _int(v, what, lo=0, hi=100000):
    try: v = int(v)
    except (TypeError, ValueError): raise ValueError("%s : nombre entier attendu" % what)
    if not lo <= v <= hi: raise ValueError("%s : valeur hors limites (%d à %d)" % (what, lo, hi))
    return v


def clean_det(d, who):
    d = d or {}
    k = d.get("kind") or "none"
    if k not in DET_KINDS: raise ValueError("%s : type de détecteur inconnu" % who)
    if k == "none": return {"kind": "none"}
    if k == "loconet": return {"kind": "loconet", "sensor": _int(d.get("sensor"), who + " : n° de capteur LocoNet", 1, 4096)}
    return {"kind": k, "module": _int(d.get("module"), who + " : module", 0, 255), "port": _int(d.get("port"), who + " : entrée", 0, 64)}


def det_key(d):
    if d["kind"] == "loconet": return ("LocoNet", d["sensor"])
    if d["kind"] in ("rbus", "can"): return (d["kind"], d["module"], d["port"])
    return None


def det_txt(d):
    if d["kind"] == "loconet": return "LocoNet n°%d" % d["sensor"]
    if d["kind"] == "rbus": return "R-Bus module %d entrée %d" % (d["module"], d["port"])
    if d["kind"] == "can": return "CAN module %d entrée %d" % (d["module"], d["port"])
    return "aucun"


def validate(tco, blocks, turnouts):
    """Controle et nettoie ce qu'envoie l'editeur. Leve ValueError (message pour l'utilisateur).
    Retourne (tco, blocks, turnouts, avertissements)."""
    warn = []
    pages = tco.get("pages") or []
    if not pages: raise ValueError("Le TCO doit avoir au moins une page.")
    pids = [p.get("id") for p in pages]
    if len(set(pids)) != len(pids) or not all(pids): raise ValueError("Identifiants de pages invalides.")
    for p in pages:
        p["cols"] = _int(p.get("cols"), "Page %s : colonnes" % p.get("name"), 10, 600)
        p["rows"] = _int(p.get("rows"), "Page %s : lignes" % p.get("name"), 5, 400)
    # ---- cantons (reseau.json) ----
    bl, names = [], set()
    for b in blocks:
        n = (b.get("name") or "").strip()
        if not n: raise ValueError("Un canton n’a pas de nom.")
        if n in names: raise ValueError("Nom de canton en double : « %s »." % n)
        names.add(n)
        vm = b.get("vmax")
        vm = None if vm in (None, "", 0) else _int(vm, n + " : vitesse max", 1, 400)
        bl.append({"name": n, "vmax": vm, "det": clean_det(b.get("det"), n), "zone": bool(b.get("zone"))})
    seen = {}
    for b in bl:
        k = det_key(b["det"])
        if k is None: warn.append("%s : pas de détecteur" % b["name"]); continue
        if k in seen: warn.append("Détecteur %s utilisé par « %s » et « %s »" % (det_txt(b["det"]), seen[k], b["name"]))
        else: seen[k] = b["name"]
    # ---- aiguilles (reseau.json) ----
    tl, ids, addrs = [], set(), {}
    for t in turnouts:
        i = (t.get("id") or "").strip()
        if not i or i in ids: raise ValueError("Identifiant d’aiguille vide ou en double : « %s »." % i)
        ids.add(i)
        a = _int(t.get("addr") or 0, (t.get("name") or i) + " : adresse", 0, 2048)
        nt = {"id": i, "name": (t.get("name") or i).strip(), "addr": a, "geometry": t.get("geometry") or "simple",
              "normal": "devie" if t.get("normal") == "devie" else "droit", "invert": bool(t.get("invert")),
              "row": t.get("row"), "col": t.get("col")}
        tl.append(nt)
        if a and a in addrs: warn.append("Adresse %d utilisée par « %s » et « %s »" % (a, addrs[a], nt["name"]))
        elif a: addrs[a] = nt["name"]
    # ---- dessin ----
    used = set()
    for q in tco.get("cantons", []):
        if q.get("p") not in pids: raise ValueError("Canton %s sur une page inconnue." % q.get("id"))
        if q.get("o") not in ("h", "v", "dd", "dm"): raise ValueError("Canton %s : orientation invalide." % q.get("id"))
        q["len"] = _int(q.get("len"), "Canton %s : longueur" % q.get("id"), 1, 600)
        if q.get("name") and q["name"] not in names: raise ValueError("Le dessin fait référence au canton inconnu « %s »." % q["name"])
        if q.get("name"):
            if q["name"] in used: raise ValueError("Le canton « %s » est dessiné deux fois." % q["name"])
            used.add(q["name"])
    for n in sorted(names - used): warn.append("%s : défini mais pas dessiné" % n)
    for t in tco.get("turnouts", []):
        if t.get("id") not in ids: raise ValueError("Aiguille dessinée inconnue : %s." % t.get("id"))
        for k in ("stem", "straight", "diverge"):
            if t.get(k) not in DIRS: raise ValueError("Aiguille %s : direction invalide." % t.get("id"))
    for j in tco.get("tjd", []):
        if len(j.get("ports") or []) != 4 or any(d not in DIRS for d in j["ports"]): raise ValueError("TJD %s : directions invalides." % j.get("id"))
        for k in ("t1", "t2"):
            if j.get(k) and j[k] not in ids: raise ValueError("TJD %s : aiguille %s inconnue." % (j.get("id"), j[k]))
        if not j.get("t1"): raise ValueError("TJD %s : aucune adresse." % j.get("id"))
    for tr in tco.get("tracks", []):
        d = tr.get("d") or []
        if len(d) not in (2, 4) or any(x not in DIRS for x in d): raise ValueError("Voie mal formée en ligne %s colonne %s." % (tr.get("r"), tr.get("c")))
    lab = {}
    for r in tco.get("renvois", []):
        lab.setdefault((r.get("label") or "").strip(), []).append(r)
    for k, L in lab.items():
        if not k: warn.append("Un renvoi n’a pas d’étiquette")
        elif len(L) == 1: warn.append("Renvoi « %s » : pas de renvoi jumeau" % k)
        elif len(L) > 2: warn.append("Renvoi « %s » : plus de deux renvois portent cette étiquette" % k)
    g = tco.setdefault("grid", {}); g["x0"] = 0; g["y0"] = 0          # le dessin de l'editeur part du coin de la page
    g["s"] = _int(g.get("s") or 20, "Taille de case", 10, 60)
    tco["version"] = 2
    p0 = pages[0]
    tco["image"] = {"w": p0["cols"] * tco["grid"]["s"], "h": p0["rows"] * tco["grid"]["s"]}
    tco.setdefault("links", {})
    return tco, bl, tl, warn


def save_fond(base, page, data):
    """Enregistre l'image de fond d'une page (data URL). Retourne le nom du fichier."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", page or ""): raise ValueError("Page invalide.")
    m = re.match(r"data:image/(png|jpe?g|webp|gif);base64,(.*)$", data or "", re.S)
    if not m: raise ValueError("Format d’image non reconnu (PNG, JPEG, WEBP ou GIF).")
    ext = {"jpeg": "jpg"}.get(m.group(1), m.group(1))
    raw = base64.b64decode(m.group(2))
    if len(raw) > 25 * 1024 * 1024: raise ValueError("Image trop lourde (25 Mo maximum).")
    d = os.path.join(base, "web", "fonds"); os.makedirs(d, exist_ok=True)
    name = "%s_%d.%s" % (page, int(time.time()), ext)
    with open(os.path.join(d, name), "wb") as f: f.write(raw)
    return name


MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


def fond_path(base, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.(png|jpg|webp|gif)", name or ""): return None, None
    p = os.path.join(base, "web", "fonds", name)
    return (p, MIME[name.rsplit(".", 1)[1]]) if os.path.exists(p) else (None, None)
