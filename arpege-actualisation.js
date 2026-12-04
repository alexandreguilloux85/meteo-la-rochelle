"use strict";

const { jetonSauvegardeArome } = require("./arome-cache-pages");
const API = "https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle/actions";
const WORKFLOW = "test-arpege-wms.yml";
const SIX_HOURS = 6 * 60 * 60 * 1000;

function installerArpege(app, {service, fetcher = globalThis.fetch, now = Date.now} = {}) {
    if (!["test","production"].includes(service)) return;
    const ref = service === "test" ? "Test_fonction" : "main";
    let enCours = false;
    let dernierLancement = 0;
    let dernierRun = null;

    async function github(token, url, method = "GET", data) {
        return fetcher(url, {
            method, redirect:"error", signal:AbortSignal.timeout(15000),
            headers:{Authorization:"Bearer "+token, Accept:"application/vnd.github+json",
                "X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json",
                "User-Agent":"meteo-la-rochelle-arpege"},
            ...(data ? {body:JSON.stringify(data)} : {})
        });
    }

    app.post("/api/arpege/refresh", async (_req,res) => {
        res.set("Cache-Control","no-store");
        if (enCours) return res.status(200).json({statut:"en_cours"});
        if (dernierLancement && now()-dernierLancement < SIX_HOURS-60_000)
            return res.status(200).json({statut:"deja_demande", dernier_lancement:new Date(dernierLancement).toISOString()});

        // Même coffre de secrets que AROME PI ; un jeton Actions dédié peut être utilisé si nécessaire.
        const token = (process.env.GITHUB_ACTIONS_TOKEN || process.env.GITHUB_ARPEGE_ACTIONS_TOKEN || jetonSauvegardeArome()).trim();
        if (!token) return res.status(503).json({erreur:"Jeton GitHub absent sur Render."});
        enCours = true;
        try {
            // Le workflow utilise sa propre limite quotidienne persistante.
            const launch = await github(token, API+"/workflows/"+WORKFLOW+"/dispatches","POST",{ref});
            if (launch.ok) {
                dernierLancement = now();
                return res.status(202).json({statut:"lance",branche:ref});
            }
            // GitHub exige la présence de workflow_dispatch sur la branche par défaut.
            // Pendant le test uniquement, relancer le plus récent run de la branche test.
            if (service === "test" && [404,422].includes(launch.status)) {
                const list = await github(token, API+"/workflows/441358040/runs?branch=Test_fonction&per_page=5");
                if (!list.ok) return res.status(502).json({erreur:"Lecture GitHub HTTP "+list.status});
                const {workflow_runs:runs} = await list.json();
                const run = runs?.[0];
                if (!run || run.head_branch !== ref || !Number.isSafeInteger(run.id))
                    return res.status(502).json({erreur:"Aucun workflow de test à relancer."});
                if (run.status !== "completed") return res.status(200).json({statut:"en_cours",run_id:run.id});
                if (now()-Date.parse(run.created_at)>29*86400000)
                    return res.status(503).json({erreur:"Exécution de test trop ancienne. Relancer le workflow depuis GitHub."});
                const rerun = await github(token, API+"/runs/"+run.id+"/rerun","POST");
                if (!rerun.ok) return res.status(502).json({erreur:"Relance GitHub HTTP "+rerun.status+" ; vérifier la permission Actions écriture."});
                dernierRun = run.id;
                dernierLancement = now();
                return res.status(202).json({statut:"lance",branche:ref,run_id:dernierRun});
            }
            return res.status(502).json({erreur:"GitHub HTTP "+launch.status+" ; vérifier la permission Actions écriture."});
        } catch (_error) {
            return res.status(502).json({erreur:"GitHub indisponible. Anciennes cartes conservées."});
        } finally {enCours=false;}
    });
    app.get("/api/arpege/status", (_req,res) => {
        res.set("Cache-Control","no-store");
        res.json({branche:ref,intervalle_heures:6,en_cours:enCours,dernier_lancement:dernierLancement?new Date(dernierLancement).toISOString():null,run_id:dernierRun,
            jeton_configure:Boolean(process.env.GITHUB_ACTIONS_TOKEN || process.env.GITHUB_ARPEGE_ACTIONS_TOKEN || jetonSauvegardeArome())});
    });
}
module.exports={installerArpege};
