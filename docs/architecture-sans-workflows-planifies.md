# Architecture météo sans workflows planifiés

## Objectif

Aucun workflow GitHub Actions planifié n'est nécessaire pour actualiser les données.
Le seul workflow automatique nécessaire est `Publish website`, déclenché par
une modification du site sur `main` ou par une demande de déploiement envoyée
par Render après publication d'un nouveau cache AROME.

## Circulation des données

- **Radar** : Render récupère la mosaïque Météo-France, la conserve en mémoire et
  sert `/api/radar/metadata` et `/api/radar/tiles/{z}/{x}/{y}.png` aux navigateurs.
  Le cache des PNG et celui des coordonnées géographiques sont limités en taille.
  Aucune publication de tuiles sur GitHub n'est requise.
- **Observations** : `/api/observations` garde les mesures pendant cinq minutes
  sur Render et conserve le dernier résultat si l'API Météo-France échoue.
  Le navigateur possède son propre cache de secours.
- **AROME** : le serveur Render consulte le WCS (temporairement, avant migration
  envisagée vers DPPaquetAROME), télécharge et décode les échéances puis ne
  valide un nouveau modèle si **24 échéances au moins ont U et V**, avec
  **H+1 à H+6 sans interruption**. Les rafales manquantes sont facultatives.
  Le dernier cache validé reste accessible depuis `arome-data` et GitHub Pages.
- **NAS** : `GET /api/keepalive` répond immédiatement et vérifie les données
  sans attente de leur téléchargement. Un verrou évite les opérations AROME
  simultanées.

## Configuration obligatoire sur Render

Sur **le service Render réellement utilisé par GitHub Pages** :

- `METEO_API_KEY` : observations (DPPaquetObs).
- `METEO_RADAR_API_KEY` : radar (DPRadar).
- `METEO_AROME_API_KEY` : AROME (WCS pour l'instant).
- `GITHUB_DATA_TOKEN` : jeton GitHub à portée **limitée au dépôt
  `alexandreguilloux85/meteo-la-rochelle`**, autorisation **Contents: read/write**.
  Ne jamais placer le jeton dans `public/` ou dans le code du dépôt.
  Le serveur accepte aussi l'ancienne variable `GITHUB_ACTIONS_TOKEN`,
  si elle possède les autorisations de lecture et écriture des contenus.

Après validation du modèle AROME, Render écrit `arome-cache.json` à la racine
de la branche `arome-data` par l'API GitHub Contents, puis envoie
`repository_dispatch` avec l'événement `arome-cache-updated`.
Seul le workflow `Publish website` est déclenché pour assembler les fichiers
publics et le cache AROME. Aucun cron GitHub n'est nécessaire.

GitHub Pages déploie `main` et utilise les API de
`https://station-meteo-lr.onrender.com`. Le service
`https://station-meteo-lr-test.onrender.com` déploie `Test_fonction` et
utilise ses API locales. Le cache WCS local reste disponible dans chaque
service. La sauvegarde WCS `arome-data` sert uniquement la production.

Les sauvegardes GRIB2 et AROME-PI suivent l’environnement du service qui
calcule le cycle. La production utilise `arome-paquets-data` et
`arome-pi-production-data`. Le test utilise `arome-paquets-test-data`
et `arome-pi-data`. Les workflows de sauvegarde contrôlent la provenance
avant d’écrire. Les sauvegardes de production peuvent déclencher un
déploiement de GitHub Pages.

Le NAS doit réveiller le service de production. Éviter de maintenir les deux
services Render gratuits inutilement éveillés en permanence.

## Vérifications

1. `GET https://station-meteo-lr.onrender.com/api/meteo/status` :
   `arome.publication_configuree` et `arome.publication_active` doivent être `true` ; les dates de vérification
   et du produit radar doivent se renseigner après un appel keepalive réussi.
2. `GET /api/radar/metadata` et
   `GET /api/radar/tiles/{z}/{x}/{y}.png` doivent répondre avec des tuiles
   PNG valides pour les coordonnées existantes.
3. `GET /api/observations` doit retourner un tableau JSON de mesures.
4. Après détection d'un nouveau modèle valide, vérifier le commit de
   `arome-data`, puis un déclenchement `repository_dispatch` de
   `Publish website` et la nouvelle date du fichier
   `https://alexandreguilloux85.github.io/meteo-la-rochelle/arome-cache.json`.

Le statut ne divulgue pas les clés API ni le jeton GitHub. Si
`publication_configuree` vaut `false`, aucune nouvelle prévision ne sera
publiée sur GitHub Pages, même si le serveur parvient à la calculer.

Les anciens workflows radar et AROME restent disponibles uniquement en
`workflow_dispatch` pour des diagnostics ou un dépannage manuel, sans
`schedule`.

## Limites et repli

Render gratuit utilise un stockage éphémère : après un redémarrage,
le radar est reconstruit depuis Météo-France et AROME peut relire le dernier
cache publié sur Pages. Une vérification ou un calcul peuvent échouer :
dans ce cas, conserver le dernier jeu valide ; publier uniquement si le seuil
des 24 échéances U/V avec H+1 à H+6 est respecté.

L'API DPPaquetAROME est la prochaine évolution envisagée. Elle ne fait pas
partie de cette migration.


## ARPEGE WMS : vent et pression

Le NAS lance toutes les six heures `scripts/actualiser-arpege-nas.sh`. Render production transmet uniquement l’événement `arpege-wms-refresh` à GitHub, avec le jeton de publication déjà utilisé pour AROME PI (permission Contents écriture). Le workflow `publish-arpege-wms.yml` s’exécute sur `main`, limite les demandes à 50 par jour (Europe/Paris), puis publie les 18 PNG validés et le manifeste dans `arpege-wms-data`. Aucun calcul ni transfert PNG sur Render, aucun workflow planifié. Le navigateur lit la branche de données publique, sans jeton, et réutilise les images pendant les changements de zoom. Le bouton ARPEGE relit le manifeste. Les deux sites peuvent lire les données de production, mais seul Render production peut déclencher leur récupération.
