# Météo La Rochelle sur Synology DS120j

Le premier essai mesure la RAM utilisée pour préparer les fichiers du site. Il fonctionne sans clé API et sans SSH, avec Python 3.8 ou plus récent et sa bibliothèque standard. Il ne modifie ni Web Station, ni le site de voyages, ni la configuration de Render ou de GitHub.

## 1. Lancer l’essai privé

1. [Télécharger la branche nas au format ZIP](https://github.com/alexandreguilloux85/meteo-la-rochelle/archive/refs/heads/nas.zip).
2. Dans DSM, utiliser un dossier partagé privé nommé `meteo-prive`, sur le volume 1 dans cet exemple. Autoriser le compte de la tâche à y lire et écrire. Garder ce dossier hors de toutes les racines Web Station. Ne jamais déposer le ZIP ou le projet complet dans `web`.
3. Dans File Station, déposer le ZIP dans `meteo-prive` et choisir **Extraire ici**. Vérifier la présence de `meteo-la-rochelle-nas/nas/lancer.sh`. Le dossier `meteo-la-rochelle-nas` doit aussi contenir `public`.
4. Dans **Panneau de configuration → Planificateur de tâches → Créer → Tâche planifiée → Script défini par l’utilisateur**, nommer la tâche **Météo – essai RAM**. Choisir le compte dédié, sans droits administrateur. Désactiver la répétition automatique pour cet essai.
5. Dans **Paramètres de la tâche**, coller cette ligne. Si le volume ou le dossier est différent, adapter le chemin d’après File Station.

```sh
/bin/sh /volume1/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh test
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

## 3. Clés privées facultatives

Pour tester directement les observations ou les marées, copier `nas/cles.env.exemple` à côté du dossier `public` sous le nom `.env`. Le garder dans le projet privé et limiter la lecture au compte de la tâche. Saisir les valeurs brutes, chacune sur une ligne. Ne pas placer les clés dans une commande DSM, une page HTML ou du JavaScript, ni les envoyer dans le chat.

- `METEO_API_KEY` active les observations Météo-France toutes les 6 minutes lors du fonctionnement périodique.
- `API_MAREE_KEY` active l’accès direct aux marées. `API_MAREE_EXTREMA_KEY` est facultative.
- `METEO_AROME_PAQUETS_API_KEY` sert uniquement à l’essai GRIB2 distinct.

Quand une clé est absente, les observations ou les marées passent par Render. Quand une clé renseignée est refusée, le rapport signale l’erreur. Le programme ne bascule pas silencieusement sur Render.

## 4. Essai GRIB2 facultatif

À envisager après lecture du premier rapport. Cet essai exige NumPy et ecCodes opérationnels pour le Python du NAS, une clé Paquets AROME valide, 256 Mio libres sur le volume et au moins 224 Mio de mémoire disponible mesurée. Il n’installe aucun logiciel. Conserver le répertoire `.github/scripts` et les tables sous `vendor`.

```sh
/bin/sh /volume1/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh grib
```

Cette commande appelle le décodeur du projet sur **un seul paquet SP1 H+1 à H+6** dans un répertoire temporaire privé. Elle ne modifie pas les prévisions publiées. Le résultat est `rapport-grib.txt`. L’espace virtuel est limité à la mémoire disponible moins 64 Mio, avec un maximum de 320 Mio. Une bibliothèque peut atteindre ce plafond virtuel avant de consommer autant de RAM physique. Un succès sur un paquet ne valide pas encore un cycle complet.

## 5. Installer le site après l’essai

Cette partie est facultative. Pour publier, créer un dossier vide `web/meteo`. Donner à la tâche le droit d’y écrire et au groupe `http` la lecture du site. Le compte du serveur web n’a pas à lire le projet privé. Ne jamais utiliser le dossier des voyages.

```sh
/bin/sh /volume1/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh installer
```

Le script installe les fichiers de l’interface et effectue une collecte. Consulter `rapport-installation.txt`. Il refuse un dossier non vide qu’il ne reconnaît pas. Seule la copie installée reçoit le marqueur HTML `data-nas`. Dans Web Station, déclarer un **site statique** dont la racine est `web/meteo`. Tester en local avant de créer un portail HTTPS distinct. Garder Render et les tâches existantes en service.

Pour maintenir les données à jour, la commande suivante peut ensuite être exécutée par une tâche DSM toutes les deux minutes. Elle ne recopie pas l’interface.

```sh
/bin/sh /volume1/meteo-prive/meteo-la-rochelle-nas/nas/lancer.sh actualiser
```

Les délais minimaux visés sont de 6 min pour les stations, 10 min pour le radar et AROME PI, 30 min pour AROME, 12 h pour les marées. Les requêtes d’archive utilisent l’ETag quand il est disponible. L’installation et l’actualisation acceptent un autre chemin absolu en dernier argument, par exemple `/volume2/web/meteo`. Aucun workflow GitHub planifié n’est ajouté.

## Vérifier le code hors réseau

Depuis la racine du dépôt sous Linux, avec Python 3 et Node.js pour les tests JavaScript uniquement.

```sh
python3 -B -m unittest discover -s test -p 'test_nas.py'
node --test test/*.test.js
```

Références utiles · [Planificateur DSM](https://kb.synology.com/fr-fr/DSM/help/DSM/AdminCenter/system_taskscheduler?version=7) · [Droits de lecture Web Station](https://kb.synology.com/fr-fr/DSM/tutorial/What_should_I_set_permissions_to_folders_for_websites) · [Mémoire disponible sous Linux](https://docs.kernel.org/filesystems/proc.html) · [Mesure du pic RSS](https://man7.org/linux/man-pages/man2/getrusage.2.html)
