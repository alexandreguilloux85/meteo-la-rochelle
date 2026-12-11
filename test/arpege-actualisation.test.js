"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {installerArpege} = require("../arpege-actualisation");

function setup({service="production", token="test-token", fetcher, now}={}) {
    const routes={};
    const app={post:(p,f)=>{routes[p]=f;},get:(p,f)=>{routes[p]=f;}};
    installerArpege(app,{service,obtenirJeton:()=>token,fetcher,now});
    return routes;
}
async function call(route) {
    const r={code:200,body:null,set(){},status(code){this.code=code;return this;},json(body){this.body=body;return this;}};
    await route({},r);
    return r;
}
test("production uniquement",()=>assert.deepEqual(setup({service:"test"}),{}));
test("déclenchement repository_dispatch et temporisation",async()=>{
    let time=1000000, n=0;
    const routes=setup({now:()=>time,fetcher:async(url,opts)=>{
        n++;
        assert.equal(url,"https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle/dispatches");
        assert.equal(opts.method,"POST");
        assert.deepEqual(JSON.parse(opts.body),{event_type:"arpege-wms-refresh"});
        assert.equal(opts.headers.Authorization,"Bearer test-token");
        return {ok:true,status:204};
    }});
    const route=routes["/api/arpege/refresh"];
    assert.equal((await call(route)).code,202);
    assert.equal((await call(route)).body.statut,"deja_demande");
    assert.equal(n,1);
    time+=6*3600000;
    assert.equal((await call(route)).code,202);
    assert.equal(n,2);
});
test("absence de jeton : aucun appel",async()=>{
    const r=setup({token:"",fetcher:()=>{throw Error("appel interdit");}});
    assert.equal((await call(r["/api/arpege/refresh"])).code,503);
});
test("échec GitHub : nouvelle tentative possible",async()=>{
    let n=0;
    const r=setup({fetcher:async()=>++n===1?{ok:false,status:403}:{ok:true,status:204}});
    const route=r["/api/arpege/refresh"];
    assert.equal((await call(route)).code,502);
    assert.equal((await call(route)).code,202);
});
test("deux demandes concurrentes : un seul appel",async()=>{
    let finish;
    const r=setup({fetcher:()=>new Promise(resolve=>{finish=resolve;})});
    const route=r["/api/arpege/refresh"], first=call(route);
    assert.equal((await call(route)).body.statut,"en_cours");
    finish({ok:true,status:204});
    assert.equal((await first).code,202);
});
