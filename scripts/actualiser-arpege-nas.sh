#!/bin/sh
# NAS Synology : exécuter toutes les six heures.
curl --fail --silent --show-error --max-time 60 -X POST \
  https://station-meteo-lr.onrender.com/api/arpege/refresh
