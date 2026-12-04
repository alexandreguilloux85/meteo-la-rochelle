#!/bin/sh
# À exécuter toutes les 6 heures sur le NAS.
curl --fail --silent --show-error --max-time 60 -X POST \
  https://station-meteo-lr-test.onrender.com/api/arpege/refresh
