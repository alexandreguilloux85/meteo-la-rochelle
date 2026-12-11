"use strict";

const { jetonSauvegardeArome } = require("./arome-cache-pages");
const URL_DISPATCH = "https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle/dispatches";
const MIN_INTERVAL = 5 * 60 * 1000;

function jetonArpege() {
    return (jetonSauvegardeArome() || process.env.GITHUB_ACTIONS_TOKEN || "").trim();
}

// Le NAS fixe la fréquence de six heures. Render ne fait que transmettre
// un repository_dispatch, comme la publication AROME PI. Les PNG restent sur GitHub.
function installerArpege(app, {service, fetcher = globalThis.fetch, now = Date.now, obtenirJeton = jetonArpege} = {}) {
    if (service !== "production") return;
    let enCours = false;
    let dernierLancement = null;

    app.post("/api/arpege/refresh", async (_req, res) => {
        res.set("Cache-Control", "no-store");
        if (enCours) return res.status(200).json({statut:"en_cours"});
        if (dernierLancement !== null && now() - dernierLancement < MIN_INTERVAL)
            return res.status(200).json({statut:"deja_demande", dernier_lancement:new Date(dernierLancement).toISOString()});

        const token = obtenirJeton();
        if (!token) return res.status(503).json({erreur:"Jeton de publication GitHub absent sur Render."});
        enCours = true;
        try {
            const response = await fetcher(URL_DISPATCH, {
                method:"POST", redirect:"error", signal:AbortSignal.timeout(15000),
                headers:{
                    Authorization:"Bearer " + token,
                    Accept:"application/vnd.github+json",
                    "X-GitHub-Api-Version":"2022-11-28",
                    "Content-Type":"application/json",
                    "User-Agent":"meteo-la-rochelle-arpege"
                },
                body:JSON.stringify({event_type:"arpege-wms-refresh"})
            });
            if (!response.ok)
                return res.status(502).json({erreur:"GitHub dispatch HTTP " + response.status});
            dernierLancement = now();
            return res.status(202).json({statut:"lance", branche:"main"});
        } catch (_error) {
            return res.status(502).json({erreur:"GitHub indisponible. Anciennes cartes conservées."});
        } finally {
            enCours = false;
        }
    });
    app.get("/api/arpege/status", (_req, res) => {
        res.set("Cache-Control", "no-store");
        res.json({branche:"main", intervalle_heures:6, en_cours:enCours,
            dernier_lancement:dernierLancement === null ? null : new Date(dernierLancement).toISOString(),
            jeton_configure:Boolean(obtenirJeton())});
    });
}
module.exports = { installerArpege };
