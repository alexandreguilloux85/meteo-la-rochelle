"""Téléchargement WMS borné et reprise de la seule requête en échec."""

import io
import ssl
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException, IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image, UnidentifiedImageError

BACKOFF = (3, 6, 12, 24)
MAX_BYTES = 12 * 1024 * 1024
RETRY_HTTP = {408, 429, 500, 502, 503, 504}


class InvalidResponse(ValueError):
    """Réponse WMS incomplète ou inexploitable : réessayer la même image."""


def validate_png(payload, size):
    if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise InvalidResponse("réponse non PNG")
    try:
        # verify vérifie notamment les CRC ; convert force le décodage complet.
        with Image.open(io.BytesIO(payload)) as source:
            if source.format != "PNG" or source.size != size:
                raise InvalidResponse("format ou dimensions PNG inattendus")
            source.verify()
        with Image.open(io.BytesIO(payload)) as source:
            image = source.convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise InvalidResponse("PNG illisible ou incomplet") from exc
    low, high = image.getchannel("A").getextrema()
    if low == 255 or high == 0:
        raise InvalidResponse("image opaque ou vide")
    return image


def retry_after(value):
    """Retry-After accepte un nombre de secondes ou une date HTTP."""
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0, (when - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


def get_wms(base, key, action, params, *, validate=None,
            opener=urlopen, sleep=time.sleep, log=print):
    """5 tentatives au maximum ; aucun redémarrage des autres téléchargements."""
    req = Request(base + action + "?" + urlencode(params), headers={
        "apikey": key,
        "Accept": "image/png" if action == "GetMap" else "application/xml",
    })
    label = " ".join(str(x) for x in (action, params.get("layers"), params.get("time")) if x)
    total = len(BACKOFF) + 1
    for attempt in range(total):
        server_wait = 0
        try:
            with opener(req, timeout=45) as response:
                payload = response.read(MAX_BYTES + 1)
                if len(payload) > MAX_BYTES:
                    raise SystemExit(f"{label} : réponse WMS trop volumineuse.")
                length = response.headers.get("Content-Length")
                if length and length.isdecimal() and len(payload) != int(length):
                    raise InvalidResponse("réponse HTTP tronquée")
            result = validate(payload) if validate else payload
            # Espacer les requêtes Météo-France, y compris après un succès.
            sleep(1)
            return result
        except HTTPError as exc:
            code = exc.code
            server_wait = retry_after(exc.headers.get("Retry-After")) if exc.headers else 0
            exc.close()
            if code not in RETRY_HTTP:
                raise SystemExit(f"{label} : HTTP {code}, erreur non réessayable. Anciennes cartes conservées.") from None
            reason = f"HTTP {code}"
        except ssl.SSLCertVerificationError:
            raise SystemExit(f"{label} : certificat TLS invalide. Anciennes cartes conservées.") from None
        except URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                raise SystemExit(f"{label} : certificat TLS invalide. Anciennes cartes conservées.") from None
            reason = f"URLError ({type(exc.reason).__name__})"
        except (ConnectionError, TimeoutError, HTTPException, ssl.SSLError, InvalidResponse) as exc:
            reason = str(exc) if isinstance(exc, InvalidResponse) else type(exc).__name__

        if attempt == total - 1:
            raise SystemExit(f"{label} : {reason}, échec après {total} tentatives. Anciennes cartes conservées.")
        delay = max(BACKOFF[attempt], server_wait)
        # Ne pas ignorer une demande d'attente longue du serveur.
        if delay > 120:
            raise SystemExit(f"{label} : {reason}, Retry-After trop long. Anciennes cartes conservées.")
        log(f"{label} : {reason}, tentative {attempt + 1}/{total} échouée ; "
            f"nouvel essai dans {delay:g}s", flush=True)
        sleep(delay)
    raise AssertionError("boucle de reprise terminée sans résultat")
