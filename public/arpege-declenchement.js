"use strict";
const tokenInput = document.getElementById("token");
const launch = document.getElementById("launch");
const status = document.getElementById("status");
const repo = "alexandreguilloux85/meteo-la-rochelle";
const endpoint = "https://api.github.com/repos/" + repo + "/actions/workflows/test-arpege-wms.yml/dispatches";
let busy = false;
tokenInput.addEventListener("input", () => { launch.disabled = busy || !tokenInput.value.trim(); });
launch.addEventListener("click", async () => {
    if (busy) return;
    const token = tokenInput.value.trim();
    if (!token) return;
    busy = true;
    launch.disabled = true;
    tokenInput.value = "";
    status.textContent = "Demande à GitHub…";
    try {
        const response = await fetch(endpoint, {
            method: "POST",
            headers: {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "Content-Type":"application/json", "X-GitHub-Api-Version":"2022-11-28"},
            body: JSON.stringify({ref:"Test_fonction", return_run_details:true}),
            credentials:"omit", cache:"no-store", redirect:"error", signal:AbortSignal.timeout(20000)
        });
        if (!response.ok) throw new Error("GitHub HTTP " + response.status + " — vérifier le jeton et sa permission Actions.");
        const info = response.status === 200 ? await response.json() : null;
        if (Number.isSafeInteger(info?.workflow_run_id)) {
            document.getElementById("run").href = "https://github.com/" + repo + "/actions/runs/" + info.workflow_run_id;
        }
        status.textContent = "Demande acceptée par GitHub. Les anciennes cartes restent disponibles jusqu'à la publication des nouvelles.";
    } catch (error) {
        status.textContent = error.message || "Impossible de joindre GitHub.";
    } finally {
        busy = false;
        launch.disabled = !tokenInput.value.trim();
    }
});
