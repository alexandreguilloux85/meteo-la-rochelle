"use strict";

const { setTimeout: attendre } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const API = "https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle";
const DELAIS = [3000, 6000, 12000, 24000];
const HTTP_TEMPORAIRES = new Set([408, 429, 500, 502, 503, 504]);

class ErreurHttpPi extends Error {
    constructor(reponse, operation) {
        super(operation + " : HTTP " + reponse.status + ".");
        this.status = reponse.status;
        const value = reponse.headers?.get("retry-after");
        const seconds = value && /^\d+$/.test(value) ? Number(value)*1000 :
            value ? Date.parse(value)-Date.now() : 0;
        this.retryAfter = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
    }
}

function temporaire(err, retry404) {
    if (err instanceof ErreurHttpPi) return HTTP_TEMPORAIRES.has(err.status) || (retry404 && err.status === 404);
    if (["TimeoutError","AbortError"].includes(err?.name)) return true;
    const code = err?.cause?.code || err?.code;
    if (["ECONNRESET","ECONNREFUSED","EPIPE","ETIMEDOUT","EAI_AGAIN","ENETUNREACH","UND_ERR_SOCKET",
        "UND_ERR_CONNECT_TIMEOUT","UND_ERR_HEADERS_TIMEOUT","UND_ERR_BODY_TIMEOUT","UND_ERR_RES_CONTENT_LENGTH_MISMATCH"].includes(code)) return true;
    return err instanceof TypeError && /^(fetch failed|terminated|network error)$/i.test(err.message)
        && !/CERT|TLS|SSL/.test(String(code || ""));
}

async function avecReprises(operation, { signal, label = "AROME-PI", retry404 = false,
    delais = DELAIS, pause = (ms, s) => attendre(ms, undefined, {signal:s}), log = console.warn } = {}) {
    for (let i=0; ; i++) {
        signal?.throwIfAborted();
        try { return await operation(); }
        catch (err) {
            signal?.throwIfAborted();
            if (!temporaire(err, retry404) || i >= delais.length) throw err;
            const ms = Math.max(delais[i], err.retryAfter || 0);
            if (ms > 120000) throw err;
            log(label + " : " + err.message + " ; tentative " + (i+1) + "/" +
                (delais.length+1) + " échouée, reprise dans " + ms/1000 + " s.");
            await pause(ms, signal);
        }
    }
}

async function github(jeton, chemin, body, { fetcher = globalThis.fetch, signal, ...opts } = {}) {
    return avecReprises(async () => {
        const timeout = AbortSignal.timeout(20000);
        const r = await fetcher(API + chemin, {
            method:"POST", redirect:"error", signal:signal ? AbortSignal.any([signal,timeout]) : timeout,
            headers:{Authorization:"Bearer "+jeton, Accept:"application/vnd.github+json",
                "X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json",
                "User-Agent":"meteo-la-rochelle-arome-pi"},
            body:JSON.stringify(body)
        });
        if (!r.ok) {
            await r.body?.cancel().catch(()=>{});
            throw new ErreurHttpPi(r,"GitHub");
        }
        return chemin === "/git/blobs" ? await r.json() : null;
    }, {signal,label:"AROME-PI GitHub",delais:[3000,6000],...opts});
}

async function publierObjetPi(jeton, compresse, options = {}) {
    if (!Buffer.isBuffer(compresse) || !compresse.length || compresse.length > 512*1024)
        throw new Error("Gzip AROME-PI hors limite.");
    const sha256 = createHash("sha256").update(compresse).digest("hex");
    const shaGit = createHash("sha1").update("blob "+compresse.length+"\0").update(compresse).digest("hex");
    const resultat = await github(jeton, "/git/blobs",
        {content:compresse.toString("base64"),encoding:"base64"},options);
    if (resultat?.sha !== shaGit) throw new Error("Identifiant de l'objet Git AROME-PI inattendu.");
    return {sha:shaGit,sha256};
}

async function envoyerDispatchPi(jeton, {evenement,modele,objet}, options = {}) {
    return github(jeton,"/dispatches",{event_type:evenement,
        client_payload:{modele,sha256:objet.sha256,blob_sha:objet.sha}},options);
}
module.exports={avecReprises,ErreurHttpPi,publierObjetPi,envoyerDispatchPi};
