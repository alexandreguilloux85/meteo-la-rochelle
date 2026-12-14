"""Lancement de l'API du réseau local par la tâche DSM existante."""
import fcntl
import json
import os
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit

from publication import ecrire

RACINE = Path(__file__).resolve().parents[1]
CONFIG = RACINE / ".nas-demande.json"
PORT = 8787
RESEAUX = tuple(IPv4Network(r) for r in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"))


def locale(adresse):
    return any(IPv4Address(adresse) in reseau for reseau in RESEAUX)


def parametres(site, origine):
    try:
        u = urlsplit(origine)
        ip = str(IPv4Address(u.hostname or ""))
        port = 80 if u.port is None else u.port
        url = "http://" + ip + (":" + str(port) if port != 80 else "")
        if (not locale(ip) or not port or port == PORT or u.scheme != "http" or
                u.username is not None or u.password is not None or u.query or u.fragment or
                u.path not in ("", "/") or u.netloc not in (url[7:], ip + ":" + str(port))):
            raise ValueError
    except ValueError:
        raise SystemExit("Adresse attendue : http://IP_LOCALE_DU_NAS:8081 avec une IPv4 privée.")
    return {"site": str(site.resolve()), "ip": ip, "origine": url, "port": PORT, "version": 1}


def configuration(site):
    if CONFIG.is_symlink():
        raise SystemExit("Lien de configuration refusé.")
    if not CONFIG.exists():
        return None
    try:
        cfg = json.loads(CONFIG.read_bytes())
        if cfg["site"] != str(site.resolve()):
            raise SystemExit("Ce projet dessert déjà un autre dossier meteo.")
        return cfg
    except (ValueError, KeyError, TypeError):
        raise SystemExit("Configuration du service local illisible.")


def actif(fichier):
    # Le serveur détient le verrou de cette version du fichier dès qu'il écoute.
    try:
        fcntl.flock(fichier, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    fcntl.flock(fichier, fcntl.LOCK_UN)
    return False


def arreter():
    if CONFIG.exists():
        with CONFIG.open("rb") as precedent:
            CONFIG.unlink()
            fin = time.monotonic() + 5
            while actif(precedent):
                if time.monotonic() > fin:
                    raise SystemExit("Arrêt du service en cours. Relancer la tâche dans un instant.")
                time.sleep(0.1)


def demarrer():
    with CONFIG.open("rb") as profil:
        if actif(profil):
            return False
        # Aucun descripteur du rapport ou du verrou de la tâche DSM ne doit rester ouvert.
        p = subprocess.Popen([sys.executable, "-B", "-u", str(RACINE / "nas" / "api_nas.py")],
                             cwd=str(RACINE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        fin = time.monotonic() + 15
        while p.poll() is None and time.monotonic() < fin:
            if actif(profil):
                return True
            time.sleep(0.1)
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=5)
        if p.returncode == 2:
            raise SystemExit("Impossible d’écouter sur cette IP. Vérifier l’adresse du NAS et le port 8787.")
        raise SystemExit("Service météo non démarré. Vérifier les fichiers du dossier nas et Python.")


def configurer(site, origine, publier, noter):
    """Appelé sous le verrou DSM. Sans origine, revenir à la collecte planifiée."""
    ancien = configuration(site)
    if origine is None:
        if ancien:
            publier(site, True)
            arreter()
            noter("Mode planifié rétabli. Service local arrêté.")
        return False

    cfg = parametres(site, origine)
    changement = ancien != cfg
    if changement and ancien:
        arreter()
    try:
        if changement:
            ecrire(CONFIG, json.dumps(cfg).encode(), mode=0o600)
        nouveau = demarrer()
        with (site / "index.html").open("rb") as f:
            installe = b'name="meteo-api-port"' in f.read(1024)
        if changement or not installe:
            publier(site, True, port_api=PORT)
    except (Exception, SystemExit):
        if changement:
            arreter()
            if ancien:
                # Une adresse mal saisie ne doit pas supprimer le service précédent.
                ecrire(CONFIG, json.dumps(ancien).encode(), mode=0o600)
                try:
                    demarrer()
                except (OSError, SystemExit):
                    noter("Ancienne configuration conservée. Service à relancer.")
        raise
    noter("API météo {} sur {}:{} · portail autorisé {}".format(
        "démarrée" if nouveau else "active", cfg["ip"], PORT, cfg["origine"]))
    noter("Vent et radar à la demande. Aucune collecte périodique pour ces deux sources.")
    return True


def profil_courant(fichier):
    try:
        return os.path.samestat(os.fstat(fichier.fileno()), CONFIG.stat())
    except FileNotFoundError:
        return False
