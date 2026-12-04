// ARPEGE WMS : images indépendantes du serveur Render et des calculs AROME.
(function () {
    "use strict";
    const BASE = "https://raw.githubusercontent.com/alexandreguilloux85/meteo-la-rochelle/arpege-wms-test-data/";
    const ZOOM = 5;
    window.initialiserCouchesArpege = function (map) {
        const controls = {vent: document.getElementById("afficherVentArpege"), pression: document.getElementById("afficherPressionArpege")};
        const status = document.getElementById("arpegeWmsStatut");
        const zoomButton = document.getElementById("arpegeZoom");
        if (!status || !controls.vent || !controls.pression || !zoomButton) return;
        for (const [kind, z] of [["vent", 370], ["pression", 380]]) {
            const pane = map.createPane("arpegeWms-" + kind);
            pane.style.zIndex = z;
            pane.style.pointerEvents = "none";
        }
        let metadata = null, pending = null, loadedAt = 0, revision = 0;
        const layers = {}, urls = {};
        const failures = new Set();
        const active = kind => map.getZoom() === ZOOM && controls[kind].checked;
        function remove(kind) {
            if (layers[kind] && map.hasLayer(layers[kind])) map.removeLayer(layers[kind]);
        }
        function date(value) {
            return new Date(value).toLocaleString("fr-FR", {timeZone:"Europe/Paris", day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"});
        }
        function valid(m) {
            return m?.zoom === ZOOM && m?.source === "Météo-France" &&
                Number.isFinite(Date.parse(m.modele)) && Number.isFinite(Date.parse(m.validite)) &&
                JSON.stringify(m.bounds) === "[[35,-30],[60,15]]" &&
                Object.keys(controls).every(k => typeof m.layers?.[k]?.file === "string" &&
                    new RegExp("^snapshots/[0-9TZ-]+/" + k + "\\.png$").test(m.layers[k].file));
        }
        async function getMetadata() {
            if (metadata && Date.now() - loadedAt < 5 * 60 * 1000) return metadata;
            if (!pending) pending = (async () => {
                const response = await fetch(BASE + "metadata.json", {cache:"no-cache", signal:AbortSignal.timeout(10000)});
                if (!response.ok) throw new Error("HTTP " + response.status);
                const next = await response.json();
                if (!valid(next)) throw new Error("Métadonnées ARPEGE invalides");
                metadata = next;
                loadedAt = Date.now();
                return next;
            })().finally(() => { pending = null; });
            return pending;
        }
        function displayStatus(m) {
            const age = Date.now() - Date.parse(m.validite);
            status.textContent = "ARPEGE · validité " + date(m.validite) + " (modèle " + date(m.modele) + ")" +
                (age > 6 * 3600000 ? " · carte ancienne" : "") +
                (failures.size ? " · image indisponible : " + [...failures].join(", ") : "");
        }
        async function update() {
            const ticket = ++revision;
            for (const kind of Object.keys(controls)) if (!active(kind)) remove(kind);
            const wanted = Object.keys(controls).filter(active);
            if (!wanted.length) {
                status.textContent = map.getZoom() === ZOOM ? "ARPEGE : couches désactivées" : "ARPEGE disponible au zoom 5";
                return;
            }
            status.textContent = "Chargement ARPEGE…";
            let m;
            try { m = await getMetadata(); }
            catch (err) {
                if (ticket === revision) status.textContent = "ARPEGE indisponible (" + err.message + ")";
                return;
            }
            if (ticket !== revision) return;
            for (const kind of wanted) {
                if (!active(kind)) continue;
                const url = BASE + m.layers[kind].file;
                if (urls[kind] !== url || failures.has(kind)) {
                    remove(kind);
                    failures.delete(kind);
                    const layer = L.imageOverlay(url, m.bounds, {pane:"arpegeWms-" + kind, interactive:false, opacity:1, alt:kind === "vent" ? "Vent ARPEGE à 10 m" : "Isobares ARPEGE"});
                    layers[kind] = layer;
                    urls[kind] = url;
                    layer.on("error", () => { if (layers[kind] === layer && active(kind)) {failures.add(kind); displayStatus(m);} });
                    layer.on("load", () => { if (layers[kind] === layer && active(kind)) {failures.delete(kind); displayStatus(m);} });
                }
                if (!map.hasLayer(layers[kind])) layers[kind].addTo(map);
            }
            displayStatus(m);
        }
        map.on("zoomend", update);
        Object.values(controls).forEach(control => control.addEventListener("change", update));
        zoomButton.addEventListener("click", () => map.setZoom(ZOOM));
        update();
    };
})();
