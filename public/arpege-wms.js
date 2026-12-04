// ARPEGE WMS : images indépendantes du serveur Render et des calculs AROME.
(function () {
    "use strict";
    const BASE = "https://raw.githubusercontent.com/alexandreguilloux85/meteo-la-rochelle/arpege-wms-test-data/";
    const ZOOM = 5;
    window.initialiserCouchesArpege = function (map) {
        const controls = {vent: document.getElementById("afficherVentArpege"), pression: document.getElementById("afficherPressionArpege")};
        const status = document.getElementById("arpegeWmsStatut");
        const zoomButton = document.getElementById("arpegeZoom");
        const range = document.getElementById("arpegeEcheance");
        const previous = document.getElementById("arpegePrecedente");
        const next = document.getElementById("arpegeSuivante");
        const output = document.getElementById("arpegeEcheanceTexte");
        if (![status, controls.vent, controls.pression, zoomButton, range, previous, next, output].every(Boolean)) return;
        for (const [kind, z] of [["vent", 370], ["pression", 380]]) {
            const pane = map.createPane("arpegeWms-" + kind);
            pane.style.zIndex = z;
            pane.style.pointerEvents = "none";
        }
        let metadata = null, pending = null, loadedAt = 0, revision = 0, selectedDate = null;
        const layers = {}, urls = {};
        const failures = new Set(), loading = new Set();
        const active = kind => map.getZoom() === ZOOM && controls[kind].checked;
        const enabled = () => Object.keys(controls).some(active);
        function remove(kind) {
            if (layers[kind] && map.hasLayer(layers[kind])) map.removeLayer(layers[kind]);
            failures.delete(kind);
            loading.delete(kind);
        }
        function date(value) {
            return new Date(value).toLocaleString("fr-FR", {timeZone:"Europe/Paris", day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"});
        }
        function validEntry(e) {
            return Number.isFinite(Date.parse(e?.validite)) &&
                Object.keys(controls).every(k => typeof e.layers?.[k]?.file === "string" &&
                    new RegExp("^snapshots/[0-9TZ-]+/" + k + "\\.png$").test(e.layers[k].file));
        }
        function normalize(m) {
            if (m?.zoom !== ZOOM || m?.source !== "Météo-France" ||
                !Number.isFinite(Date.parse(m.modele)) || JSON.stringify(m.bounds) !== "[[35,-30],[60,15]]")
                throw new Error("Métadonnées ARPEGE invalides");
            // Compatibilité avec le premier test (une seule échéance).
            const entries = Array.isArray(m.echeances) ? m.echeances : [{validite:m.validite,layers:m.layers}];
            if (!entries.length || entries.length > 17 || !entries.every(validEntry) ||
                entries.some((e,i) => i && Date.parse(e.validite) <= Date.parse(entries[i-1].validite)))
                throw new Error("Échéances ARPEGE invalides");
            return {...m, echeances:entries};
        }
        async function getMetadata() {
            if (metadata && Date.now() - loadedAt < 5 * 60 * 1000) return metadata;
            if (!pending) pending = (async () => {
                const response = await fetch(BASE + "metadata.json", {cache:"no-cache", signal:AbortSignal.timeout(10000)});
                if (!response.ok) throw new Error("HTTP " + response.status);
                metadata = normalize(await response.json());
                loadedAt = Date.now();
                return metadata;
            })().finally(() => { pending = null; });
            return pending;
        }
        function syncControls() {
            const entries = metadata?.echeances || [];
            const index = Math.max(0, entries.findIndex(e => e.validite === selectedDate));
            range.max = String(Math.max(0, entries.length - 1));
            range.value = String(index);
            range.disabled = !enabled() || entries.length < 2;
            previous.disabled = range.disabled || index === 0;
            next.disabled = range.disabled || index >= entries.length-1;
            output.textContent = entries[index] && enabled() ? date(entries[index].validite) + " (heure locale)" : "Activer une couche au zoom 5";
            range.setAttribute("aria-valuetext", output.textContent);
        }
        function displayStatus(m,e) {
            if (!enabled() || selectedDate !== e.validite) return;
            const age = Date.now() - Date.parse(e.validite);
            status.textContent = "ARPEGE · validité " + date(e.validite) + " (modèle " + date(m.modele) + ")" +
                (age > 6 * 3600000 ? " · carte ancienne" : "") +
                (loading.size ? " · chargement…" : "") +
                (failures.size ? " · image indisponible : " + [...failures].join(", ") : "");
        }
        async function update() {
            const ticket = ++revision;
            for (const kind of Object.keys(controls)) if (!active(kind)) remove(kind);
            const wanted = Object.keys(controls).filter(active);
            if (!wanted.length) {
                status.textContent = map.getZoom() === ZOOM ? "ARPEGE : couches désactivées" : "ARPEGE disponible au zoom 5";
                syncControls();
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
            const entries = m.echeances;
            if (!entries.some(e => e.validite === selectedDate)) {
                const target = selectedDate ? Date.parse(selectedDate) : Date.now();
                selectedDate = entries.reduce((a,b) => Math.abs(Date.parse(b.validite)-target) < Math.abs(Date.parse(a.validite)-target) ? b:a).validite;
            }
            const e = entries.find(e => e.validite === selectedDate);
            syncControls();
            for (const kind of wanted) {
                if (!active(kind)) continue;
                const url = BASE + e.layers[kind].file;
                if (urls[kind] !== url || failures.has(kind)) {
                    remove(kind);
                    loading.add(kind);
                    const layer = L.imageOverlay(url, m.bounds, {pane:"arpegeWms-" + kind, interactive:false, opacity:1, alt:kind === "vent" ? "Vent ARPEGE à 10 m" : "Isobares ARPEGE"});
                    layers[kind] = layer;
                    urls[kind] = url;
                    layer.on("error", () => { if (layers[kind] === layer && active(kind)) {loading.delete(kind); failures.add(kind); displayStatus(m,e);} });
                    layer.on("load", () => { if (layers[kind] === layer && active(kind)) {loading.delete(kind); failures.delete(kind); displayStatus(m,e);} });
                }
                if (!map.hasLayer(layers[kind])) layers[kind].addTo(map);
            }
            displayStatus(m,e);
        }
        function choose(index) {
            if (!enabled() || !metadata?.echeances[index]) return;
            selectedDate = metadata.echeances[index].validite;
            syncControls();
            update();
        }
        // Le déplacement du curseur ne déclenche aucun téléchargement intermédiaire.
        range.addEventListener("input", () => {
            const e = metadata?.echeances[Number(range.value)];
            if (e) {
                output.textContent = date(e.validite) + " (heure locale)";
                range.setAttribute("aria-valuetext", output.textContent);
            }
        });
        range.addEventListener("change", () => choose(Number(range.value)));
        previous.addEventListener("click", () => choose(Number(range.value)-1));
        next.addEventListener("click", () => choose(Number(range.value)+1));
        const refreshButton = document.getElementById("actualiserArpege");
        refreshButton?.addEventListener("click", async () => {
            const general = document.getElementById("workflowTriggerStatus");
            if (!general) return;
            refreshButton.disabled = true;
            general.dataset.action = "arpege";
            general.textContent = "Demande ARPEGE en cours…";
            try {
                const response = await fetch("/api/refresh-arpege", {
                    method:"POST", cache:"no-store", signal:AbortSignal.timeout(30000)
                });
                const data = await response.json();
                if (general.dataset.action !== "arpege") return;
                const count = Number.isInteger(data.demandes) ? " (" + data.demandes + "/" + data.limite + " demandes aujourd’hui)" : "";
                general.textContent = (response.ok && data.succes ? data.message : data.erreur || "Actualisation ARPEGE impossible.") + count;
                if (response.ok && data.succes) {
                    loadedAt = 0;
                    // Contrôle au retour sur la page ou au changement d'échéance ; aucun polling supplémentaire.
                    if (enabled()) update();
                }
            } catch (error) {
                if (general.dataset.action === "arpege") general.textContent = "Déclenchement ARPEGE indisponible. Anciennes cartes conservées.";
            } finally { refreshButton.disabled = false; }
        });
        window.addEventListener("focus", () => {
            if (enabled()) { loadedAt = 0; update(); }
        });
        map.on("zoomend", update);
        Object.values(controls).forEach(control => control.addEventListener("change", update));
        zoomButton.addEventListener("click", () => map.setZoom(ZOOM));
        update();
    };
})();
