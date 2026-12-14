"""Tests hors réseau, sans clé, pour la version NAS."""
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nas"))
import collecte
import pilote
from publication import ecrire


def archive_test(n=51, pas=3600, pi=False):
    zone = collecte.ZONE_PI if pi else collecte.ZONE
    grille = dict(Ni=2, Nj=2, latitude_depart=49, longitude_depart=-6,
                  resolution_latitude=7, resolution_longitude=6)
    champ = {"grille": grille, "valeurs": [0.1, 0.2, 0.3, 0.4]}
    modele = time.strftime("%Y-%m-%dT%H:00:00Z", time.gmtime())
    objet = dict(modele=modele,
                 source="Render production" if pi else "AROME 0.025 SP1 GRIB2 ecCodes - Render production",
                 zone=dict(zip(("latMin", "latMax", "lonMin", "lonMax"), zone)),
                 previsions=[dict(seconde=i * pas, U=champ, V=champ, RAFALE=champ)
                             for i in range(1, n + 1)])
    f = io.BytesIO(gzip.compress(json.dumps(objet, separators=(",", ":")).encode()))
    f.headers = {"ETag": '"version-1"'}
    return f


class TestNAS(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.racine = Path(tmp.name)
        remplacement = patch.object(collecte, "RACINE", self.racine)
        remplacement.start()
        self.addCleanup(remplacement.stop)
        self.data = self.racine / "meteo" / "data"
        self.data.mkdir(parents=True)
        self.journal = []

    def lancer(self, nom, periodique=False):
        return collecte.executer(nom, self.data, self.racine, periodique, self.journal.append)

    def test_espace_disponible_et_swap(self):
        chemin = self.racine / "meminfo"
        contenu = "MemTotal: 500000 kB\nMemFree: 10000 kB\nBuffers: 5000 kB\nCached: 120000 kB\nSwapTotal: 50000 kB\nSwapFree: 35000 kB\n"
        chemin.write_text(contenu + "MemAvailable: 105000 kB\n")
        self.assertEqual(pilote.memoire(chemin), (500000, 105000, 15000, True))
        chemin.write_text(contenu)
        self.assertEqual(pilote.memoire(chemin), (500000, 135000, 15000, False))

    @patch.object(pilote.os, "fork")
    def test_pas_de_charge_quand_la_memoire_est_basse(self, fork):
        with patch.object(pilote, "memoire", return_value=(500000, 70000, 0, True)):
            self.assertFalse(pilote.mesurer("arome", self.data, self.racine, False))
        with patch.object(pilote, "memoire", return_value=(500000, 190000, 0, True)):
            self.assertFalse(pilote.mesurer("grib", self.data, self.racine, False))
        fork.assert_not_called()

    def test_installation_isolee(self):
        site = self.racine / "web" / "meteo"
        site.parent.mkdir()
        pilote.preparer_site(site, True)
        self.assertIn("data-nas", (site / "index.html").read_text())
        self.assertTrue((site / "data").is_dir())
        self.assertTrue(all(f.suffix in (".html", ".js", ".css", ".ico")
                            for f in site.iterdir() if f.is_file()))
        (site / "index.html").write_text("Mon autre site")
        with self.assertRaises(SystemExit):
            pilote.preparer_site(site, True)
        self.assertEqual((site / "index.html").read_text(), "Mon autre site")
        with self.assertRaises(SystemExit):
            pilote.preparer_site(site.parent / "voyages", True)

    def test_refus_lien_vers_secret(self):
        secret = self.racine / ".env"
        secret.write_text("test")
        lien = self.data / "radar.json"
        lien.symlink_to(secret)
        with self.assertRaises(ValueError):
            ecrire(lien, b"autre")
        self.assertEqual(secret.read_text(), "test")

    def test_stations_directes_cache_isole_et_secret(self):
        (self.racine / ".env").write_text("METEO_API_KEY=secret-fictif\n")
        def lire(url, headers):
            self.assertTrue(url.startswith(collecte.OBS))
            self.assertEqual(headers, {"apikey": "secret-fictif"})
            return [{"ff": 2, "validity_time": "2026-10-12T10:12:00Z", "info": "secret-fictif"}]
        with patch.object(collecte, "lire_json", side_effect=lire) as appels:
            self.assertTrue(self.lancer("stations"))
            self.assertTrue(self.lancer("stations", True))
            self.assertEqual(appels.call_count, 3)
        dest = self.data / "observations-17300009.json"
        avant = dest.read_text()
        with patch.object(collecte, "lire_json", side_effect=ValueError("secret-fictif")):
            self.assertFalse(self.lancer("stations"))
        self.assertEqual(dest.read_text(), avant)
        self.assertNotIn("secret-fictif", avant + "".join(self.journal))

    def test_recuperation_sans_cle_et_refus_ancien_releve(self):
        donnees = [{"ff": 5, "validity_time": "2026-10-12T10:12:00Z"}]
        with patch.object(collecte, "lire_json", return_value=donnees) as appels:
            self.assertTrue(self.lancer("stations"))
            self.assertTrue(all(c.args[0].startswith(collecte.RENDER) for c in appels.call_args_list))
            donnees[0]["validity_time"] = "2026-10-12T10:06:00Z"
            self.assertFalse(self.lancer("stations"))
            self.assertIn("10:12", (self.data / "observations-85163001.json").read_text())

    def test_archive_incomplete_ou_corrompue(self):
        dest = self.data / collecte.ARCHIVE
        with patch.object(collecte, "ouvrir", return_value=archive_test()):
            self.assertTrue(self.lancer("arome"))
        avant = dest.read_bytes()
        tronque = archive_test()
        tronque.truncate(len(avant) - 7)
        for faux in (archive_test(50), archive_test(52), tronque):
            with patch.object(collecte, "ouvrir", return_value=faux):
                self.assertFalse(self.lancer("arome"))
            self.assertEqual(dest.read_bytes(), avant)

    def test_gzip_inchange_sans_retelechargement(self):
        dest = self.data / collecte.ARCHIVE
        with patch.object(collecte, "ouvrir", return_value=archive_test()):
            self.assertTrue(self.lancer("arome"))
        ancien = dest.stat().st_mtime_ns
        with patch.object(collecte, "ouvrir", side_effect=HTTPError("test", 304, "", {}, None)) as appel:
            collecte.archive(dest, self.racine / "nouveau", self.journal.append, True)
            self.assertEqual(appel.call_args.args[1], {"If-None-Match": '"version-1"'})
        self.assertEqual(ancien, dest.stat().st_mtime_ns)

    def test_previsions_immediates(self):
        with patch.object(collecte, "ouvrir", return_value=archive_test(24, 900, True)):
            self.assertTrue(self.lancer("arome-pi"))
        with patch.object(collecte, "ouvrir", side_effect=[archive_test(23, 900, True) for _ in range(2)]):
            self.assertFalse(self.lancer("arome-pi"))
        self.assertEqual(len(json.loads((self.data / "arome-pi.json").read_bytes())["previsions"]), 24)

    def test_secours_pi_si_render_indisponible(self):
        panne = HTTPError("test", 503, "", {}, None)
        with patch.object(collecte, "ouvrir", side_effect=[panne, archive_test(24, 900, True)]) as appel:
            self.assertTrue(self.lancer("arome-pi"))
        self.assertIn("arome-pi-production-data", appel.call_args.args[0])

    def test_marees_directes_et_cles_separees(self):
        now = time.time()
        def reponse(url, headers):
            if "water-levels" in url:
                self.assertEqual(headers["Authorization"], "Bearer cle-hauteurs")
                return {"data": [{"height": 2.4, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + dt))}
                                 for dt in (-300, 300)]}
            self.assertIn("tide-extrema", url)
            self.assertEqual(headers["Authorization"], "Bearer cle-extrema")
            return {"data": [{"date": "2026-12-14", "extrema": [
                {"type": "PM", "time": "11:30", "height": 5.2, "coef": 68}]}]}
        with patch.object(collecte, "lire_json", side_effect=reponse):
            d = collecte.marees("pornic", {"API_MAREE_KEY": "cle-hauteurs", "API_MAREE_EXTREMA_KEY": "cle-extrema"})
        self.assertEqual(d["extrema"][0]["coef"], 68)
        self.assertEqual(len(d["hauteurs"]), 2)

    def test_radar_exclut_les_champs_inutiles(self):
        d = {"date": "2026-12-14T05:10:00Z", "tile_size": 256, "zoom_min": 4,
             "zoom_max": 9, "info": "interne"}
        with patch.object(collecte, "lire_json", return_value=d):
            self.assertTrue(self.lancer("radar"))
            d["zoom_min"] = 2
            self.assertFalse(self.lancer("radar"))
        lu = json.loads((self.data / "radar.json").read_bytes())
        self.assertEqual(lu["zoom_min"], 4)
        self.assertNotIn("info", lu)


if __name__ == "__main__":
    unittest.main()
