const assert = require("node:assert/strict");
const test = require("node:test");
const { creerRouteMarees } = require("../marees");

test("les prévisions de marée utilisent un cache par port", async t => {
    const ancienneCle = process.env.API_MAREE_KEY;
    process.env.API_MAREE_KEY = "cle-de-test";
    t.after(() => {
        if (ancienneCle === undefined) delete process.env.API_MAREE_KEY;
        else process.env.API_MAREE_KEY = ancienneCle;
    });

    const hauteursParPort = new Map([
        ["la-rochelle-pallice", 2], ["les-sables-d-olonne", 3], ["pornic", 4]
    ]);
    const fetch = t.mock.method(globalThis, "fetch", async url => {
        const hauteur = hauteursParPort.get(url.searchParams.get("site"));
        assert.ok(hauteur);
        assert.equal(url.searchParams.get("tz"), "Europe/Paris");
        const data = url.pathname === "/water-levels" ? [
            { time: "2026-11-29T10:00:00+01:00", height: hauteur },
            { time: "2026-11-29T10:10:00+01:00", height: hauteur + 1 }
        ] : [{ date: "2026-11-29", extrema: [{ time: "10:10", type: "PM", height: hauteur + 1 }] }];
        return Response.json({ data });
    });
    const route = creerRouteMarees();
    async function demander(query) {
        const reponse = {
            code: 200,
            set() {},
            status(code) { this.code = code; return this; },
            json(donnees) { this.donnees = donnees; }
        };
        await route({ query }, reponse);
        return reponse;
    }

    const [defaut, sables, pornic, reponseDouble] = await Promise.all([
        demander({}), demander({ port: "les-sables-d-olonne" }),
        demander({ port: "pornic" }), demander({ port: "pornic" })
    ]);
    assert.deepEqual([defaut, sables, pornic, reponseDouble].map(r => r.donnees.hauteurs[0].height), [2, 3, 4, 4]);
    assert.deepEqual([defaut, sables, pornic].map(r => r.donnees.extrema[0].height), [3, 4, 5]);
    assert.deepEqual((await demander({ port: "la-rochelle-pallice" })).donnees, defaut.donnees);
    assert.equal((await demander({ port: "pornichet" })).code, 400);
    assert.equal((await demander({ port: ["pornic", "la-rochelle-pallice"] })).code, 400);
    assert.equal(fetch.mock.callCount(), 6);
});
