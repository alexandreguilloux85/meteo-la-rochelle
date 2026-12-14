#!/bin/sh
# À lancer depuis le Planificateur de tâches DSM, sous un compte dédié.
set -eu
umask 077
cd -P "$(dirname "$0")/.."
case "$PWD/" in
    */web/*|*/web_packages/*|*/www/*)
        echo "Déplacez le projet dans un dossier privé hors de Web Station." >&2
        exit 1 ;;
esac
export PATH="/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export PYTHONUTF8=1
# Photo du système avant même de démarrer Python.
export RAM_AVANT_KIO="$(awk '$1 == "MemAvailable:" {print $2}' /proc/meminfo)"
for python in python3 /var/packages/Python3/target/usr/local/bin/python3; do
    if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
        exec "$python" -B -u nas/pilote.py "$@"
    fi
done
diagnostic() {
    echo "Python 3.8 ou plus récent introuvable. Vérifiez la version et le chemin de Python 3 dans DSM."
    echo "Seule la mémoire au repos a été relevée."
    awk '/^(MemTotal|MemAvailable|MemFree|SwapTotal|SwapFree):/' /proc/meminfo
}
diagnostic >&2
if [ "${1:-test}" = test ]; then
    diagnostic > "rapport-sans-python-$$.txt"
fi
exit 1
