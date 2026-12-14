"""Collecte non interactive, sans dépendance externe pour les tâches ordinaires."""
from datetime import date, datetime, timedelta
import gzip
from http.client import IncompleteRead
import json
import math
import os
from pathlib import Path
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request

from publication import ecrire

RACINE = Path(__file__).resolve().parents[1]
MIO = 1024 * 1024
RENDER = "https://station-meteo-lr.onrender.com/api/"
OBS = "https://public-api.meteofrance.fr/public/DPPaquetObs/v2/paquet/infrahoraire-6m"
GITHUB = "https://raw.githubusercontent.com/alexandreguilloux85/meteo-la-rochelle/"
ARCHIVE = "arome-paquets-cache.json.gz"
STATIONS = ("17300009", "85060002", "85163001")
PORTS = ("la-rochelle-pallice", "les-sables-d-olonne", "pornic")
ZONE = (43.2, 48.3, -5, -0.3)
ZONE_PI = (46.075, 46.300, -1.600, -1.050)


class Invalide(Exception):
    """Uniquement des messages fixes, sans contenu des réponses ni des clés."""


class SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = build_opener(SansRedirection())


def cles():
    # L'ancien fichier .env reste utilisable, sans mélange entre deux jeux de clés.
    candidats = (RACINE / "cles-meteo.txt", RACINE / ".env")
    if any(p.is_symlink() for p in candidats):
        raise Invalide("lien vers un fichier de clés refusé")
    fichiers = [p for p in candidats if p.exists()]
    if not fichiers:
        return {}
    if len(fichiers) > 1:
        raise Invalide("deux fichiers de clés présents, conserver uniquement cles-meteo.txt ou .env")
    path = fichiers[0]
    if not path.is_file() or path.stat().st_size > 65536:
        raise Invalide("fichier de clés incorrect")
    resultat = {}
    for i, ligne in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not ligne.strip() or ligne.lstrip().startswith("#"):
            continue
        nom, sep, valeur = ligne.partition("=")
        nom = nom.strip()
        if not sep or not nom or nom in resultat:
            raise Invalide("ligne incorrecte ou en double dans le fichier de clés (ligne {})".format(i))
        resultat[nom] = valeur.strip().strip("'\"")
    return resultat


def ouvrir(url, entetes=None):
    req = Request(url, headers={"User-Agent": "Meteo-LR-NAS/1", **(entetes or {})})
    return HTTP.open(req, timeout=40)


def lire_json(url, entetes=None):
    with ouvrir(url, entetes) as r:
        contenu = r.read(2 * MIO + 1)
    if len(contenu) > 2 * MIO:
        raise Invalide("réponse JSON trop grande")
    return json.loads(contenu)


def temporaire(exc):
    if isinstance(exc, HTTPError):
        return exc.code in (500, 502, 503, 504) and not (exc.headers or {}).get("Retry-After")
    cause = exc.reason if isinstance(exc, URLError) else exc
    return (isinstance(cause, (ConnectionError, TimeoutError, socket.timeout, IncompleteRead))
            or isinstance(cause, socket.gaierror) and cause.errno == socket.EAI_AGAIN)


def demander_json(service, url, entetes=None, noter=None):
    """Rejouer seulement le GET en échec. Aucun nouvel essai sur refus de clé ou quota."""
    for essai, delai in enumerate((2, 5, 0), 1):
        try:
            return lire_json(url, entetes)
        except (URLError, ConnectionError, TimeoutError, socket.timeout, IncompleteRead) as exc:
            if isinstance(exc, HTTPError):
                exc.close()
            if not delai or not temporaire(exc):
                if noter:
                    noter("  {} · arrêt après {} tentative(s)".format(service, essai))
                raise
            if noter:
                noter("  {} · {} · nouvel essai dans {} s".format(service, detail(exc), delai))
        time.sleep(delai)


def instant(valeur):
    if not isinstance(valeur, str):
        raise Invalide("horodatage manquant ou invalide")
    t = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise Invalide("fuseau horaire manquant")
    return t.timestamp()


def nombre(x):
    return type(x) in (float, int) and math.isfinite(x)


def observations(station, cle, noter=None, forcer=False):
    params = urlencode({"id_station": station, "format": "json"})
    url = (OBS if cle else RENDER + "observations") + "?" + params
    if forcer and not cle:
        url += "&refresh=1"
    entetes = {"apikey": cle} if cle else None
    if forcer and cle:
        entetes["Cache-Control"] = "no-cache"
    donnees = demander_json(station, url, entetes, noter)
    if not isinstance(donnees, list):
        raise Invalide("liste de relevés attendue")
    mesures = {}
    for ligne in donnees:
        d = ligne.get("properties") or ligne
        if str(d.get("geo_id_insee", station)) != station:
            raise Invalide("identifiant de station inattendu")
        if not nombre(d.get("ff")):
            continue
        t = instant(d["validity_time"])
        # Seuls les champs de mesure nécessaires à l'affichage quittent le dossier privé.
        mesures[t] = {k: d[k] if nombre(d.get(k)) else None
                      for k in ("ff", "raf10", "dd", "pmer", "rr_per", "t")}
        mesures[t]["validity_time"] = d["validity_time"]
    if not mesures:
        raise Invalide("aucun relevé exploitable")
    return [mesures[t] for t in sorted(mesures)]


def jour_marees():
    # Sur DSM avec Python 3.8, utiliser le calendrier local du NAS réglé sur Paris.
    # Le paramètre tz des deux appels impose toujours les horaires de Paris.
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        return date.today()
    try:
        return datetime.now(ZoneInfo("Europe/Paris")).date()
    except ZoneInfoNotFoundError:
        return date.today()


def marees(port, secrets, noter=None):
    cle = secrets.get("API_MAREE_KEY")
    if cle:
        jour = jour_marees()
        hier = (jour - timedelta(days=1)).isoformat()

        def appel(chemin, jeton, params):
            query = urlencode({"site": port, "tz": "Europe/Paris", **params})
            reponse = demander_json(port + " · " + chemin, "https://api-maree.fr/" + chemin + "?" + query,
                                    {"Authorization": "Bearer " + jeton}, noter)
            lignes = reponse.get("data") if isinstance(reponse, dict) else None
            if not isinstance(lignes, list) or not all(isinstance(p, dict) for p in lignes):
                raise Invalide("format de réponse inattendu pour " + chemin)
            return lignes

        hauteurs = appel("water-levels", cle, {"from": hier + "T00:00", "step": 10,
                         "to": (jour + timedelta(days=2)).isoformat() + "T00:00"})
        jours = appel("tide-extrema", secrets.get("API_MAREE_EXTREMA_KEY") or cle,
                      {"from": hier, "to": (jour + timedelta(days=1)).isoformat()})
        extrema = []
        for j in jours:
            if not isinstance(j.get("date"), str) or not isinstance(j.get("extrema"), list):
                raise Invalide("jour ou horaires manquants dans tide-extrema")
            for e in j["extrema"]:
                if not isinstance(e, dict):
                    raise Invalide("événement invalide dans tide-extrema")
                extrema.append(dict(e, date=j["date"]))
    else:
        d = demander_json(port, RENDER + "marees?port=" + port, noter=noter)
        hauteurs, extrema = d["hauteurs"], d["extrema"]
    par_date = {instant(p["time"]): {"time": p["time"], "height": p["height"]}
                for p in hauteurs if nombre(p.get("height"))}
    if len(par_date) < 2 or not min(par_date) <= time.time() <= max(par_date):
        raise Invalide("hauteurs de marée incomplètes ou périmées")
    evenements = []
    for e in extrema:
        if e.get("type") not in ("PM", "BM") or not nombre(e.get("height")):
            continue
        datetime.strptime(e["date"] + " " + e["time"], "%Y-%m-%d %H:%M")
        evenement = {k: e[k] for k in ("date", "time", "type", "height")}
        if nombre(e.get("coef")):
            evenement["coef"] = e["coef"]
        evenements.append(evenement)
    if cle and not evenements:
        raise Invalide("aucun horaire exploitable dans tide-extrema")
    return {"hauteurs": [par_date[t] for t in sorted(par_date)], "extrema": evenements}


def radar(noter=None, forcer=False):
    url = RENDER + "radar/metadata" + ("?refresh=1" if forcer else "")
    d = demander_json("radar", url, noter=noter)
    if (d["tile_size"], d["zoom_min"], d["zoom_max"]) != (256, 4, 9):
        raise Invalide("format de tuiles incompatible")
    instant(d["date"])
    return {k: d[k] for k in ("date", "tile_size", "zoom_min", "zoom_max")}


def verifier_modele(meta, zone, source):
    if (meta["source"] != source or
            tuple(meta["zone"][k] for k in ("latMin", "latMax", "lonMin", "lonMax")) != zone or
            instant(meta["modele"]) > time.time() + 300):
        raise Invalide("source, zone ou date du modèle incompatible")


def verifier_vent(p, seconde, zone):
    if p["seconde"] != seconde:
        raise Invalide("échéances incomplètes ou désordonnées")
    for nom in ("U", "V", "RAFALE"):
        g, valeurs = p[nom]["grille"], p[nom]["valeurs"]
        ni, nj = g["Ni"], g["Nj"]
        dx, dy = g["resolution_longitude"], g["resolution_latitude"]
        x, y = g["longitude_depart"], g["latitude_depart"]
        if not (isinstance(ni, int) and isinstance(nj, int) and min(ni, nj) >= 2 and
                0 < dx and 0 < dy and y >= zone[1] and x <= zone[2] and
                x + (ni - 1) * dx >= zone[3] and y - (nj - 1) * dy <= zone[0] and
                len(valeurs) == ni * nj and all(map(math.isfinite, valeurs))):
            raise Invalide("grille de vent incompatible")


def prevision_immediate(url):
    with ouvrir(url) as r:
        brut = r.read(MIO // 2 + 1)
    if len(brut) > MIO // 2:
        raise Invalide("archive PI trop grande")
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(brut)) as gz:
        contenu = gz.read(MIO + 1)
    if len(contenu) > MIO:
        raise Invalide("PI décompressé trop grand")
    d = json.loads(contenu)
    verifier_modele(d, ZONE_PI, "Render production")
    if len(d["previsions"]) != 24 or instant(d["modele"]) + 21600 <= time.time():
        raise Invalide("cycle PI incomplet ou expiré")
    for i, p in enumerate(d["previsions"], 1):
        verifier_vent(p, i * 900, ZONE_PI)
    return d


def entete_arome(donnees):
    # Le format du dépôt (arome-cache-stream.js) met le tableau des 51 heures en dernier.
    entete, marque, suite = donnees.partition('"previsions":[')
    if not marque or not entete.endswith(","):
        raise Invalide("en-tête de l’archive AROME inconnu")
    return json.loads(entete[:-1] + "}"), suite


def verifier_archive(path):
    # Ne jamais matérialiser les ~6 millions de nombres Python d'un cycle entier.
    decodeur = json.JSONDecoder()
    with gzip.open(path, "rb") as flux:
        meta, reste = entete_arome(flux.read(65536).decode("utf-8"))
        verifier_modele(meta, ZONE, "AROME 0.025 SP1 GRIB2 ecCodes - Render production")
        for h in range(1, 52):
            if len(reste) < MIO:
                reste += flux.read(MIO).decode("utf-8")
            if h > 1:
                if not reste.startswith(","):
                    raise Invalide("échéance manquante")
                reste = reste[1:]
            try:
                p, fin = decodeur.raw_decode(reste)
            except json.JSONDecodeError:
                reste += flux.read(MIO).decode("utf-8")
                p, fin = decodeur.raw_decode(reste)
            verifier_vent(p, h * 3600, ZONE)
            del p
            reste = reste[fin:]
            if flux.tell() > 45 * MIO:
                raise Invalide("archive décompressée trop grande")
        if reste + flux.read(3).decode("utf-8") != "]}" or flux.tell() > 45 * MIO:
            raise Invalide("fin d’archive invalide")
        return meta["modele"], flux.tell()


def archive(dest, temp, noter, periodique):
    url = GITHUB + "arome-paquets-data/" + ARCHIVE
    # L'essai relit toujours les 51 échéances. Lors des contrôles périodiques,
    # utiliser l'ETag du fichier correspondant pour éviter de rapatrier le même gzip.
    etat = RACINE / ".nas-arome.json"
    entetes = {}
    if periodique and dest.is_file() and etat.is_file():
        try:
            saved = json.loads(etat.read_bytes())
            if saved["fichier"] == str(dest.resolve()) and saved["mtime"] == dest.stat().st_mtime_ns:
                entetes["If-None-Match"] = saved["etag"]
        except (ValueError, KeyError, TypeError):
            pass
    try:
        reponse = ouvrir(url, entetes)
    except HTTPError as exc:
        if exc.code != 304 or not entetes:
            raise
        exc.close()
        noter("  Archive GitHub inchangée · aucun transfert de grille")
        # La dernière vérification est mémorisée séparément de la date HTTP du gzip.
        os.utime(etat, None)
        return
    with reponse as r, temp.open("wb") as sortie:
        etag = r.headers.get("ETag")
        while True:
            bloc = r.read(65536)
            if not bloc:
                break
            if sortie.tell() + len(bloc) > 16 * MIO:
                raise Invalide("archive compressée trop grande")
            sortie.write(bloc)
    modele, taille = verifier_archive(temp)
    if dest.exists():
        with gzip.open(dest, "rb") as f:
            precedent, _ = entete_arome(f.read(65536).decode("utf-8"))
        if instant(modele) < instant(precedent["modele"]):
            raise Invalide("cycle plus ancien que la copie locale")
    ecrire(dest, temp)
    if etag and dest.parent.parent != RACINE / "essai-nas":
        suivi = {"fichier": str(dest.resolve()), "mtime": dest.stat().st_mtime_ns, "etag": etag}
        ecrire(etat, json.dumps(suivi).encode(), mode=0o600)
    noter("  GitHub · 51 échéances · {} · {:.1f} Mio gzip / {:.1f} Mio lus".format(
        modele, temp.stat().st_size / MIO, taille / MIO))


def essai_grib(temp, secrets, noter):
    # Un seul paquet brut H+1 à H+6, jamais publié. Même décodeur que sur Render.
    import contextlib
    import importlib.util
    import runpy
    import shutil
    import urllib.request
    if not all(importlib.util.find_spec(m) for m in ("numpy", "eccodes")):
        raise Invalide("NumPy et ecCodes nécessaires pour cet essai facultatif")
    if not secrets.get("METEO_AROME_PAQUETS_API_KEY"):
        raise Invalide("clé METEO_AROME_PAQUETS_API_KEY absente du fichier privé")
    if shutil.disk_usage(temp).free < 256 * MIO:
        raise Invalide("moins de 256 Mio disponibles sur le disque")
    os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                      AROME_OUTPUT=str(temp), AROME_HEURE_DEBUT="1", AROME_HEURE_FIN="6",
                      AROME_BBOX="43.2,48.3,-5,-0.3", METEO_AROME_PAQUETS_API_KEY=secrets["METEO_AROME_PAQUETS_API_KEY"])
    for k in ("AROME_GRIB_LOCAL", "METEO_AROME_PAQUETS_APPLICATION_ID", "METEO_AROME_PAQUETS_TOKEN"):
        os.environ.pop(k, None)
    urllib.request.install_opener(HTTP)
    with open(os.devnull, "w") as nul, contextlib.redirect_stdout(nul), contextlib.redirect_stderr(nul):
        runpy.run_path(str(RACINE / ".github/scripts/arome_paquets_test.py"), run_name="__main__")
    taille = (temp / "arome-cache-paquets-test.json").stat().st_size
    noter("  Décodage GRIB2 local · un paquet H+1 à H+6 · {:.1f} Mio de JSON temporaire".format(taille / MIO))


def detail(exc):
    if isinstance(exc, Invalide):
        return str(exc)
    if isinstance(exc, HTTPError):
        return "HTTP " + str(exc.code)
    if isinstance(getattr(exc, "reason", exc), ConnectionRefusedError):
        return "connexion refusée"
    if isinstance(exc, URLError):
        return "réseau ou TLS ({})".format(type(exc.reason).__name__)
    if isinstance(exc, MemoryError):
        return "mémoire ou limite d’espace virtuel atteinte"
    # Localiser les erreurs Python sans imprimer leur contenu, les clés ou les URL.
    trace = exc.__traceback__
    lieu = ""
    while trace:
        if trace.tb_frame.f_code.co_filename == __file__:
            lieu = " · collecte.py ligne {}".format(trace.tb_lineno)
        trace = trace.tb_next
    return type(exc).__name__ + lieu


def date_paquet(nom, donnees):
    if nom == "stations":
        return instant(donnees[-1]["validity_time"])
    return instant(donnees["modele" if nom == "arome-pi" else "date"])


def executer(nom, data, tmp, periodique, noter, direct=False):
    try:
        secrets = cles() if nom in ("stations", "marees", "grib") else {}
        if direct:
            requise = {"stations": "METEO_API_KEY", "marees": "API_MAREE_KEY"}[nom]
            if not secrets.get(requise):
                raise Invalide(requise + " absente · aucune requête envoyée pour cette étape")
            if nom == "marees":
                noter("  Heure de Paris demandée à l’API · time.tzset {} (non requis)".format(
                    "présent" if hasattr(time, "tzset") else "absent"))
        if nom == "grib":
            essai_grib(tmp, secrets, noter)
            return True
    except Exception as exc:
        noter("  " + detail(exc))
        return False

    stations = secrets.get("METEO_API_KEY")
    lots = {
        "stations": [(f"observations-{s}.json", 6, "Météo-France" if stations else "Render",
                      lambda s=s: observations(s, stations, noter)) for s in STATIONS],
        "marees": [(f"marees-{p}.json", 720, "api-maree.fr" if secrets.get("API_MAREE_KEY") else "Render",
                    lambda p=p: marees(p, secrets, noter)) for p in PORTS],
        "radar": [("radar.json", 10, "Render · métadonnées", lambda: radar(noter))],
        "arome-pi": [("arome-pi.json", 60, "Render · 24 échéances",
                      lambda: prevision_immediate(RENDER + "arome/pi/cache"))],
        "arome": [(ARCHIVE, 6 * 60, "GitHub", None)]
    }
    ok = True
    for fichier, minutes, source, charger in lots[nom]:
        dest = data / fichier
        try:
            if dest.is_symlink():
                raise Invalide("lien symbolique interdit")
            if periodique and dest.exists():
                dernier = dest.stat().st_mtime
                etat = RACINE / ".nas-arome.json"
                if fichier == ARCHIVE and etat.is_file():
                    dernier = max(dernier, etat.stat().st_mtime)
                maintenant = time.time()
                if nom in ("arome", "arome-pi"):
                    # DSM planifie à la minute. Les secondes de décodage de l'archive
                    # ne doivent pas faire manquer le passage de 13 h après celui de 7 h.
                    prochain = (dernier // 60 + minutes) * 60
                    if dernier <= maintenant < prochain:
                        noter("  {} · déjà à jour · prochain contrôle à partir du {}".format(
                            fichier, time.strftime("%d/%m à %H:%M", time.localtime(prochain))))
                        continue
                elif 0 <= maintenant - dernier < minutes * 60 - 10:
                    noter("  " + fichier + " · déjà à jour")
                    continue
            if fichier == ARCHIVE:
                archive(dest, tmp / fichier, noter, periodique)
                continue
            try:
                donnees = charger()
            except (HTTPError, URLError, TimeoutError, Invalide) as exc:
                if nom != "arome-pi":
                    raise
                noter("  PI Render indisponible ({}) · essai de la sauvegarde".format(detail(exc)))
                source = "GitHub · 24 échéances"
                donnees = prevision_immediate(GITHUB + "arome-pi-production-data/arome-pi-cache.json.gz")
            if dest.exists() and nom in ("stations", "arome-pi", "radar"):
                ancien = json.loads(dest.read_bytes())
                if date_paquet(nom, donnees) < date_paquet(nom, ancien):
                    raise Invalide("données plus anciennes que la copie locale")
            contenu = json.dumps(donnees, allow_nan=False, separators=(",", ":")).encode()
            ecrire(dest, contenu)
            noter("  {} · {} · {:.1f} Kio".format(fichier, source, len(contenu) / 1024))
        except Exception as exc:
            ok = False
            noter("  {} · {} · échec ({})".format(fichier, source, detail(exc)))
            if source in ("Météo-France", "api-maree.fr") and isinstance(exc, HTTPError) and exc.code in (401, 403, 429):
                noter("  " + ("Quota ou fréquence de requêtes à vérifier." if exc.code == 429 else
                              "Accès refusé par le service. Vérifier la clé et les droits associés."))
                break
    return ok
