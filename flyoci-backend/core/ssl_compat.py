"""Python 3.13+ / Windows SSL: keep verification, include local CAs, drop STRICT."""

from __future__ import annotations

import os
import ssl
import sys
import tempfile
from pathlib import Path

_APPLIED = False
_SERVER_AUTH_OID = "1.3.6.1.5.5.7.3.1"


def _pem_from_windows_stores() -> str:
    if sys.platform != "win32":
        return ""
    chunks: list[str] = []
    for store in ("CA", "ROOT"):
        try:
            entries = ssl.enum_certificates(store)
        except Exception:
            continue
        for cert, encoding, trust in entries:
            if encoding != "x509_asn":
                continue
            if trust is not True and _SERVER_AUTH_OID not in (trust or ()):
                continue
            try:
                chunks.append(ssl.DER_cert_to_PEM_cert(cert))
            except Exception:
                continue
    return "".join(chunks)


def _base_ca_pem() -> str:
    for candidate in (
        os.environ.get("SSL_CERT_FILE"),
        os.environ.get("REQUESTS_CA_BUNDLE"),
        os.environ.get("CURL_CA_BUNDLE"),
    ):
        if candidate and os.path.isfile(candidate):
            try:
                return Path(candidate).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
    try:
        import certifi

        return Path(certifi.where()).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        pass
    try:
        import stripe

        path = getattr(stripe, "ca_bundle_path", "") or ""
        if path and os.path.isfile(path):
            return Path(path).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        pass
    return ""


def _write_combined_bundle() -> str:
    pem = _base_ca_pem() + "\n" + _pem_from_windows_stores()
    pem = pem.strip() + "\n"
    path = Path(tempfile.gettempdir()) / "flyoci-combined-ca-bundle.pem"
    path.write_text(pem, encoding="utf-8")
    return str(path)


def _relax(ctx: ssl.SSLContext) -> ssl.SSLContext:
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict:
        try:
            ctx.verify_flags &= ~strict
        except Exception:
            pass
    return ctx


def apply_ssl_compat() -> None:
    """Trust Windows/AV CAs plus public roots, without Python 3.14 STRICT."""
    global _APPLIED
    if _APPLIED:
        return
    _APPLIED = True

    bundle = _write_combined_bundle()
    os.environ["SSL_CERT_FILE"] = bundle
    os.environ["REQUESTS_CA_BUNDLE"] = bundle
    os.environ["CURL_CA_BUNDLE"] = bundle

    try:
        import stripe

        stripe.ca_bundle_path = bundle
    except Exception:
        pass

    try:
        import requests.utils as requests_utils

        requests_utils.DEFAULT_CA_BUNDLE_PATH = bundle
    except Exception:
        pass
    try:
        import requests.adapters as requests_adapters

        requests_adapters.DEFAULT_CA_BUNDLE_PATH = bundle
    except Exception:
        pass

    original_default = ssl.create_default_context

    def create_default_context(*args, **kwargs):
        kwargs.setdefault("cafile", bundle)
        return _relax(original_default(*args, **kwargs))

    ssl.create_default_context = create_default_context  # type: ignore[method-assign]

    original_wrap = ssl.SSLContext.wrap_socket

    def wrap_socket(self, *args, **kwargs):
        _relax(self)
        return original_wrap(self, *args, **kwargs)

    ssl.SSLContext.wrap_socket = wrap_socket  # type: ignore[method-assign]

    def _patch_urllib3_create(module) -> None:
        original = getattr(module, "create_urllib3_context", None)
        if original is None or getattr(original, "_flyoci_patched", False):
            return

        def create_urllib3_context(*args, **kwargs):
            return _relax(original(*args, **kwargs))

        create_urllib3_context._flyoci_patched = True  # type: ignore[attr-defined]
        module.create_urllib3_context = create_urllib3_context

    for name in ("urllib3.util.ssl_", "urllib3.util", "urllib3.connection"):
        try:
            _patch_urllib3_create(sys.modules[name])
        except Exception:
            pass

    try:
        import urllib3.util.ssl_ as urllib3_ssl

        _patch_urllib3_create(urllib3_ssl)
        _patch_urllib3_create(sys.modules.get("urllib3.util"))
        _patch_urllib3_create(sys.modules.get("urllib3.connection"))
    except Exception:
        pass
