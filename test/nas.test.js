const { test } = require("node:test");
const assert = require("node:assert/strict");
const { calculerPrevisionsAromeNavigateur } = require("../public/arome-calcul-point");

function cycle(n, pas) {
    const grille = { Ni: 2, Nj: 2, latitude_depart: 47, longitude_depart: -2,
        resolution_latitude: 2, resolution_longitude: 2 };
    const champ = x => ({ grille, valeurs: [x - 1, x, x, x + 1] });
    return {
        modele: "2026-12-14T03:00:00Z", zone: { latMin: 45, latMax: 47, lonMin: -2, lonMax: 0 },
        previsions: Array.from({ length: n }, (_, i) => ({
            seconde: (i + 1) * pas, U: champ(3), V: champ(4), RAFALE: champ(8)
        }))
    };
}

test("le calcul AROME horaire garde les 51 échéances", () => {
    const { previsions } = calculerPrevisionsAromeNavigateur(cycle(51, 3600), 46, -1);
    assert.equal(previsions.length, 51);
    assert.equal(previsions[50].echeance, "H+51");
    assert.equal(previsions[0].vitesse, 5);
});

test("le calcul local AROME PI couvre 6 heures par pas de 15 minutes", () => {
    const cache = cycle(24, 900);
    const options = { pasSecondes: 900, horizonSecondes: 21600 };
    const { previsions } = calculerPrevisionsAromeNavigateur(cache, 46, -1, options);
    assert.equal(previsions.length, 24);
    assert.equal(previsions[0].date, "2026-12-14T03:15:00.000Z");
    assert.equal(previsions[23].date, "2026-12-14T09:00:00.000Z");
    assert.ok(previsions.every(p => p.vitesse === 5 && p.rafale === 8 && p.direction === 216.9));
    assert.throws(() => calculerPrevisionsAromeNavigateur(cache, 48, -1, options), /hors de la zone/);
    assert.throws(() => calculerPrevisionsAromeNavigateur(cache, 46, -1, {pasSecondes: 0}), /invalide/);
});
