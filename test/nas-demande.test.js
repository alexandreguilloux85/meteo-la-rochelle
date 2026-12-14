const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const app = fs.readFileSync(path.join(__dirname, "../public/app.js"), "utf8")
    .split("\ndemarrerApplication();")[0];
const origine = "http://192.168.1.12:8081";
const service = "http://192.168.1.12:8787/api/";
const attente = () => new Promise(resolve => setImmediate(resolve));

function page({ nas = true, dynamique = true } = {}) {
    const appels = [];
    const elements = {};
    const donnees = new Map();
    const date = new Date(Date.now() - 60000).toISOString();
    const simulation = { panne: false, code: 200, source: "verifie" };
    function element(id) {
        return elements[id] ??= {
            textContent: "", style: {}, dataset: {},
            addEventListener(evt, fn) { this[evt] = fn; }
        };
    }
    element("stationObservations").value = "17300009";
    const g = vm.createContext({
        window: { location: new URL(origine) },
        URL, URLSearchParams, AbortController, setTimeout, clearTimeout,
        console: { log() {}, warn() {}, error() {} },
        document: {
            baseURI: origine + "/", documentElement: { hasAttribute: () => nas },
            querySelector: () => dynamique ? { content: "8787" } : null,
            querySelectorAll: () => [], getElementById: element, addEventListener() {}
        },
        localStorage: { getItem: k => donnees.get(k) ?? null, setItem: (k, v) => donnees.set(k, v) },
        async fetch(url, options) {
            appels.push(url.href);
            const api = url.port === "8787";
            if (api && simulation.panne) throw new Error("Hors ligne");
            const corps = url.pathname.includes("radar")
                ? { date, tile_size: 256, zoom_min: 4, zoom_max: 9 }
                : [{ validity_time: date, ff: 5, dd: 180 }];
            return new Response(JSON.stringify(corps), {
                status: api ? simulation.code : 200,
                headers: { "X-Meteo-Cache": simulation.source }
            });
        }
    });
    vm.runInContext(app, g);
    vm.runInContext("creerGraphiques = actualiserFlecheVentStation = () => {};" +
        "appliquerMetadataRadar = m => afficherDateRadar(m.date);", g);
    return { g, element, simulation, appels };
}

test("ouverture, changement de station et clics demandent les bonnes sources", async () => {
    const { g, element, appels } = page();
    await g.chargerDonnees();
    assert.equal(element("ventActuel").textContent, "9.7");
    element("stationObservations").value = "85163001";
    element("stationObservations").change();
    await attente();
    const bouton = {};
    await g.actualiserDepuisInterface("observations", bouton);
    assert.equal(bouton.disabled, false);
    assert.match(element("workflowTriggerStatus").textContent, /pas de nouvelle mesure/);
    element("afficherRadar").checked = false;
    assert.equal(await g.chargerRadar(), false);
    element("afficherRadar").checked = true;
    await g.chargerRadar();
    await g.actualiserDepuisInterface("radar", bouton);
    assert.match(element("workflowTriggerStatus").textContent, /pas de nouveau radar/);
    assert.deepEqual(appels, [
        service + "observations?id_station=17300009",
        service + "observations?id_station=85163001",
        service + "observations?id_station=85163001&refresh=1",
        service + "radar/metadata", service + "radar/metadata?refresh=1"
    ]);
});

test("une panne conserve le dernier affichage et ne simule pas un succès manuel", async () => {
    const { g, element, simulation, appels } = page();
    simulation.source = "secours";
    await g.chargerDonnees();
    assert.match(element("miseAJour").textContent, /copie de secours/);
    simulation.panne = true;
    element("ventActuel").textContent = "";
    const chargement = g.chargerDonnees();
    assert.equal(element("ventActuel").textContent, "9.7"); // cache avant la réponse
    await chargement;
    assert.equal(appels.at(-1), origine + "/data/observations-17300009.json");
    await g.chargerRadar();
    assert.equal(appels.at(-1), origine + "/data/radar.json");
    assert.match(element("radarMiseAJour").textContent, /copie de secours/);
    await g.actualiserDepuisInterface("observations", {});
    assert.match(element("workflowTriggerStatus").textContent, /impossible/);
    assert.equal(appels.at(-1), service + "observations?id_station=17300009&refresh=1");
    simulation.panne = false;
    simulation.code = 502;
    await g.actualiserDepuisInterface("radar", {});
    assert.match(element("workflowTriggerStatus").textContent, /impossible/);
    assert.equal(appels.at(-1), service + "radar/metadata?refresh=1");
});

test("les modes statique et Render conservent leurs chemins", async () => {
    for (const nas of [true, false]) {
        const { g, appels } = page({ nas, dynamique: false });
        await g.chargerDonnees(true);
        await g.chargerRadar(true);
        assert.deepEqual(appels, nas ? [
            origine + "/data/observations-17300009.json?refresh=1",
            origine + "/data/radar.json?refresh=1"
        ] : [
            origine + "/api/observations?id_station=17300009&refresh=1",
            origine + "/api/radar/metadata?refresh=1"
        ]);
    }
});
