"""Tests hors réseau, sans clé, pour la version NAS."""
import gzip
import io
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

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

    def test_creation_privee_et_conservation_des_cles(self):
        prive = self.racine / "cles-meteo.txt"
        (self.racine / "nas").mkdir()
        (self.racine / "nas" / "cles.env.exemple").write_text("METEO_API_KEY=\n")
        with patch.object(pilote, "RACINE", self.racine), patch.object(pilote, "noter", self.journal.append):
            pilote.preparer_cles()
            self.assertEqual(prive.stat().st_mode & 0o777, 0o600)
            self.assertEqual(collecte.cles(), {"METEO_API_KEY": ""})
            prive.write_text("METEO_API_KEY=essai-confidentiel=\n")
            pilote.preparer_cles()
            self.assertEqual(collecte.cles()["METEO_API_KEY"], "essai-confidentiel=")
            self.assertNotIn("essai-confidentiel", "".join(self.journal))
            prive.rename(self.racine / ".env")
            pilote.preparer_cles()
            self.assertFalse(prive.exists())
            self.assertEqual(collecte.cles()["METEO_API_KEY"], "essai-confidentiel=")
            prive.write_text("METEO_API_KEY=autre\n")
            with self.assertRaises(collecte.Invalide):
                collecte.cles()
            with self.assertRaises(SystemExit):
                pilote.preparer_cles()
            prive.unlink()
            prive.symlink_to(self.racine / ".env")
            with self.assertRaises(collecte.Invalide):
                collecte.cles()
            with self.assertRaises(SystemExit):
                pilote.preparer_cles()

    def test_direct_sans_cle_ne_passe_pas_par_render(self):
        with patch.object(collecte, "ouvrir") as requete:
            for etape in ("stations", "marees"):
                self.assertFalse(collecte.executer(etape, self.data, self.racine, False,
                                                   self.journal.append, direct=True))
            requete.assert_not_called()
        self.assertIn("METEO_API_KEY absente", "".join(self.journal))
        self.assertIn("API_MAREE_KEY absente", "".join(self.journal))
        self.assertFalse(list(self.data.iterdir()))

    def test_direct_refus_de_cle_ne_repete_pas_la_requete(self):
        (self.racine / "cles-meteo.txt").write_text("METEO_API_KEY=secret-fictif\n")
        for statut in (401, 403, 429):
            with patch.object(collecte, "ouvrir", side_effect=HTTPError(
                    "secret-fictif", statut, "secret-fictif", {}, None)) as requete:
                self.assertFalse(collecte.executer("stations", self.data, self.racine, False,
                                                   self.journal.append, direct=True))
                requete.assert_called_once()
            self.assertIn("HTTP " + str(statut), "".join(self.journal))
        self.assertNotIn("secret-fictif", "".join(self.journal))
        self.assertFalse(list(self.data.iterdir()))

    def test_connexion_refusee_puis_reprise_de_la_rochelle_seule(self):
        (self.racine / "cles-meteo.txt").write_text("METEO_API_KEY=secret-fictif\n")
        donnees = [{"ff": 5, "validity_time": "2026-10-12T10:12:00Z"}]
        panne = URLError(ConnectionRefusedError("secret-fictif"))
        with patch.object(collecte, "lire_json", side_effect=[panne, donnees, donnees, donnees]) as appels, \
                patch.object(time, "sleep") as pause:
            self.assertTrue(collecte.executer("stations", self.data, self.racine, False,
                                              self.journal.append, direct=True))
        stations = [parse_qs(urlsplit(a.args[0]).query)["id_station"][0] for a in appels.call_args_list]
        self.assertEqual(stations, ["17300009", "17300009", "85060002", "85163001"])
        self.assertTrue(all(a.args[0].startswith(collecte.OBS) for a in appels.call_args_list))
        pause.assert_called_once_with(2)
        self.assertIn("connexion refusée", "".join(self.journal))
        self.assertNotIn("secret-fictif", "".join(self.journal))

    def test_radar_echec_persistant_borne_et_cache_conserve(self):
        dest = self.data / "radar.json"
        dest.write_text('{"date":"2026-10-12T10:10:00Z"}')
        avant = dest.read_bytes()
        erreurs = [HTTPError("test", 502, "", {}, None) for _ in range(3)]
        with patch.object(collecte, "ouvrir", side_effect=erreurs) as appels, patch.object(time, "sleep") as pause:
            self.assertFalse(self.lancer("radar"))
        self.assertEqual(appels.call_count, 3)
        self.assertEqual(pause.call_args_list, [call(2), call(5)])
        self.assertEqual(dest.read_bytes(), avant)

    def test_aucun_reessai_sur_certificat_ou_retry_after(self):
        for erreur in (URLError(ssl.SSLCertVerificationError("test")),
                       HTTPError("test", 503, "", {"Retry-After": "120"}, None)):
            with patch.object(collecte, "ouvrir", side_effect=erreur) as appels, patch.object(time, "sleep") as pause:
                self.assertFalse(self.lancer("radar"))
                appels.assert_called_once()
                pause.assert_not_called()

    def test_commande_direct_donnees_uniquement_temporaires(self):
        (self.racine / "cles-meteo.txt").write_text("METEO_API_KEY=essai-A\nAPI_MAREE_KEY=essai-B\n")
        prive = self.racine / "essai-nas" / "data"
        prive.mkdir(parents=True)
        copie = prive / "observations-17300009.json"
        copie.write_text("à conserver")
        def reponse(url, entetes):
            self.assertFalse(url.startswith(collecte.RENDER))
            if url.startswith(collecte.OBS):
                self.assertEqual(entetes, {"apikey": "essai-A"})
                return [{"ff": 5, "validity_time": "2026-10-12T10:12:00Z"}]
            self.assertEqual(entetes, {"Authorization": "Bearer essai-B"})
            if url.startswith("https://api-maree.fr/water-levels?"):
                return {"data": [{"height": 2.4, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                  time.gmtime(time.time() + dt))} for dt in (-300, 300)]}
            self.assertTrue(url.startswith("https://api-maree.fr/tide-extrema?"))
            return {"data": [{"date": "2026-12-14", "extrema": [
                {"type": "PM", "time": "11:30", "height": 5.2, "coef": 68}]}]}
        # Reproduire un Python DSM sans module zoneinfo et sans time.tzset.
        with patch.dict(sys.modules, {"zoneinfo": None}), \
                patch.object(collecte, "time", SimpleNamespace(time=time.time)), \
                patch.object(pilote, "RACINE", self.racine), patch.object(collecte, "lire_json", side_effect=reponse), \
                patch.object(pilote, "memoire", return_value=(500000, 256000, 0, True)):
            self.assertEqual(self.executer_pilote(["direct"]), 0)
        rapport = (self.racine / "rapport-direct.txt").read_text()
        self.assertEqual(rapport.count("· Météo-France ·"), 3)
        self.assertEqual(rapport.count("· api-maree.fr ·"), 3)
        self.assertIn("time.tzset absent", rapport)
        self.assertNotIn("essai-A", rapport)
        self.assertNotIn("essai-B", rapport)
        self.assertEqual(copie.read_text(), "à conserver")
        self.assertEqual(list(prive.iterdir()), [copie])
        self.assertFalse(list(self.data.iterdir()))
        self.assertFalse(list(self.racine.glob(".mesure-*")))

    def executer_pilote(self, args):
        masque = os.umask(0o077)
        try:
            with patch("sys.stdout", new=io.StringIO()):
                return pilote.main(args)
        finally:
            os.umask(masque)

    def test_diagnostic_ecriture_avant_collecte(self):
        site = self.racine / "web" / "meteo"
        site.mkdir(parents=True)
        projet = self.racine / "prive"
        projet.mkdir()
        (projet / "public").symlink_to(pilote.RACINE / "public")
        (projet / ".env").write_text("METEO_API_KEY=invisible-test\n")
        with patch.object(pilote, "RACINE", projet), patch.object(pilote, "mesurer") as mesurer, \
                patch.object(tempfile, "NamedTemporaryFile", side_effect=PermissionError()):
            self.assertEqual(self.executer_pilote(["installer", str(site)]), 1)
            mesurer.assert_not_called()
        rapport = (projet / "rapport-installation.txt").read_text()
        self.assertIn("Écriture refusée", rapport)
        self.assertIn(str(site), rapport)
        self.assertNotIn("invisible-test", rapport)
        self.assertFalse(list(site.iterdir()))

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

    def test_intervalles_des_previsions_en_mode_actualiser(self):
        debut = (int(time.time()) // 60 + 1) * 60
        for nom, fichier, minutes in (("arome-pi", "arome-pi.json", 60),
                                      ("arome", collecte.ARCHIVE, 360)):
            with self.subTest(nom=nom):
                def reponse():
                    return archive_test(24, 900, True) if nom == "arome-pi" else archive_test()
                # La première actualisation d'un fichier manquant est immédiate.
                with patch.object(collecte, "ouvrir", return_value=reponse()) as ouvrir:
                    self.assertTrue(self.lancer(nom, True))
                    ouvrir.assert_called_once()
                dest = self.data / fichier
                os.utime(dest, (debut + 23, debut + 23))
                echeance = debut + minutes * 60
                with patch.object(collecte, "ouvrir") as ouvrir:
                    for instant in (debut + 10 * 60, debut + 30 * 60, echeance - 1):
                        with patch.object(time, "time", return_value=instant):
                            self.assertTrue(self.lancer(nom, True))
                    ouvrir.assert_not_called()
                self.assertIn(time.strftime("%d/%m à %H:%M", time.localtime(echeance)), self.journal[-1])
                with patch.object(time, "time", return_value=echeance), \
                        patch.object(collecte, "ouvrir", return_value=reponse()) as ouvrir:
                    self.assertTrue(self.lancer(nom, True))
                    ouvrir.assert_called_once()

    def test_controle_etag_inchange_repart_pour_six_heures(self):
        with patch.object(collecte, "ouvrir", return_value=archive_test()):
            self.assertTrue(self.lancer("arome", True))
        dest = self.data / collecte.ARCHIVE
        ancien = dest.stat().st_mtime_ns
        # La confirmation GitHub est plus récente que l'archive publiée.
        controle = (int(time.time()) // 60 + 360) * 60
        os.utime(self.racine / ".nas-arome.json", (controle, controle))
        with patch.object(collecte, "ouvrir", side_effect=HTTPError("test", 304, "", {}, None)) as ouvrir:
            with patch.object(time, "time", return_value=controle + 359 * 60):
                self.assertTrue(self.lancer("arome", True))
                ouvrir.assert_not_called()
            with patch.object(time, "time", return_value=controle + 360 * 60):
                self.assertTrue(self.lancer("arome", True))
                ouvrir.assert_called_once()
                self.assertEqual(ouvrir.call_args.args[1], {"If-None-Match": '"version-1"'})
        self.assertEqual(ancien, dest.stat().st_mtime_ns)

    def test_intervalles_stations_radar_marees_inchanges(self):
        maintenant = int(time.time())
        releves = [{"validity_time": "2026-12-14T07:00:00Z"}]
        for nom, fonction, valeur, minutes, nombre in (
                ("stations", "observations", releves, 6, 3),
                ("radar", "radar", {"date": "2026-12-14T07:00:00Z"}, 10, 1),
                ("marees", "marees", {"hauteurs": [], "extrema": []}, 720, 3)):
            with self.subTest(nom=nom), patch.object(collecte, fonction, return_value=valeur) as lecture:
                self.assertTrue(self.lancer(nom, True))
                self.assertEqual(lecture.call_count, nombre)
                lecture.reset_mock()
                with patch.object(time, "time", return_value=maintenant + (minutes - 1) * 60):
                    self.assertTrue(self.lancer(nom, True))
                    lecture.assert_not_called()
                with patch.object(time, "time", return_value=maintenant + minutes * 60):
                    self.assertTrue(self.lancer(nom, True))
                    self.assertEqual(lecture.call_count, nombre)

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

    def test_reessai_horaires_sans_recharger_les_hauteurs(self):
        now = time.time()
        hauteurs = {"data": [{"height": 2.4, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                             time.gmtime(now + dt))} for dt in (-300, 300)]}
        extrema = {"data": [{"date": "2026-12-14", "extrema": [
            {"type": "PM", "time": "11:30", "height": 5.2, "coef": 68}]}]}
        with patch.object(collecte, "lire_json", side_effect=[hauteurs, ConnectionResetError(), extrema]) as appels, \
                patch.object(time, "sleep") as pause:
            result = collecte.marees("pornic", {"API_MAREE_KEY": "test"}, self.journal.append)
        urls = [urlsplit(a.args[0]) for a in appels.call_args_list]
        self.assertEqual([u.path for u in urls], ["/water-levels", "/tide-extrema", "/tide-extrema"])
        self.assertTrue(all(parse_qs(u.query)["tz"] == ["Europe/Paris"] for u in urls))
        self.assertEqual(result["extrema"][0]["coef"], 68)
        pause.assert_called_once_with(2)

    def test_rapport_marees_localise_les_erreurs_sans_donnees_privees(self):
        (self.racine / "cles-meteo.txt").write_text("API_MAREE_KEY=secret-fictif\n")
        with patch.object(collecte, "lire_json", return_value={"data": ["secret-fictif"]}):
            self.assertFalse(self.lancer("marees"))
        self.assertIn("format de réponse inattendu pour water-levels", "".join(self.journal))
        with patch.object(collecte, "lire_json", side_effect=AttributeError("secret-fictif")):
            self.assertFalse(self.lancer("marees"))
        self.assertRegex("".join(self.journal), r"AttributeError · collecte.py ligne [0-9]+")
        self.assertNotIn("secret-fictif", "".join(self.journal))
        self.assertFalse(list(self.data.iterdir()))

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
