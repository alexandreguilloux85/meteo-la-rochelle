"use strict";

// Déclenchement public, limité à ce workflow et cette branche. Aucun PNG ne transite ici.
const LIMIT = 50;
const WORKFLOW = "https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle/actions/workflows/441358040";
const REF = "Test_fonction";
const COOLDOWN = 30_000;

function jourParis(now) {
    const parts = new Intl.DateTimeFormat("en-CA", {timeZone:"Europe/Paris",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(now));
    const get = type => parts.find(p => p.type === type).value;
    const jour = [get("year"),get("month"),get("day")].join("-");
    const midnight = Date.parse(jour + "T00:00:00Z");
    // À 00:00 UTC, la France est encore dans le même décalage qu'à minuit local, même aux changements d'heure.
    const tz = new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Paris",timeZoneName:"shortOffset"}).formatToParts(new Date(midnight)).find(p => p.type === "timeZoneName").value;
    const offset = Number(tz.replace("GMT",""));
    return {jour, depuis:new Date(midnight-offset*3600000).toISOString()};
}

function creerDeclencheurArpege({token, origine, fetcher=globalThis.fetch, now=Date.now}={}) {
    let busy = false, day = "", accepted = 0, last = -Infinity;
    return async function(req,res) {
        res.set("Cache-Control","no-store");
        // Le NAS et les clients HTTP peuvent appeler sans Origin. Le quota est global.
        const requestOrigin = req.get("origin");
        if (requestOrigin && requestOrigin !== origine) return res.status(403).json({erreur:"Origine non autorisée."});
        if (!token) return res.status(503).json({erreur:"Déclenchement ARPEGE non configuré sur Render."});
        const t = now(), d = jourParis(t);
        if (day !== d.jour) {day=d.jour;accepted=0;}
        const quota = n => ({demandes:n,limite:LIMIT,restantes:Math.max(0,LIMIT-n),jour:d.jour});
        if (accepted >= LIMIT) return res.status(429).json({erreur:"Limite ARPEGE de 50 demandes par jour atteinte.",...quota(accepted)});
        if (busy || t-last<COOLDOWN) {
            res.set("Retry-After","30");
            return res.status(429).json({erreur:"Une demande ARPEGE vient d'être envoyée. Réessaie dans 30 secondes."});
        }
        busy=true;
        last=t;
        const headers = {Authorization:"Bearer "+token,Accept:"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"};
        try {
            // Le compteur GitHub inclut également les déclenchements directs depuis le NAS et survit aux redémarrages de Render.
            const query = new URLSearchParams({branch:REF,event:"workflow_dispatch",created:">="+d.depuis,per_page:"1"});
            const read = await fetcher(WORKFLOW+"/runs?"+query,{headers,signal:AbortSignal.timeout(10000),redirect:"error"});
            if (!read.ok) throw new Error("Lecture du quota GitHub : HTTP "+read.status);
            const result = await read.json();
            if (!Number.isSafeInteger(result.total_count) || result.total_count<0) throw new Error("Compteur GitHub invalide");
            accepted = Math.max(accepted,result.total_count);
            if (accepted>=LIMIT) return res.status(429).json({erreur:"Limite ARPEGE de 50 demandes par jour atteinte.",...quota(accepted)});
            const launch = await fetcher(WORKFLOW+"/dispatches", {
                method:"POST",headers:{...headers,"Content-Type":"application/json"},
                body:JSON.stringify({ref:REF,return_run_details:true}),
                signal:AbortSignal.timeout(15000),redirect:"error"
            });
            if (!launch.ok) throw new Error("Déclenchement GitHub : HTTP "+launch.status);
            accepted++;
            // La réponse 204 historique est également un succès.
            const data = launch.status===200 ? await launch.json().catch(()=>null) : null;
            return res.status(202).json({succes:true,...quota(accepted),
                message:"Récupération ARPEGE demandée à GitHub. Les anciennes cartes restent disponibles.",
                run_id:Number.isSafeInteger(data?.workflow_run_id)?data.workflow_run_id:null});
        } catch(error) {
            // Ne jamais afficher de données de réponse ou de jeton GitHub.
            return res.status(502).json({erreur: /^Lecture du quota GitHub : HTTP |^Déclenchement GitHub : HTTP |^Compteur GitHub invalide$/.test(error.message) ? error.message : "GitHub indisponible ; anciennes cartes conservées."});
        } finally {busy=false;}
    };
}
module.exports={creerDeclencheurArpege,jourParis};
