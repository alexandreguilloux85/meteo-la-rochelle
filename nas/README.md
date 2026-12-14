# Météo La Rochelle sur Synology DS120j

Si le site fonctionne déjà dans Web Station, passer directement à la [mise à jour de la tâche DSM](#5-maintenir-les-données-à-jour).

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

Les calculs au clic sont réalisés par le navigateur. Les cartes ARPEGE continuent d’utiliser GitHub. Le premier essai utilise des fichiers statiques. La section 5 explique comment vérifier le vent et le radar à la demande. Les requêtes au point en dehors des grilles locales restent limitées au cache WCS de secours publié sur GitHub Pages.

Ce premier test exclut la charge des visiteurs, le décodage du radar brut et la fabrication complète des prévisions à partir des GRIB2. L’absence de NumPy, ecCodes ou h5py est normale pour un essai sans dépendances. Une étape en échec laisse en place sa dernière copie valide si elle existe. Un code de sortie non nul invite à consulter le rapport, y compris si certaines étapes ont réussi.

## 3. Installer dans Web Station

Avec une première copie de la branche `nas` déjà installée pour le test RAM, télécharger le [ZIP mis à jour](https://github.com/alexandreguilloux85/meteo-la-rochelle/archive/refs/heads/nas.zip) et mettre à jour les deux sous-dossiers `nas` et `public` du projet privé sans les imbriquer. Conserver les rapports et la configuration privée.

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

Sur DSM avec Python 3.8, le script utilise la date locale du NAS pour sélectionner les jours de marée. Vérifier que le fuseau horaire de DSM correspond à Paris. Les deux requêtes demandent les horaires en `Europe/Paris`. La mention `time.tzset absent` est informative. Conserver les clés existantes lors des mises à jour.

Pour les stations, les marées et les métadonnées radar, une connexion refusée ou interrompue et certaines erreurs du serveur déclenchent au maximum deux nouvelles tentatives, après 2 puis 5 secondes. Seule la requête concernée est relancée. Le rapport identifie la station ou le service de marée. En cas d’erreur HTTP 401 ou 403, contrôler l’abonnement et la clé. Pour une erreur 429, attendre avant de relancer.

Les commandes `installer`, `actualiser` et `test` lisent la configuration à chaque exécution. Pour les stations et les marées, un champ vide conserve le recours à Render. Si une clé renseignée est refusée, les dernières données valides restent en place sans basculement automatique vers Render. Si une tâche périodique existe déjà, la mettre en pause pendant la modification des clés.

## 5. Maintenir les données à jour

### Activer le vent et le radar à la demande

1. Si le site est déjà installé, attendre la fin d’une éventuelle exécution. Mettre à jour les deux dossiers `nas` et `public` dans le projet **privé** avec la [branche nas](https://github.com/alexandreguilloux85/meteo-la-rochelle/archive/refs/heads/nas.zip). Fusionner les dossiers et remplacer les fichiers du même nom. Conserver `cles-meteo.txt` et les rapports. La commande `installer` est inutile pour cette mise à jour.
2. Relever l’adresse HTTP utilisée pour ouvrir le site météo en Wi-Fi avec l’IPv4 locale du NAS et le port de Web Station. Utiliser uniquement l’adresse du portail météo, sans chemin de page. Par exemple, pour `http://192.168.1.20:8081/`, indiquer `http://192.168.1.20:8081`. Utiliser l’adresse réelle du NAS à la place de cet exemple.
3. Dans le planificateur DSM, modifier **la même tâche** d’actualisation. Garder la fréquence de deux minutes et les horaires souhaités. Adapter `MON_COMPTE`, `IP_DU_NAS`, le volume et le port si nécessaire.

```sh
umask 077
cd "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas" || exit 1
/bin/sh ./nas/lancer.sh actualiser "/volume1/web/meteo" "http://IP_DU_NAS:8081" > rapport-actualisation.txt 2>&1
```

4. Cliquer sur **Exécuter** une fois. Le premier passage démarre le petit service Python et met à jour l’interface dans Web Station. Les passages suivants relancent le service seulement s’il s’est arrêté, par exemple après un redémarrage du NAS. Tant que le service tourne, il peut répondre même en dehors de la plage de la tâche.
5. Ouvrir `rapport-actualisation.txt` dans le projet privé. Vérifier la mention **API météo démarrée** ou **API météo active**. Recharger la page à l’adresse indiquée dans la commande. Essayer de changer de station, puis cliquer sur les boutons de la station et du radar. La dernière vérification de chaque source et le pic de mémoire du service figurent dans `rapport-service.txt`. Ce rapport est remplacé à chaque demande et ses compteurs repartent de zéro au redémarrage du service.

Ce mode est destiné au réseau local de confiance. Web Station conserve son port. Le service Python écoute sur le port TCP `8787` de l’IPv4 privée du NAS. Il vérifie l’adresse du portail et répond uniquement aux demandes de mesures et de métadonnées radar. Ces contrôles ne constituent pas une authentification des utilisateurs. En cas de blocage par le pare-feu DSM, limiter tout accès à ce port au réseau local. Ne créer aucune redirection de port sur la box. Cette configuration ne prend pas en charge les noms de domaine ni les portails HTTPS.

### Fréquences de vérification

| Données | Déclenchement | Accès à la source |
|---|---|---|
| Vent | Ouverture de la page, changement de station et toutes les 6 min pendant la consultation | Cache de 5 min par station. Météo-France avec la clé privée ou Render si elle est vide. |
| Radar | Ouverture de la carte, réactivation de la couche et toutes les 10 min si elle est active | Cache de 4 min. Render vérifie le produit et fournit les tuiles. |
| AROME PI | Tâche DSM | Toutes les heures |
| AROME | Tâche DSM | Toutes les 6 h |
| Marées des trois ports | Tâche DSM | Toutes les 12 h |

Le navigateur affiche immédiatement sa dernière copie disponible, puis interroge le NAS. Le clic sur un bouton de station ou de radar force la vérification, même pendant le délai de cache. Deux visiteurs peuvent partager le même contrôle. À l’expiration du cache du NAS, le service demande un contrôle à la source pour éviter de cumuler deux délais de cache. Une vérification peut renvoyer le même relevé ou la même image. En cas de panne, l’actualisation automatique privilégie la dernière copie et un clic manuel signale l’échec.

Sans demande du navigateur, ce mode ne déclenche aucune collecte de station ou de radar sur le NAS. Une éventuelle tâche distincte qui appelle `/api/keepalive` sur Render continue d’agir sur Render. Garder le service Render en fonctionnement pour les tuiles radar et la préparation des prévisions.

Pour AROME et AROME PI, le délai part de la minute du dernier contrôle réussi. Après une collecte à 7 h, les prochains contrôles sont prévus à 8 h pour AROME PI et à 13 h pour AROME. Si DSM est arrêté ou hors de la plage de planification, le premier passage suivant reprend les contrôles dus. Un fichier manquant est demandé dès le prochain passage. GitHub peut confirmer que l’archive AROME est inchangée grâce à son ETag, ce qui évite de la retransférer. Aucun workflow GitHub planifié n’est ajouté.

### Revenir au mode entièrement planifié

Retirer l’adresse HTTP de la même commande et exécuter une fois la tâche. Recharger la page. Cette opération arrête le service, rétablit l’interface statique, puis reprend la collecte des trois stations toutes les 6 minutes et du radar toutes les 10 minutes pendant la plage programmée. Les boutons relisent alors les fichiers locaux. Les fréquences des prévisions et des marées restent identiques.

```sh
umask 077
cd "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas" || exit 1
/bin/sh ./nas/lancer.sh actualiser "/volume1/web/meteo" > rapport-actualisation.txt 2>&1
```

## 6. Essai GRIB2 facultatif

À envisager après lecture du premier rapport. Cet essai exige NumPy et ecCodes opérationnels pour le Python du NAS, une clé Paquets AROME valide, 256 Mio libres sur le volume et au moins 224 Mio de mémoire disponible mesurée. Il n’installe aucun logiciel. Conserver le répertoire `.github/scripts` et les tables sous `vendor`.

```sh
/bin/sh "/volume1/homes/MON_COMPTE/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh" grib
```

Cette commande appelle le décodeur du projet sur **un seul paquet SP1 H+1 à H+6** dans un répertoire temporaire privé. Elle ne modifie pas les prévisions publiées. Le résultat est `rapport-grib.txt`. L’espace virtuel est limité à la mémoire disponible moins 64 Mio, avec un maximum de 320 Mio. Une bibliothèque peut atteindre ce plafond virtuel avant de consommer autant de RAM physique. Un succès sur un paquet ne valide pas encore un cycle complet.

## Vérifier le code hors réseau

Depuis la racine du dépôt sous Linux, avec Python 3 et Node.js pour les tests JavaScript uniquement.

```sh
python3 -B -m unittest discover -s test -p 'test_nas*.py'
node --test test/*.test.js
```

Références utiles · [Planificateur DSM](https://kb.synology.com/fr-fr/DSM/help/DSM/AdminCenter/system_taskscheduler?version=7) · [Service statique et portail par port](https://kb.synology.com/fr-fr/insights/Create_a_static_website) · [Droits de lecture Web Station](https://kb.synology.com/fr-fr/DSM/tutorial/What_should_I_set_permissions_to_folders_for_websites) · [Mémoire disponible sous Linux](https://docs.kernel.org/filesystems/proc.html) · [Mesure du pic RSS](https://man7.org/linux/man-pages/man2/getrusage.2.html)
