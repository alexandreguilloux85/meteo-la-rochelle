import io
import ssl
import sys
import unittest
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github" / "scripts"))
from arpege_wms_http import get_wms, validate_png


class Response:
    def __init__(self, data=b"ok", error=None, headers=None):
        self.data = data
        self.error = error
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _):
        if self.error:
            raise self.error
        return self.data


def http_error(code, headers=None):
    return HTTPError("https://example.invalid", code, "", headers or {}, None)


class TestWmsHttp(unittest.TestCase):
    def run_get(self, outcomes, validate=None):
        opener = Mock(side_effect=outcomes)
        sleep = Mock()
        logger = Mock()
        result = get_wms("https://example.invalid/", "secret", "GetMap",
                         {"layers": "pression", "time": "2026-12-16T12:00:00Z"},
                         validate=validate, opener=opener, sleep=sleep, log=logger)
        return result, opener, sleep, logger

    def test_reset_after_success_retries_only_current_request(self):
        opener = Mock(side_effect=[Response(b"vent"), ConnectionResetError(104, "reset"), Response(b"pression")])
        sleep = Mock()
        for layer in ("vent", "pression"):
            result = get_wms("https://example.invalid/", "secret", "GetMap", {"layers": layer},
                             opener=opener, sleep=sleep, log=Mock())
            self.assertEqual(result, layer.encode())
        self.assertEqual(opener.call_count, 3)
        requests = [c.args[0].full_url for c in opener.call_args_list]
        self.assertNotEqual(requests[0], requests[1])
        self.assertEqual(requests[1], requests[2])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 3, 1])

    def test_network_errors_and_four_backoffs(self):
        result, opener, sleep, logger = self.run_get([
            ConnectionResetError(104, "reset"), RemoteDisconnected("closed"),
            Response(error=IncompleteRead(b"abc", 100)), TimeoutError(), Response()
        ])
        self.assertEqual(result, b"ok")
        self.assertEqual(opener.call_count, 5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [3, 6, 12, 24, 1])
        self.assertEqual(logger.call_count, 4)
        self.assertNotIn("secret", str(logger.call_args_list))

    def test_http_and_retry_after(self):
        result, opener, sleep, _ = self.run_get([
            http_error(500), http_error(429, {"Retry-After": "9"}),
            URLError(ConnectionResetError()), Response()
        ])
        self.assertEqual(result, b"ok")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [3, 9, 12, 1])

    def test_truncated_body(self):
        result, opener, sleep, _ = self.run_get([Response(b"x", headers={"Content-Length":"2"}), Response()])
        self.assertEqual(result, b"ok")
        self.assertEqual(opener.call_count, 2)

    def test_bad_png_then_valid(self):
        image = Image.new("RGBA", (4, 4))
        image.putpixel((1, 1), (255, 0, 0, 255))
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        png = buf.getvalue()
        result, opener, sleep, _ = self.run_get(
            [Response(b"xml"), Response(png[:30]), Response(png)],
            lambda payload: validate_png(payload, (4, 4)))
        self.assertEqual(result.size, (4, 4))
        self.assertEqual(result.getpixel((1, 1)), (255, 0, 0, 255))
        self.assertEqual(opener.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [3, 6, 1])

    def test_five_failures_stop_without_publication(self):
        opener = Mock(side_effect=ConnectionResetError(104, "reset"))
        sleep = Mock()
        with self.assertRaisesRegex(SystemExit, "5 tentatives"):
            get_wms("https://example.invalid/", "secret", "GetMap", {},
                    opener=opener, sleep=sleep, log=Mock())
        self.assertEqual(opener.call_count, 5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [3, 6, 12, 24])

    def test_auth_failure_and_certificate_fail_fast(self):
        for error in (http_error(401), http_error(403),
                      ssl.SSLCertVerificationError(1, "invalid"),
                      URLError(ssl.SSLCertVerificationError(1, "invalid"))):
            with self.subTest(error=type(error).__name__):
                opener = Mock(side_effect=error)
                sleep = Mock()
                with self.assertRaises(SystemExit):
                    get_wms("https://example.invalid/", "secret", "GetMap", {},
                            opener=opener, sleep=sleep, log=Mock())
                self.assertEqual(opener.call_count, 1)
                sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
