"""Planificateur DSM. Un seul traitement à la fois, chaque fois dans un processus neuf."""
import errno
import fcntl
import importlib.util
import os
from pathlib import Path
import resource
import shlex
import shutil
import signal
import sys
import tempfile
import time

RACINE = Path(__file__).resolve().parents[1]
RESERVE = 64 * 1024  # Kio, marge de prudence choisie pour l'essai
MIO = 1024 * 1024
TRAVAUX = ("stations", "marees", "radar", "arome-pi", "arome")
TRAVAUX_PLANIFIES = ("marees", "arome-pi", "arome")
RAPPORT = None


def noter(texte):
    print(texte, flush=True)
    if RAPPORT:
        print(texte, file=RAPPORT, flush=True)


def memoire(source="/proc/meminfo"):
    with open(source) as f:
        m = {ligne.split(":")[0]: int(ligne.split()[1]) for ligne in f if ":" in ligne}
    # Sur les anciens noyaux, ne pas présenter cette approximation comme MemAvailable.
    libre = m.get("MemAvailable")
    if libre is None:
        libre = max(0, m["MemFree"] + m["Buffers"] + m["Cached"] - m.get("Shmem", 0))
    return m["MemTotal"], libre, m["SwapTotal"] - m["SwapFree"], "MemAvailable" in m


def mesurer(nom, data, tmp, periodique, direct=False):
    """wait4 donne aussi le pic des tâches plus courtes que l'intervalle de sondage."""
    _, depart, swap, precis = memoire()
    lourd = nom == "grib"
    if depart < RESERVE + (160 if lourd else 32) * 1024 or (lourd and not precis):
        noter("[NON LANCÉ] {} · disponible {:.1f} Mio, marge insuffisante ou estimée".format(
            nom, depart / 1024))
        return False
    plafond = min((320 if lourd else 128) * MIO, (depart - RESERVE) * 1024)
    debut = time.monotonic()
    noter("\n{} · disponible au départ {:.1f} Mio".format(nom.upper(), depart / 1024))
    pid = os.fork()
    if pid == 0:
        try:
            # Aucun enfant du processus de calcul. La limite inclut les bibliothèques.
            _, maximum = resource.getrlimit(resource.RLIMIT_AS)
            if maximum != resource.RLIM_INFINITY:
                plafond = min(plafond, maximum)
            resource.setrlimit(resource.RLIMIT_AS, (plafond, plafond))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            import collecte
            ok = collecte.executer(nom, tmp if direct else data, tmp, periodique, noter, direct=direct)
            os._exit(0 if ok else 1)
        except BaseException as exc:
            # Ne jamais recopier dans le rapport un en-tête, une URL ou une clé.
            noter("  Traitement interrompu ({})".format(type(exc).__name__))
            os._exit(1)
    mini, pic_swap, motif = depart, swap, ""
    try:
        while True:
            _, disponible, utilise, _ = memoire()
            mini, pic_swap = min(mini, disponible), max(pic_swap, utilise)
            fini, statut, usage = os.wait4(pid, os.WNOHANG)
            if fini:
                break
            if disponible < RESERVE:
                motif = "réserve de 64 Mio atteinte"
            elif time.monotonic() - debut > (600 if lourd else 200):
                motif = "délai dépassé"
            if motif:
                os.kill(pid, signal.SIGKILL)
                _, statut, usage = os.wait4(pid, 0)
                break
            time.sleep(0.2)
    except BaseException:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
        raise
    if not motif and os.WIFSIGNALED(statut):
        motif = "signal {}".format(os.WTERMSIG(statut))
    ok = statut == 0 and not motif
    noter("[{}] {} · pic RSS {:.1f} Mio · disponible min {:.1f} Mio · "
          "swap max {:.1f} Mio (+{:.1f}) · {:.1f} s{}".format(
              "OK" if ok else "ÉCHEC", nom, usage.ru_maxrss / 1024, mini / 1024,
              pic_swap / 1024, (pic_swap - swap) / 1024, time.monotonic() - debut,
              " · " + motif if motif else ""))
    return ok


def preparer_cles():
    """Un modèle visible dans File Station, sans écraser une configuration existante."""
    prive = RACINE / "cles-meteo.txt"
    ancien = RACINE / ".env"
    if prive.is_symlink() or ancien.is_symlink():
        raise SystemExit("Lien vers un fichier de clés refusé.")
    if prive.exists() and ancien.exists():
        raise SystemExit("Deux fichiers de clés présents. Conserver uniquement cles-meteo.txt ou .env.")
    if ancien.exists():
        prive = ancien
    if prive.exists():
        if not prive.is_file():
            raise SystemExit("Le chemin des clés doit désigner un fichier.")
        noter("Configuration privée conservée · " + prive.name)
    else:
        modele = (RACINE / "nas" / "cles.env.exemple").read_bytes()
        fd = os.open(prive, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as sortie:
            sortie.write(modele)
        noter("Modèle privé créé à côté de ce rapport · " + prive.name)


def compatibilite():
    # Interroger le Python réellement lancé par DSM sans importer les extensions natives.
    try:
        libc = os.confstr("CS_GNU_LIBC_VERSION") or "libc inconnue"
    except (AttributeError, OSError, ValueError):
        libc = "libc inconnue"
    noter("Environnement · {} · {} bits · {} · {:.0f} Mio libres sur le volume privé".format(
        sys.implementation.cache_tag, 64 if sys.maxsize > 2**32 else 32, libc,
        shutil.disk_usage(RACINE).free / MIO))
    noter("Outils Python · " + ", ".join(
        k + (" présent" if importlib.util.find_spec(k) else " absent")
        for k in ("pip", "venv", "ctypes")))


def verifier_ecriture(dossier):
    try:
        with tempfile.NamedTemporaryFile(dir=dossier, prefix=".controle-meteo-"):
            pass
    except PermissionError:
        raise SystemExit("Écriture refusée dans {}. Vérifier les droits du compte de la tâche DSM.".format(dossier))


def preparer_site(site, installer, port_api=None):
    # Liste fermée. Ni le projet, ni les clés, ni le rapport ne sont publiés.
    fichiers = ("app.js", "arome-calcul-point.js", "arome-paquets-worker.js",
                "arome-pi.js", "arpege-wms.js", "favicon.ico", "frise-meteo.css",
                "frise-meteo.js", "fronts-navicap.js", "marees.js", "style.css", "index.html")
    if not site.is_absolute():
        raise SystemExit("Utiliser le chemin absolu du dossier meteo.")
    if site.is_symlink() or (site / "data").is_symlink() or (site / "index.html").is_symlink():
        raise SystemExit("Lien symbolique refusé dans le site.")
    site = site.resolve()
    if site != RACINE / "essai-nas" and (
            site.name != "meteo" or site in RACINE.parents or RACINE in site.parents):
        raise SystemExit("Destination attendue : dossier meteo séparé du projet privé.")
    marque = b'<html lang="fr" data-nas>'
    index = site / "index.html"
    reconnu = False
    if index.is_file():
        with index.open("rb") as f:
            reconnu = marque in f.read(512)
    if not reconnu and (not installer or (site.exists() and any(
            p.name != "@eaDir" for p in site.iterdir()))):
        raise SystemExit("Site non reconnu. Utilisez installer sur un dossier meteo vide.")
    if installer:
        from publication import ecrire
        if not site.parent.is_dir():
            raise SystemExit("Dossier parent introuvable. Vérifier le volume et le chemin de Web Station.")
        for nom in fichiers:
            source = RACINE / "public" / nom
            if source.is_symlink() or not source.is_file() or (site / nom).is_symlink():
                raise SystemExit("Fichier du site absent ou lien refusé · " + nom)
        for chemin in (site, site / "data"):
            if not chemin.exists():
                chemin.mkdir()
                if site != RACINE / "essai-nas":
                    chemin.chmod(0o755)
            verifier_ecriture(chemin)
        for nom in fichiers:
            source = RACINE / "public" / nom
            contenu = source.read_bytes()
            if nom == "index.html":
                contenu = contenu.replace(b'<html lang="fr">', marque, 1)
                if marque not in contenu:
                    raise SystemExit("Structure index.html incompatible.")
                if port_api is not None:
                    if b"<head>" not in contenu:
                        raise SystemExit("En-tête HTML absent.")
                    balise = '<meta name="meteo-api-port" content="{}">'.format(port_api)
                    contenu = contenu.replace(b"<head>", b"<head>\n    " + balise.encode(), 1)
            ecrire(site / nom, contenu)
        noter("Écriture vérifiée · {} fichiers du site installés · dossier data accessible".format(len(fichiers)))
    if not (site / "data").is_dir():
        raise SystemExit("Dossier data absent. Relancez installer.")


def main(args):
    global RAPPORT
    action = args[0] if args else "test"
    if (action not in ("test", "installer", "actualiser", "grib", "direct") or
            len(args) > {"actualiser": 3, "installer": 2}.get(action, 1)):
        raise SystemExit("Usage : /bin/sh nas/lancer.sh test | direct | grib | installer [destination] | actualiser [destination [origine]]")
    if set(RACINE.parts) & {"web", "web_packages", "www"}:
        raise SystemExit("Le projet doit être dans un dossier privé hors du site.")
    os.umask(0o077)
    verrou = os.open(RACINE / ".nas.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Une autre collecte météo est en cours.")
    if action != "actualiser":
        nom = {"test": "rapport-ram.txt", "grib": "rapport-grib.txt", "direct": "rapport-direct.txt",
               "installer": "rapport-installation.txt"}[action]
        fd = os.open(RACINE / nom, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        RAPPORT = os.fdopen(fd, "w", encoding="utf-8")
    try:
        return lancer(action, args)
    except SystemExit as exc:
        noter("[ÉCHEC] " + str(exc))
        return 1
    except OSError as exc:
        # Le rapport reste exploitable même si DSM refuse l'accès à la destination.
        motif = {errno.EACCES: "Accès refusé. Vérifier les permissions du compte de la tâche DSM.",
                 errno.ENOENT: "Chemin introuvable. Vérifier l’extraction et le volume.",
                 errno.ENOSPC: "Espace disque insuffisant.", errno.EROFS: "Volume en lecture seule."}
        noter("[ÉCHEC] " + motif.get(exc.errno, "Erreur système {}".format(exc.errno)))
        return 1
    finally:
        if RAPPORT:
            RAPPORT.close()
            RAPPORT = None
        os.close(verrou)


def lancer(action, args):
    total, dispo, swap, precis = memoire()
    noter("Météo La Rochelle · {} · {} · {} · Python {}".format(
        action, time.strftime("%Y-%m-%d %H:%M:%S %Z"), os.uname().machine, sys.version.split()[0]))
    if os.getenv("RAM_AVANT_KIO", "").isdigit():
        noter("Disponible avant Python : {:.1f} Mio".format(int(os.environ["RAM_AVANT_KIO"]) / 1024))
    noter("RAM système {:.1f} Mio · disponible {:.1f} Mio ({}) · swap utilisé {:.1f} Mio".format(
        total / 1024, dispo / 1024, "MemAvailable" if precis else "estimation", swap / 1024))
    noter("Modules détectés pour essais avancés : " + ", ".join(
        k + (" présent" if importlib.util.find_spec(k) else " absent") for k in ("numpy", "eccodes", "h5py")))
    if action != "actualiser":
        compatibilite()
    if action in ("installer", "direct"):
        preparer_cles()
    if action == "test":
        noter("Essai privé. Archives préparées en amont. Aucun décodage GRIB2 ou HDF5 brut.")
    site = RACINE / "essai-nas"
    travaux = TRAVAUX
    origine = None
    echecs = []
    if action in ("installer", "actualiser"):
        site = Path(args[1] if len(args) > 1 else "/volume1/web/meteo")
        noter("Destination Web Station · " + str(site))
    if action == "direct":
        noter("Essai privé des clés. Aucun recours à Render. Les fichiers de test sont temporaires.")
        travaux = ("stations", "marees")
    elif action == "grib":
        travaux = ("grib",)
    elif action == "actualiser":
        import demande
        preparer_site(site, False)
        origine = args[2] if len(args) == 3 else None
        try:
            if demande.configurer(site, origine, preparer_site, noter):
                travaux = TRAVAUX_PLANIFIES
        except (SystemExit, OSError) as exc:
            noter("[ÉCHEC] Service local · " + (str(exc) if isinstance(exc, SystemExit) else type(exc).__name__))
            echecs.append("service local")
            travaux = TRAVAUX_PLANIFIES
    elif action == "installer":
        import demande
        cfg = demande.configuration(site)
        if cfg:
            origine = cfg["origine"]
            travaux = TRAVAUX_PLANIFIES
        preparer_site(site, True, port_api=cfg["port"] if cfg else None)
    else:
        preparer_site(site, True)
    for nom in travaux:
        with tempfile.TemporaryDirectory(dir=RACINE, prefix=".mesure-") as tmp:
            if not mesurer(nom, site / "data", Path(tmp), action == "actualiser", direct=action == "direct"):
                echecs.append(nom)
        if memoire()[1] < RESERVE:
            noter("Arrêt des étapes suivantes pour préserver la mémoire du NAS.")
            echecs.append("mémoire basse")
            break
    noter("\nDisponible en fin de tâche : {:.1f} Mio · pic RSS du pilote : {:.1f} Mio".format(
        memoire()[1] / 1024, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    if action == "installer" and not echecs:
        commande = "/bin/sh " + shlex.quote(str(RACINE / "nas" / "lancer.sh"))
        noter("\nEssai privé après saisie des clés, à lancer une fois dans DSM")
        noter(commande + " direct")
        noter("Actualisation périodique après validation du site")
        suffixe = " " + shlex.quote(origine) if origine else ""
        noter(commande + " actualiser " + shlex.quote(str(site)) + suffixe + "\n")
    noter("À vérifier : " + ", ".join(echecs) if echecs else "Toutes les étapes ont réussi.")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
