"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { essayerDemarrer, traitementEnCours } = require("../traitement-lourd");
const { avecReprises, ErreurHttpPi, publierObjetPi, envoyerDispatchPi } = require("../arome-pi-reseau");
const silencieux = ()=>{};
const erreurHttp = (status, retryAfter=null)=>new ErreurHttpPi({status,headers:{get:()=>retryAfter}},"WCS");

test("reprise du même champ : 5 tentatives, verrou libéré pendant les pauses",async()=>{
    let n=0;
    const delays=[];
    const result=await avecReprises(async()=>{
        const release=essayerDemarrer("arome-pi-vent");
        assert.ok(release);
        try {
            if (++n===1) throw new TypeError("fetch failed",{cause:{code:"ECONNRESET"}});
            if(n===2) throw Object.assign(new Error("timeout"),{name:"TimeoutError"});
            if(n===3) throw erreurHttp(503);
            if(n===4) throw erreurHttp(404);
            return "GRIB";
        } finally {release();}
    },{retry404:true,log:silencieux,pause:async ms=>{
        assert.equal(traitementEnCours(),null);
        const radar=essayerDemarrer("radar"); assert.ok(radar);radar();
        delays.push(ms);
    }});
    assert.equal(result,"GRIB");assert.equal(n,5);assert.deepEqual(delays,[3000,6000,12000,24000]);
});
test("limite de cinq tentatives et pas de redémarrage du cycle",async()=>{
    let n=0;
    await assert.rejects(avecReprises(async()=>{n++;throw new TypeError("fetch failed");},
        {pause:async()=>{},log:silencieux}),/fetch failed/);
    assert.equal(n,5);
});
test("HTTP 429 : respecter Retry-After",async()=>{
    let n=0;const delays=[];
    await avecReprises(async()=>{if(++n===1)throw erreurHttp(429,"9");return 1;},
        {pause:async ms=>delays.push(ms),log:silencieux});
    assert.deepEqual(delays,[9000]);
});
test("pas de reprise 401/403/400, 404 du catalogue ou erreur de décodage",async()=>{
    for(const error of [erreurHttp(401),erreurHttp(403),erreurHttp(400),erreurHttp(404),new Error("GRIB invalide")]){
        let n=0;
        await assert.rejects(avecReprises(async()=>{n++;throw error;},
            {pause:async()=>assert.fail("pause imprévue"),log:silencieux}));
        assert.equal(n,1);
    }
});
test("annulation globale : pas de nouvelle requête ni attente",async()=>{
    const controller=new AbortController();let n=0;
    await assert.rejects(avecReprises(async()=>{
        n++;controller.abort();throw new TypeError("fetch failed");
    },{signal:controller.signal,pause:async()=>assert.fail("pause imprévue"),log:silencieux}),
    {name:"AbortError"});
    assert.equal(n,1);
});
test("publication : gzip exact déposé avant dispatch, modèle et SHA256 conservés",async()=>{
    const gzip=Buffer.from("gzip-test");
    const sha=createHash("sha1").update("blob "+gzip.length+"\0").update(gzip).digest("hex");
    const sha256=createHash("sha256").update(gzip).digest("hex");
    const calls=[];
    const fetcher=async(url,opts)=>{
        calls.push({url,body:JSON.parse(opts.body)});
        return {ok:true,json:async()=>({sha})};
    };
    const objet=await publierObjetPi("secret",gzip,{fetcher});
    await envoyerDispatchPi("secret",{evenement:"arome-pi-production-cache-ready",modele:"2026-12-16T11:00:00Z",objet},{fetcher});
    assert.deepEqual(objet,{sha,sha256});
    assert.ok(calls[0].url.endsWith("/git/blobs"));
    assert.deepEqual(Buffer.from(calls[0].body.content,"base64"),gzip);
    assert.ok(calls[1].url.endsWith("/dispatches"));
    assert.deepEqual(calls[1].body.client_payload,{modele:"2026-12-16T11:00:00Z",sha256,blob_sha:sha});
});
test("refus de publier si l'identifiant Git ne correspond pas au gzip",async()=>{
    await assert.rejects(publierObjetPi("secret",Buffer.from("gzip-test"),
        {fetcher:async()=>({ok:true,json:async()=>({sha:"incorrect"})})}),/inattendu/);
});
