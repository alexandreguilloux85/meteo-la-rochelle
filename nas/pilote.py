"""Planificateur DSM. Un seul traitement à la fois, chaque fois dans un processus neuf."""
import fcntl
import importlib.util
import os
from pathlib import Path
import resource
import signal
import sys
import tempfile
import time

RACINE = Path(__file__).resolve().parents[1]
RESERVE = 64 * 1024  # Kio, marge de prudence choisie pour l'essai
MIO = 1024 * 1024
TRAVAUX = ("stations", "marees", "radar", "arome-pi", "arome")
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


def mesurer(nom, data, tmp, periodique):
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
            ok = collecte.executer(nom, data, tmp, periodique, noter)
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


def preparer_site(site, installer):
    # Liste fermée. Ni le projet, ni les clés, ni le rapport ne sont publiés.
    fichiers = ("app.js", "arome-calcul-point.js", "arome-paquets-worker.js",
                "arome-pi.js", "arpege-wms.js", "favicon.ico", "frise-meteo.css",
                "frise-meteo.js", "fronts-navicap.js", "marees.js", "style.css", "index.html")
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
        for chemin in (site, site / "data"):
            if not chemin.exists():
                chemin.mkdir()
                if site != RACINE / "essai-nas":
                    chemin.chmod(0o755)
        for nom in fichiers:
            source = RACINE / "public" / nom
            contenu = source.read_bytes()
            if nom == "index.html":
                contenu = contenu.replace(b'<html lang="fr">', marque, 1)
                if marque not in contenu:
                    raise SystemExit("Structure index.html incompatible.")
            ecrire(site / nom, contenu)
    if not (site / "data").is_dir():
        raise SystemExit("Dossier data absent. Relancez installer.")


def main(args):
    global RAPPORT
    action = args[0] if args else "test"
    if (action not in ("test", "installer", "actualiser", "grib") or
            len(args) > (2 if action in ("installer", "actualiser") else 1)):
        raise SystemExit("Usage : /bin/sh nas/lancer.sh test | grib | installer [destination] | actualiser [destination]")
    if set(RACINE.parts) & {"web", "web_packages", "www"}:
        raise SystemExit("Le projet doit être dans un dossier privé hors du site.")
    os.umask(0o077)
    verrou = os.open(RACINE / ".nas.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Une autre collecte météo est en cours.")
    if action != "actualiser":
        nom = {"test": "rapport-ram.txt", "grib": "rapport-grib.txt",
               "installer": "rapport-installation.txt"}[action]
        fd = os.open(RACINE / nom, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        RAPPORT = os.fdopen(fd, "w", encoding="utf-8")
    total, dispo, swap, precis = memoire()
    noter("Météo La Rochelle · {} · {} · {} · Python {}".format(
        action, time.strftime("%Y-%m-%d %H:%M:%S %Z"), os.uname().machine, sys.version.split()[0]))
    if os.getenv("RAM_AVANT_KIO", "").isdigit():
        noter("Disponible avant Python : {:.1f} Mio".format(int(os.environ["RAM_AVANT_KIO"]) / 1024))
    noter("RAM système {:.1f} Mio · disponible {:.1f} Mio ({}) · swap utilisé {:.1f} Mio".format(
        total / 1024, dispo / 1024, "MemAvailable" if precis else "estimation", swap / 1024))
    noter("Modules détectés pour essais avancés : " + ", ".join(
        k + (" présent" if importlib.util.find_spec(k) else " absent") for k in ("numpy", "eccodes", "h5py")))
    if action == "test":
        noter("Essai privé. Archives préparées en amont. Aucun décodage GRIB2 ou HDF5 brut.")
    site = RACINE / "essai-nas"
    if action in ("installer", "actualiser"):
        site = Path(args[1] if len(args) > 1 else "/volume1/web/meteo")
    if action != "grib":
        preparer_site(site, action != "actualiser")
    echecs = []
    for nom in (("grib",) if action == "grib" else TRAVAUX):
        with tempfile.TemporaryDirectory(dir=RACINE, prefix=".mesure-") as tmp:
            if not mesurer(nom, site / "data", Path(tmp), action == "actualiser"):
                echecs.append(nom)
        if memoire()[1] < RESERVE:
            noter("Arrêt des étapes suivantes pour préserver la mémoire du NAS.")
            echecs.append("mémoire basse")
            break
    noter("\nDisponible en fin de tâche : {:.1f} Mio · pic RSS du pilote : {:.1f} Mio".format(
        memoire()[1] / 1024, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    noter("À vérifier : " + ", ".join(echecs) if echecs else "Toutes les étapes ont réussi.")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
