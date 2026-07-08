"""Unit tests for the safe_json_for_script helper (F04 stored-XSS fix).

The helper serializes data for embedding inside an inline
``<script type="application/json">`` block. A plain ``json.dumps`` does
NOT escape ``<`` or ``/``, so a value containing ``</script>`` can close
the script element early and inject markup. The helper must escape the
HTML-significant characters into their ``\\uXXXX`` JSON forms while
staying valid JSON that ``JSON.parse`` round-trips unchanged.
"""
from __future__ import annotations

import datetime
import json

from django.utils.safestring import SafeString

from apps.core.json_utils import safe_json_for_script


def test_escapes_script_close_and_html_chars() -> None:
    data = {"body": "</script><img src=x onerror=alert(1)>&amp;"}
    out = safe_json_for_script(data)
    # No bare sequence can break out of the <script> element.
    assert "</script>" not in out
    assert "<" not in out
    assert ">" not in out
    assert "&" not in out
    # The escaped forms are present instead.
    assert "\\u003c" in out
    assert "\\u003e" in out
    assert "\\u0026" in out


def test_round_trips_through_json_parse() -> None:
    data = {"body": "</script><b>x", "n": 3, "list": ["a", "<"]}
    out = safe_json_for_script(data)
    # A JSON parser (JSON.parse in the browser, json.loads here) decodes
    # the \uXXXX escapes back to the original values.
    assert json.loads(out) == data


def test_escapes_line_and_paragraph_separators() -> None:
    # U+2028 / U+2029 are valid in JSON strings but illegal as raw chars
    # in a JS string literal; escape them to keep older parsers safe.
    out = safe_json_for_script({"s": "a b c"})
    assert " " not in out
    assert " " not in out
    assert "\\u2028" in out
    assert "\\u2029" in out


def test_returns_marked_safe_string() -> None:
    out = safe_json_for_script({"ok": True})
    assert isinstance(out, SafeString)


def test_serializes_dates_via_django_encoder() -> None:
    # home_payload carries date objects; the helper must default to the
    # Django JSON encoder so those serialize instead of raising.
    out = safe_json_for_script({"d": datetime.date(2026, 7, 8)})
    assert json.loads(out) == {"d": "2026-07-08"}
