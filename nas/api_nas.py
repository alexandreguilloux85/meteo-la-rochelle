"""API locale pour le vent et les métadonnées radar. Web Station sert le reste."""
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import resource
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

import collecte
import demande
import pilote
from publication import ecrire


class Ressource:
    """Une récupération à la fois par station et pour le radar."""
    def __init__(self, dossier, station=None):
        self.station = station
        self.nom = "stations" if station else "radar"
        self.fichier = dossier / ("observations-" + station + ".json" if station else "radar.json")
        self.duree = (5 if station else 4) * 60
        self.verrou = threading.Lock()
        self.derniere_reussite = 0

    def copie(self):
        if self.fichier.parent.is_symlink() or self.fichier.is_symlink():
            raise ValueError("Lien refusé")
        try:
            with self.fichier.open("rb") as f:
                contenu = f.read(2 * collecte.MIO + 1)
                age = time.time() - os.fstat(f.fileno()).st_mtime
            if len(contenu) <= 2 * collecte.MIO:
                date = collecte.date_paquet(self.nom, json.loads(contenu))
                return contenu, date, age
        except (FileNotFoundError, ValueError, TypeError, KeyError, IndexError, collecte.Invalide):
            pass
        return None, None, None

    def obtenir(self, forcer, places):
        arrivee = time.monotonic()
        with self.verrou:
            contenu, date, age = self.copie()
            # Deux clics simultanés peuvent partager le même contrôle.
            if contenu and (arrivee < self.derniere_reussite or (not forcer and 0 <= age < self.duree)):
                return contenu, "cache"
            try:
                with places:
                    if pilote.memoire()[1] < 96 * 1024:
                        raise collecte.Invalide("Mémoire insuffisante")
                    # Ce cache décide du délai. À son expiration, ne pas cumuler
                    # le délai local avec un deuxième délai de cache chez Render.
                    if self.station:
                        cle = collecte.cles().get("METEO_API_KEY")
                        donnees = collecte.observations(self.station, cle, forcer=True)
                    else:
                        donnees = collecte.radar(forcer=True)
                    if date is not None and collecte.date_paquet(self.nom, donnees) < date:
                        raise collecte.Invalide("Copie locale plus récente")
                    nouveau = json.dumps(donnees, allow_nan=False, separators=(",", ":")).encode()
                    ecrire(self.fichier, nouveau)
                    self.derniere_reussite = time.monotonic()
                    return nouveau, "verifie"
            except Exception:
                # Ne jamais annoncer une vérification manuelle réussie sur un ancien fichier.
                if contenu and not forcer:
                    return contenu, "secours"
                raise


class Requete(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass

    def repondre(self, code, corps=b"", source=None):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Vary", "Origin")
        if code != 403:
            self.send_header("Access-Control-Allow-Origin", self.server.origine)
            self.send_header("Access-Control-Expose-Headers", "X-Meteo-Cache")
            if code == 204:
                self.send_header("Access-Control-Allow-Methods", "GET")
                self.send_header("Access-Control-Allow-Headers", "Cache-Control, Pragma")
        if source:
            self.send_header("X-Meteo-Cache", source)
        self.end_headers()
        if corps:
            self.wfile.write(corps)

    def autorisee(self):
        return (self.headers.get_all("Origin") == [self.server.origine]
                and self.headers.get_all("Host") == [self.server.hote])

    def do_OPTIONS(self):
        self.repondre(204 if self.autorisee() else 403)

    def do_GET(self):
        if not self.autorisee():
            return self.repondre(403)
        try:
            if len(self.path) > 160:
                raise ValueError
            url = urlsplit(self.path)
            params = parse_qs(url.query, strict_parsing=True, keep_blank_values=True, max_num_fields=2)
            if url.scheme or url.netloc or url.fragment or any(len(v) != 1 for v in params.values()):
                raise ValueError
            refresh = params.pop("refresh", ["0"])[0]
            if refresh not in ("0", "1"):
                raise ValueError
            if url.path == "/api/observations":
                identifiant = params.pop("id_station", [collecte.STATIONS[0]])[0]
                ressource = self.server.stations[identifiant]
            elif url.path == "/api/radar/metadata":
                ressource = self.server.radar
            else:
                return self.repondre(404)
            if params:
                raise ValueError
        except (ValueError, KeyError):
            return self.repondre(400, b'{"erreur":"Demande invalide"}')
        try:
            corps, source = ressource.obtenir(refresh == "1", self.server.places)
        except Exception:
            self.server.bilan(ressource, refresh, "erreur")
            return self.repondre(502, '{"erreur":"Vérification impossible. Dernière copie conservée."}'.encode())
        self.server.bilan(ressource, refresh, source)
        self.repondre(200, corps, source)


class Serveur(ThreadingHTTPServer):
    """Nombre de connexions et de téléchargements borné pour le DS120j."""
    timeout = 1

    def __init__(self, cfg):
        dossier = Path(cfg["site"]) / "data"
        self.origine = cfg["origine"]
        self.stations = {s: Ressource(dossier, s) for s in collecte.STATIONS}
        self.radar = Ressource(dossier)
        self.clients = threading.BoundedSemaphore(6)
        self.places = threading.BoundedSemaphore(2)
        self.verrou_bilan = threading.Lock()
        self.debut = time.strftime("%Y-%m-%d %H:%M:%S")
        self.comptes = {"cache": 0, "verifie": 0, "secours": 0, "erreur": 0}
        self.dernier = {}
        super().__init__((cfg["ip"], cfg["port"]), Requete)
        self.hote = "{}:{}".format(*self.server_address)

    def bilan(self, ressource=None, refresh=None, source=None):
        # Un seul fichier privé. Aucun en-tête, identifiant de visiteur ou secret.
        with self.verrou_bilan:
            if ressource:
                self.comptes[source] += 1
                nom = ressource.station or "Radar"
                mode = "manuel" if refresh == "1" else "automatique"
                self.dernier[nom] = "{} · {} · {} · {}".format(
                    time.strftime("%d/%m %H:%M:%S"), nom, mode, source)
            lignes = ["Service météo · démarrage " + self.debut,
                      "Portail " + self.origine + " · API " + self.hote,
                      "Pic RSS du service · {:.1f} Mio".format(
                          resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
                      "Depuis le démarrage · {verifie} vérifications · {cache} lectures en cache · "
                      "{secours} copies de secours · {erreur} erreurs".format(**self.comptes)]
            lignes.extend(self.dernier.values())
            try:
                ecrire(demande.RACINE / "rapport-service.txt", ("\n".join(lignes) + "\n").encode(), mode=0o600)
            except (OSError, ValueError):
                pass  # Une erreur de journalisation ne doit pas bloquer la réponse.

    def verify_request(self, request, client_address):
        return demande.locale(client_address[0])

    def process_request(self, request, client_address):
        if not self.clients.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.clients.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.clients.release()


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with demande.CONFIG.open("rb") as profil:
        cfg = json.load(profil)
        site = Path(cfg["site"])
        if cfg != demande.parametres(site, cfg["origine"]):
            return 1
        pilote.preparer_site(site, False)
        try:
            serveur = Serveur(cfg)
        except OSError:
            return 2
        with serveur:
            fcntl.flock(profil, fcntl.LOCK_EX)
            serveur.bilan()
            while demande.profil_courant(profil):
                serveur.handle_request()
    return 0


if __name__ == "__main__":
    sys.exit(main())
