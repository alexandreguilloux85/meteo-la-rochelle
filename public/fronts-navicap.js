/* Bulletin externe : aucun téléchargement tant que le panneau reste fermé. */
(() => {
    "use strict";

    const panneau = document.getElementById("frontsNavicap");
    const image = document.getElementById("frontsImage");
    const apercu = document.getElementById("frontsAgrandir");
    const statut = document.getElementById("frontsStatut");
    const dialogue = document.getElementById("frontsDialogue");
    const dialogueImage = document.getElementById("frontsDialogueImage");

    if (!panneau || !image || !apercu || !statut || !dialogue || !dialogueImage) return;

    let chargement = false;
    let charge = false;

    function charger() {
        if (!panneau.open || chargement || charge) return;
        chargement = true;
        statut.textContent = "Chargement du bulletin…";
        // Respecter le cache HTTP de la source ; une nouvelle page relance le chargement.
        image.src = apercu.href;
    }

    image.addEventListener("load", () => {
        chargement = false;
        charge = true;
        apercu.hidden = false;
        statut.textContent = "Cliquer sur le bulletin pour l’agrandir.";
    });

    image.addEventListener("error", () => {
        chargement = false;
        charge = false;
        apercu.hidden = true;
        image.removeAttribute("src");
        statut.textContent = "Bulletin indisponible. Réessayer en rouvrant le panneau ou ouvrir le bulletin original.";
    });

    panneau.addEventListener("toggle", charger);
    charger();

    apercu.addEventListener("click", (event) => {
        // Le lien original reste utilisable si les dialogues natifs sont indisponibles.
        if (!charge || typeof dialogue.showModal !== "function" || event.ctrlKey ||
            event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        event.preventDefault();
        dialogueImage.appendChild(image);
        dialogue.showModal();
        dialogueImage.scrollTop = 0;
        dialogueImage.scrollLeft = 0;
    });

    dialogue.addEventListener("close", () => {
        // Réutiliser la même image : pas de deuxième téléchargement pour l’agrandissement.
        apercu.appendChild(image);
        apercu.focus();
    });
})();
