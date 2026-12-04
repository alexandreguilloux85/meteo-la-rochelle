#!/bin/sh
# Synology : planifier toutes les 6 h. Le jeton reste sur le NAS.
set -eu
umask 077

CONFIG="${ARPEGE_CURL_CONFIG:-/volume1/scripts/arpege.curl}"
API="https://api.github.com/repos/alexandreguilloux85/meteo-la-rochelle/actions"
BRANCH="Test_fonction"
# Repli temporaire tant que le workflow n'est pas sur main.
TEST_RUN="47433511719"

if [ ! -r "$CONFIG" ]; then
    echo "Fichier de configuration curl introuvable : $CONFIG" >&2
    exit 1
fi

body="$(mktemp)"
trap 'rm -f "$body"' EXIT HUP INT TERM
post() {
    curl --silent --show-error --max-time 30 --config "$CONFIG" \
        --output "$body" --write-out '%{http_code}' \
        -X POST -H 'Accept: application/vnd.github+json' \
        -H 'Content-Type: application/json' \
        -H 'X-GitHub-Api-Version: 2022-11-28' "$@"
}

status="$(post "$API/workflows/test-arpege-wms.yml/dispatches" \
    --data "{\"ref\":\"$BRANCH\"}")"

case "$status" in
    200|204)
        echo "ARPEGE : demande GitHub acceptée ($BRANCH)."
        ;;
    404|422)
        # GitHub peut refuser workflow_dispatch sur une branche de test.
        # Relancer un run validé de cette branche (valable 30 jours).
        echo "Dispatch HTTP $status ; essai du repli temporaire sur le run test."
        status="$(post "$API/runs/$TEST_RUN/rerun")"
        if [ "$status" = "201" ]; then
            echo "ARPEGE : relance du workflow de test acceptée."
        else
            echo "ARPEGE : relance refusée (HTTP $status)." >&2
            cat "$body" >&2
            exit 1
        fi
        ;;
    *)
        echo "ARPEGE : déclenchement refusé (HTTP $status)." >&2
        cat "$body" >&2
        exit 1
        ;;
esac
