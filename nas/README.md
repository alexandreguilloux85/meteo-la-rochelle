# Météo La Rochelle sur Synology DS120j

Le premier essai mesure la RAM utilisée pour préparer les fichiers du site. Il fonctionne sans clé API et sans SSH, avec Python 3.8 ou plus récent et sa bibliothèque standard. Il ne modifie ni Web Station, ni le site de voyages, ni la configuration de Render ou de GitHub.

## 1. Lancer l’essai privé

1. [Télécharger la branche nas au format ZIP](https://github.com/alexandreguilloux85/meteo-la-rochelle/archive/refs/heads/nas.zip).
2. Dans File Station, créer `meteo-prive` dans le dossier personnel du compte de la tâche. Autoriser ce compte à y lire et écrire. Garder ce dossier hors de toutes les racines Web Station. Ne jamais déposer le ZIP ou le projet complet dans `web`.
3. Dans File Station, déposer le ZIP dans `meteo-prive` et choisir **Extraire ici**. Vérifier la présence de `meteo-la-rochelle-nas/nas/lancer.sh`. Le dossier `meteo-la-rochelle-nas` doit aussi contenir `public`.
4. Dans **Panneau de configuration → Planificateur de tâches → Créer → Tâche planifiée → Script défini par l’utilisateur**, nommer la tâche **Météo – essai RAM**. Choisir le compte dédié, sans droits administrateur. Désactiver la répétition automatique pour cet essai.
5. Dans File Station, ouvrir **Propriétés** sur le dossier `nas` et relever son chemin complet. Dans **Paramètres de la tâche**, remplacer `MON_COMPTE` par le nom du compte, avec les mêmes majuscules. Adapter le volume si nécessaire. Pour chaque commande de ce guide, le chemin du script doit finir par `/meteo-la-rochelle-nas/nas/lancer.sh`.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" test
```

6. Enregistrer, sélectionner la tâche et cliquer sur **Exécuter**. Attendre la fin dans le planificateur. Un réveil de Render peut allonger le premier essai.
7. Ouvrir `meteo-prive/meteo-la-rochelle-nas/rapport-ram.txt`. Partager uniquement ce rapport pour l’analyse. Chaque essai remplace le rapport précédent. Les données restent dans `essai-nas/`, à côté du rapport.

Si un fichier `rapport-sans-python-….txt` apparaît, seul le relevé au repos a pu être fait. Si aucun rapport n’apparaît, ouvrir le résultat d’exécution dans DSM et contrôler le chemin du script et les droits du compte. Aucun paquet Python complémentaire n’est nécessaire pour la commande `test`.

## 2. Interpréter le rapport

| Mesure | Ce qu’elle indique |
|---|---|
| Disponible avant Python | Estimation du système avant le lancement du pilote, si le noyau expose MemAvailable. |
| Pic RSS | Maximum de mémoire résidente du processus de cette étape, rapporté par Linux à sa fin. Le pilote a sa propre ligne. Les processus peuvent partager des pages mémoire. |
| Disponible min | Minimum de mémoire disponible pour le NAS entier observé pendant l’étape, avec un échantillonnage toutes les 0,2 seconde. Une baisse très brève peut passer entre deux relevés. |
| Swap max et variation | Maximum de mémoire d’échange utilisée et écart par rapport au début de l’étape. Les autres applications du NAS contribuent aussi à cette valeur. |
| Durée | Temps écoulé, téléchargement compris. |

Les étapes passent l’une après l’autre. Ne pas additionner leurs pics. Pour comparer deux essais, conserver le premier rapport, puis relancer la tâche pendant une utilisation habituelle du NAS. Surveiller surtout le minimum disponible, une hausse du swap et un éventuel ralentissement de DSM. Le test ne remplit jamais volontairement la RAM.

Le pilote utilise un verrou commun à toutes les commandes du même projet. Par prudence il exige 96 Mio disponibles pour démarrer chaque traitement ordinaire et interrompt le calcul en cours s’il observe moins de 64 Mio disponibles. L’espace d’adressage virtuel de chaque traitement est plafonné à 128 Mio, parfois moins selon la mémoire disponible. Ces seuils sont des choix pour l’essai. Ils ne garantissent pas l’absence de saturation si d’autres services consomment de la mémoire. En l’absence de MemAvailable, une estimation est signalée dans le rapport.

| Étape | Travail effectué sur le NAS | Source initiale |
|---|---|---|
| Stations | Trier, contrôler et enregistrer séparément La Rochelle, Château d’Olonne et Noirmoutier. | API de production Render ou Météo-France avec clé. |
| Marées | Préparer les hauteurs et horaires de La Rochelle-Pallice, des Sables-d’Olonne et de Pornic. | Render ou api-maree.fr avec clé. |
| Radar | Vérifier la date et les paramètres des tuiles. | Render conserve le décodage HDF5 et fournit les images à la carte. |
| AROME PI | Vérifier le cycle et décompresser les 24 échéances de 15 minutes. | Render avec secours sur GitHub. |
| AROME | Télécharger le gzip, contrôler les 51 échéances de vent une par une puis conserver le gzip. | Archive de production préparée par Render et publiée sur GitHub. |

Les calculs au clic sont réalisés par le navigateur. Les cartes ARPEGE continuent d’utiliser GitHub. Le bouton d’actualisation de la station relit les fichiers du NAS. Il ne lance aucune tâche DSM. Les données peuvent donc dater de la collecte précédente. Les requêtes au point en dehors des grilles locales restent limitées au cache WCS de secours publié sur GitHub Pages.

Ce premier test exclut la charge des visiteurs, le décodage du radar brut et la fabrication complète des prévisions à partir des GRIB2. L’absence de NumPy, ecCodes ou h5py est normale pour un essai sans dépendances. Une étape en échec laisse en place sa dernière copie valide si elle existe. Un code de sortie non nul invite à consulter le rapport, y compris si certaines étapes ont réussi.

## 3. Installer dans Web Station

Avec une première copie de la branche `nas` déjà installée pour le test RAM, télécharger le [ZIP mis à jour](https://github.com/alexandreguilloux85/meteo-la-rochelle/archive/refs/heads/nas.zip) et recopier le contenu du sous-dossier `nas` dans le sous-dossier `nas` existant. Ne pas imbriquer les dossiers. Pour cette mise à jour, les fichiers de `public` sont inchangés. Conserver les rapports et la configuration privée.

1. Dans File Station, créer le dossier vide `web/meteo`. Vérifier son emplacement dans **Propriétés**. L’exemple utilise `/volume1/web/meteo`. Donner à la tâche DSM le droit de lire et d’écrire dans ce dossier. Accorder au groupe `http` la lecture du site et de ses sous-dossiers. Le projet privé reste hors des dossiers du serveur web.
2. Dans la tâche qui a réussi le test RAM, remplacer la commande et exécuter manuellement une seule fois.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" installer "/volume1/web/meteo"
```

3. Ouvrir `rapport-installation.txt` à côté de `rapport-ram.txt` dans le projet privé. Vérifier la destination, les 12 fichiers de l’interface et la réussite des cinq étapes. La première installation fonctionne avec les clés laissées vides. À la fin du rapport, les commandes `direct` et `actualiser` contiennent les chemins de cette installation, prêts à copier. Le rapport indique aussi les caractéristiques de Python, la version de la bibliothèque système et l’espace libre pour étudier le décodage local du radar et des GRIB2.
4. Dans **Web Station → Service Web → Créer → Site Web statique**, choisir un nouveau service `meteo` dont la racine est `web/meteo`. Utiliser Nginx. Conserver les réglages des autres sites.
5. Dans **Portail Web → Créer → Portail de services Web**, choisir ce nouveau service, puis **Basé sur le port**. Pour un essai sur le réseau local, utiliser un port HTTP libre, par exemple `8081`. Ne pas ajouter de redirection sur la box. Sur le Wi-Fi du NAS, ouvrir `http://IP_DU_NAS:8081/` avec l’adresse locale réelle. Le portail dédié sert directement la racine du site météo.
6. Changer de station et de port, puis cliquer sur deux points de la carte. Vérifier le radar et les prévisions. Garder Render et les tâches existantes en service. Les tuiles radar et la préparation des cycles AROME en dépendent encore.

Si la tâche échoue, vérifier le compte et les droits indiqués dans le rapport. Si le dossier de destination contient déjà un autre site, choisir un dossier `meteo` vide et séparé. Le script refuse un site qu’il ne reconnaît pas. Si le navigateur reçoit une erreur 403 après une installation réussie, contrôler la racine du service et les droits de lecture du groupe `http`.

## 4. Tester les clés privées

`installer` et `direct` préparent `cles-meteo.txt` dans le dossier **privé** `meteo-la-rochelle-nas`, au même niveau que les rapports. Un fichier existant est conservé. Si la configuration historique `.env` existe, elle reste utilisée. Conserver un seul de ces deux fichiers. Restreindre sa lecture au compte de la tâche dans File Station et ne jamais le partager, le publier dans GitHub ou le copier dans `web`.

Remplir les champs avec les valeurs brutes après le signe égal. Ne jamais saisir de clé dans une commande DSM, du JavaScript ou du HTML.

- `METEO_API_KEY` correspond aux observations DPPaquetObs de Météo-France.
- `API_MAREE_KEY` correspond au service api-maree.fr. Laisser `API_MAREE_EXTREMA_KEY` vide si la même clé donne accès aux horaires et aux hauteurs.
- `METEO_AROME_PAQUETS_API_KEY` sert uniquement à l’essai GRIB2 distinct. Laisser ce champ vide pour le moment.

Lancer ce test avant de programmer l’actualisation.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" direct
```

La commande vérifie les trois stations et les trois ports en direct. Chaque étape a besoin de sa clé. Si elle manque, le rapport le signale et les autres étapes continuent. Aucun appel à Render, aucune modification du site. Les données de cet essai sont supprimées à la fin. Dans `rapport-direct.txt`, vérifier les trois lignes Météo-France, les trois lignes api-maree.fr et les deux bilans de mémoire.

Sur DSM avec Python 3.8, le script utilise la date locale du NAS pour sélectionner les jours de marée. Vérifier que le fuseau horaire de DSM correspond à Paris. Les deux requêtes demandent les horaires en `Europe/Paris`. La mention `time.tzset absent` est informative. Pour mettre à jour une installation qui possède déjà la commande `direct`, remplacer uniquement `nas/collecte.py` dans le projet privé puis relancer `direct`. Conserver les clés existantes.

Pour les stations, les marées et les métadonnées radar, une connexion refusée ou interrompue et certaines erreurs du serveur déclenchent au maximum deux nouvelles tentatives, après 2 puis 5 secondes. Seule la requête concernée est relancée. Le rapport identifie la station ou le service de marée. En cas d’erreur HTTP 401 ou 403, contrôler l’abonnement et la clé. Pour une erreur 429, attendre avant de relancer.

Les commandes `installer`, `actualiser` et `test` lisent la configuration à chaque exécution. Pour les stations et les marées, un champ vide conserve le recours à Render. Si une clé renseignée est refusée, les dernières données valides restent en place sans basculement automatique vers Render. Si une tâche périodique existe déjà, la mettre en pause pendant la modification des clés.

## 5. Maintenir les données à jour

Après validation du site, remplacer la commande par celle-ci et programmer une tâche DSM toutes les deux minutes. Le résultat de chaque exécution se consulte dans le planificateur. Cette commande laisse en place les fichiers de l’interface.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" actualiser "/volume1/web/meteo"
```

La tâche `actualiser` vérifie quels fichiers sont à renouveler à chaque passage.

| Fichiers récupérés par le NAS | Fréquence visée |
|---|---|
| Observations des trois stations | 6 min |
| Date et paramètres des tuiles radar | 10 min |
| AROME PI, prévisions immédiates | 1 h |
| AROME, archive de 51 échéances | 6 h |
| Marées des trois ports | 12 h |

Pour AROME et AROME PI, le délai part de la minute du dernier contrôle réussi. Par exemple, après une collecte à 7 h, les prochains contrôles sont prévus à 8 h pour AROME PI et à 13 h pour AROME. Le rapport indique la prochaine échéance pendant l’attente. Si DSM est arrêté ou hors de la plage de planification, le premier passage suivant reprend les contrôles dus. Un fichier manquant est demandé dès le prochain passage. GitHub peut confirmer que l’archive AROME est inchangée grâce à son ETag, ce qui évite de la retransférer.

Ces intervalles concernent les téléchargements de la tâche DSM. Ils laissent inchangées la production des prévisions sur Render et la relecture des fichiers du NAS par le navigateur. Les commandes `test` et `installer` continuent à vérifier toutes les données immédiatement. L’installation et l’actualisation acceptent un autre chemin absolu en dernier argument, par exemple `/volume2/web/meteo`. Aucun workflow GitHub planifié n’est ajouté.

## 6. Essai GRIB2 facultatif

À envisager après lecture du premier rapport. Cet essai exige NumPy et ecCodes opérationnels pour le Python du NAS, une clé Paquets AROME valide, 256 Mio libres sur le volume et au moins 224 Mio de mémoire disponible mesurée. Il n’installe aucun logiciel. Conserver le répertoire `.github/scripts` et les tables sous `vendor`.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" grib
```

Cette commande appelle le décodeur du projet sur **un seul paquet SP1 H+1 à H+6** dans un répertoire temporaire privé. Elle ne modifie pas les prévisions publiées. Le résultat est `rapport-grib.txt`. L’espace virtuel est limité à la mémoire disponible moins 64 Mio, avec un maximum de 320 Mio. Une bibliothèque peut atteindre ce plafond virtuel avant de consommer autant de RAM physique. Un succès sur un paquet ne valide pas encore un cycle complet.

## Vérifier le code hors réseau

Depuis la racine du dépôt sous Linux, avec Python 3 et Node.js pour les tests JavaScript uniquement.

```sh
python3 -B -m unittest discover -s test -p 'test_nas.py'
node --test test/*.test.js
```

Références utiles · [Planificateur DSM](https://kb.synology.com/fr-fr/DSM/help/DSM/AdminCenter/system_taskscheduler?version=7) · [Service statique et portail par port](https://kb.synology.com/fr-fr/insights/Create_a_static_website) · [Droits de lecture Web Station](https://kb.synology.com/fr-fr/DSM/tutorial/What_should_I_set_permissions_to_folders_for_websites) · [Mémoire disponible sous Linux](https://docs.kernel.org/filesystems/proc.html) · [Mesure du pic RSS](https://man7.org/linux/man-pages/man2/getrusage.2.html)
