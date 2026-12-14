"use strict";

(() => {
    const hotes = [
        "alexandreguilloux85.github.io", "station-meteo-lr.onrender.com",
        "station-meteo-lr-test.onrender.com", "localhost", "127.0.0.1", "[::1]"
    ];
    const section = document.getElementById("arome-pi");
    const surNas = document.documentElement.hasAttribute("data-nas");
    if (!section || (!surNas && !hotes.includes(window.location.hostname))) return;

    const statut = document.getElementById("arome-pi-statut");
    const modele = document.getElementById("arome-pi-modele");
    const tableau = document.getElementById("arome-pi-tableau");
    const intervalleNormal = 5 * 60 * 1000;
    const intervallePendantCalcul = 30 * 1000;
    const instantParis = new Intl.DateTimeFormat("fr-FR", {
        timeZone: "Europe/Paris", day: "2-digit", month: "2-digit",
        hour: "2-digit", minute: "2-digit", timeZoneName: "short"
    });

    let selection = null;
    let minuteurRequete;
    let minuteurExpiration;
    let message = "Chargement des prévisions immédiates…";
    let previsionsAffichees = [];
    let cacheNas;

    async function lirePrevisionsNas(point, signal, forcer) {
        // Réutiliser la grille pour les clics successifs, même hors connexion.
        if (!cacheNas || forcer || Date.now() >= cacheNas.expire) {
            const r = await fetch("data/arome-pi.json", { cache: "no-store", signal });
            if (!r.ok) throw new Error("Fichier AROME PI indisponible");
            const grille = await r.json();
            if (signal.aborted) throw new Error("Point modifié");
            cacheNas = { grille, expire: Date.now() + intervalleNormal };
        }
        const { grille } = cacheNas;
        const z = grille.zone;
        if (point.lat < z.latMin || point.lat > z.latMax || point.lon < z.lonMin || point.lon > z.lonMax) {
            return { hors_zone: true };
        }
        const resultat = calculerPrevisionsAromeNavigateur(grille, point.lat, point.lon, {
            pasSecondes: 900, horizonSecondes: 21600
        });
        if (resultat.previsions.length !== 24) throw new Error("Cycle PI incomplet");
        resultat.actualisation_retardee = Date.now() - Date.parse(grille.modele) > 2 * 3600000;
        for (const p of resultat.previsions) p.direction = p.vitesse === 0 ? null : p.direction % 360;
        return resultat;
    }

    function mettreAJourAffichage(nouvellesPrevisions) {
        clearTimeout(minuteurExpiration);
        const maintenant = Date.now();
        const futures = (nouvellesPrevisions ?? previsionsAffichees)
            .filter(p => p.validite >= maintenant);
        if (nouvellesPrevisions || futures.length !== previsionsAffichees.length) {
            previsionsAffichees = futures;
            if (futures.length) window.afficherFriseVentArome(tableau, futures);
            else tableau.replaceChildren();
        }
        const prochaine = futures[0];
        tableau.hidden = !prochaine;
        if (prochaine) {
            minuteurExpiration = setTimeout(
                mettreAJourAffichage, prochaine.validite - maintenant + 1
            );
        }
        const texte = message || (prochaine ? "" : "Aucune échéance future disponible.");
        if (statut.textContent !== texte) statut.textContent = texte;
        statut.hidden = texte === "";
    }

    function viderTableau(nouveauMessage) {
        modele.hidden = true;
        message = nouveauMessage;
        mettreAJourAffichage([]);
    }

    function planifierActualisation() {
        clearTimeout(minuteurRequete);
        if (document.hidden || !selection || selection.horsZone || selection.requete) return;
        minuteurRequete = setTimeout(actualiser, Math.max(0, selection.prochaineRequete - Date.now()));
    }

    async function actualiser() {
        const point = selection;
        if (document.hidden || !point || point.requete) return;

        const controleur = new AbortController();
        point.requete = controleur;
        const forcer = point.relire;
        point.relire = false;
        const limite = setTimeout(() => controleur.abort(), 12000);
        let delaiRequete = intervalleNormal;
        let nouvellesPrevisions;
        try {
            let reponse, resultat;
            if (surNas) {
                resultat = await lirePrevisionsNas(point, controleur.signal, forcer);
            } else {
                const parametres = new URLSearchParams({ lat: point.lat, lon: point.lon });
                reponse = await fetch(URL_SERVEUR_RENDER + "/api/arome/pi/vent?" + parametres, {
                    cache: "no-store", signal: controleur.signal
                });
                resultat = await reponse.json();
            }
            if (selection !== point) return;
            if (resultat.hors_zone) {
                point.horsZone = true;
                viderTableau("Hors de la zone AROME Prévision Immédiate.");
                return;
            }

            const calculEnCours = reponse?.status === 202 || resultat.actualisation_en_cours;
            if (calculEnCours) delaiRequete = intervallePendantCalcul;
            const heureCycle = Date.parse(resultat.modele);
            if ((surNas || reponse.ok) && resultat.succes && Number.isFinite(heureCycle) &&
                Array.isArray(resultat.previsions)) {
                nouvellesPrevisions = resultat.previsions
                    .map(p => ({ ...p, validite: Date.parse(p.date) }))
                    .sort((a, b) => a.validite - b.validite);
                modele.textContent = "Cycle du " + instantParis.format(heureCycle);
                modele.hidden = false;
                message = calculEnCours
                    ? "Nouveau cycle en cours de chargement."
                    : resultat.actualisation_retardee ? "Le dernier cycle disponible est affiché." : "";
            } else {
                message = calculEnCours
                    ? "Les prévisions immédiates sont en cours de calcul."
                    : "Prévisions immédiates indisponibles pour le moment.";
            }
        } catch {
            if (selection === point) message = "Prévisions immédiates indisponibles pour le moment.";
        } finally {
            clearTimeout(limite);
            point.requete = null;
            if (selection === point) {
                point.prochaineRequete = point.relire ? 0 : Date.now() + delaiRequete;
                mettreAJourAffichage(nouvellesPrevisions);
                planifierActualisation();
            }
        }
    }

    function selectionnerPoint(lat, lon, { relire = false } = {}) {
        if (selection?.lat === lat && selection?.lon === lon) {
            if (relire) {
                selection.relire = true;
                selection.prochaineRequete = 0;
                planifierActualisation();
            }
            return;
        }
        selection?.requete?.abort();
        selection = { lat, lon, relire, prochaineRequete: 0, requete: null, horsZone: false };
        viderTableau("Chargement des prévisions immédiates…");
        planifierActualisation();
    }

    section.hidden = false;
    window.selectionnerPointAromePi = selectionnerPoint;
    document.addEventListener("visibilitychange", () => {
        mettreAJourAffichage();
        planifierActualisation();
    });
})();
