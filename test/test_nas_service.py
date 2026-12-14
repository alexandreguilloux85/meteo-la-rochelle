"""Requêtes HTTP sur la boucle locale, sans réseau externe ni clé réelle."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nas"))
import api_nas
import collecte
import demande
import pilote


ORIGINE = "http://127.0.0.1:8081"
VENT = "/api/observations?id_station=17300009"
RADAR = "/api/radar/metadata"
DATE = "2026-12-14T09:00:00Z"


class TestService(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.racine = Path(tmp.name)
        self.site = self.racine / "web" / "meteo"
        self.data = self.site / "data"
        self.data.mkdir(parents=True)
        self.cle = self.racine / "cles-meteo.txt"
        self.cle.write_text("METEO_API_KEY=secret-fictif\n")
        for objet, nom, valeur in (
            (collecte, "RACINE", self.racine), (demande, "RACINE", self.racine),
            (demande, "CONFIG", self.racine / ".nas-demande.json"),
            (pilote, "memoire", lambda: (500000, 180000, 0, True)),
        ):
            p = patch.object(objet, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(collecte, "lire_json", return_value=[
            dict(validity_time=DATE, ff=5, confidentiel="secret-fictif")])
        self.amont = p.start()
        self.addCleanup(p.stop)
        cfg = demande.parametres(self.site, ORIGINE)
        cfg["port"] = 0  # port libre attribué par le noyau
        self.api = api_nas.Serveur(cfg)
        self.addCleanup(self.api.server_close)
        fil = threading.Thread(target=self.api.serve_forever, args=(0.02,), daemon=True)
        fil.start()
        self.addCleanup(fil.join, 2)
        self.addCleanup(self.api.shutdown)

    def lire(self, chemin, statut=200, origine=ORIGINE, hote=None, methode="GET"):
        connexion = HTTPConnection(*self.api.server_address, timeout=5)
        try:
            entetes = {"Origin": origine} if origine else {}
            if hote:
                entetes["Host"] = hote
            connexion.request(methode, chemin, headers=entetes)
            r = connexion.getresponse()
            corps = r.read()
            self.assertEqual(statut, r.status, chemin)
            self.assertNotIn(b"secret-fictif", corps)
            self.assertEqual(r.getheader("Access-Control-Allow-Origin"), None if statut == 403 else ORIGINE)
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            return r.getheader("X-Meteo-Cache"), json.loads(corps) if corps else None
        finally:
            connexion.close()

    def vieillir(self, secondes, nom="observations-17300009.json"):
        t = time.time() - secondes
        os.utime(self.data / nom, (t, t))

    def test_station_choisie_cache_et_clic_manuel(self):
        self.amont.assert_not_called()
        self.assertEqual(self.lire(VENT)[0], "verifie")
        self.amont.assert_called_once_with(collecte.OBS + "?id_station=17300009&format=json",
                                           {"apikey": "secret-fictif", "Cache-Control": "no-cache"})
        self.assertEqual(len(list(self.data.iterdir())), 1)
        self.vieillir(299)
        self.assertEqual(self.lire(VENT)[0], "cache")
        self.assertEqual(self.amont.call_count, 1)
        self.vieillir(301)
        self.assertEqual(self.lire(VENT)[0], "verifie")
        self.amont.return_value[0]["ff"] = 7
        self.assertEqual(self.lire(VENT + "&refresh=1")[1][0]["ff"], 7)
        self.assertEqual(self.lire("/api/observations?id_station=85163001")[0], "verifie")
        self.assertIn("id_station=85163001", self.amont.call_args.args[0])
        self.assertEqual(self.lire(VENT)[0], "cache")
        self.assertEqual(self.amont.call_count, 4)
        rapport = self.racine / "rapport-service.txt"
        self.assertEqual(rapport.stat().st_mode & 0o777, 0o600)
        for valeur in ("4 vérifications", "2 lectures en cache", "85163001", "Pic RSS"):
            self.assertIn(valeur, rapport.read_text())
        self.assertNotIn("secret-fictif", rapport.read_text())

    def test_radar_quatre_minutes_pas_de_double_cache_et_aucune_cle(self):
        meta = dict(date=DATE, zoom_min=4, zoom_max=9, tile_size=256)
        self.amont.return_value = dict(meta, prive="secret-fictif")
        self.assertEqual(self.lire(RADAR), ("verifie", meta))
        self.vieillir(239, "radar.json")
        self.assertEqual(self.lire(RADAR)[0], "cache")
        self.vieillir(241, "radar.json")
        self.assertEqual(self.lire(RADAR)[0], "verifie")
        self.assertEqual(self.lire(RADAR + "?refresh=1")[0], "verifie")
        self.assertEqual(self.amont.call_count, 3)
        for appel in self.amont.call_args_list:
            self.assertEqual(appel.args, (collecte.RENDER + "radar/metadata?refresh=1", None))

    def test_panne_recule_de_date_et_memoire_basse(self):
        _, copie = self.lire(VENT)
        self.vieillir(600)
        fichier = self.data / "observations-17300009.json"
        avant = fichier.stat().st_mtime_ns
        self.amont.return_value = [dict(validity_time="2026-12-14T08:54:00Z", ff=1)]
        self.assertEqual(self.lire(VENT), ("secours", copie))
        self.amont.side_effect = ValueError("secret-fictif")
        self.assertEqual(self.lire(VENT), ("secours", copie))
        self.lire(VENT + "&refresh=1", 502)
        self.lire(RADAR, 502)
        self.amont.reset_mock()
        with patch.object(pilote, "memoire", return_value=(500000, 90000, 0, True)):
            self.assertEqual(self.lire(VENT), ("secours", copie))
            self.lire(VENT + "&refresh=1", 502)
        self.amont.assert_not_called()
        self.assertEqual(fichier.stat().st_mtime_ns, avant)
        self.assertEqual(json.loads(fichier.read_bytes()), copie)
        self.assertNotIn("secret-fictif", (self.racine / "rapport-service.txt").read_text())

    def test_deux_visiteurs_une_seule_collecte(self):
        def charger(*args):
            time.sleep(0.1)
            return [dict(validity_time=DATE, ff=7)]
        self.amont.side_effect = charger
        with ThreadPoolExecutor(max_workers=2) as pool:
            reponses = list(pool.map(self.lire, [VENT, VENT]))
        self.assertCountEqual([r[0] for r in reponses], ["verifie", "cache"])
        self.assertEqual(self.amont.call_count, 1)

    def test_portail_chemins_et_parametres(self):
        self.lire(VENT, 403, origine=None)
        self.lire(VENT, 403, origine="http://127.0.0.1:8888")
        self.lire(VENT, 403, hote="autre.exemple:8787")
        self.lire(VENT, 204, methode="OPTIONS")
        for chemin in ("/", "/cles-meteo.txt", "/rapport-service.txt", "/nas/api_nas.py"):
            self.lire(chemin, 404)
        for chemin in ("/api/observations?id_station=000", VENT + "&id_station=85163001",
                       RADAR + "?refresh=2", RADAR + "?url=http://exemple"):
            self.lire(chemin, 400)
        for origine in ("", "http://0.0.0.0", "http://8.8.8.8", "http://nas.local",
                        "http://192.168.1.10:8787", "http://192.168.1.10/site", "https://192.168.1.10"):
            with self.assertRaises(SystemExit):
                demande.parametres(self.site, origine)
        self.amont.assert_not_called()

    def test_planificateur_sans_visiteur_et_retour_au_mode_planifie(self):
        with patch.object(pilote, "preparer_site"), patch.object(pilote, "noter"), \
                patch.object(pilote, "mesurer", return_value=True) as mesurer, \
                patch.object(demande, "demarrer", return_value=True):
            (self.site / "index.html").write_text("<html>")
            for adresse, attendu in (([ORIGINE], ("marees", "arome-pi", "arome")),
                                      ([], pilote.TRAVAUX)):
                mesurer.reset_mock()
                args = ["actualiser", str(self.site)] + adresse
                self.assertEqual(pilote.lancer("actualiser", args), 0)
                self.assertEqual(tuple(a.args[0] for a in mesurer.call_args_list), attendu)
                self.assertEqual(demande.CONFIG.exists(), bool(adresse))
        self.amont.assert_not_called()
