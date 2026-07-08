"""JSON serialization helpers for safe inline ``<script>`` embedding.

Django templates that inline server data as JSON — e.g.
``<script type="application/json">{{ payload }}</script>`` — must not
emit the raw output of ``json.dumps``. A value containing ``</script>``
(or a bare ``<``) closes the script element early and lets an attacker
inject markup (stored XSS). ``safe_json_for_script`` escapes the
HTML-significant characters into their ``\\uXXXX`` JSON forms, which the
browser's ``JSON.parse`` decodes back transparently, and marks the
result safe so Django's autoescape leaves the JSON quotes intact.

This module lives in the ``apps`` layer and depends on Django. The pure
``domain`` layer must never import it (import-linter contract
``no-django-in-domain``).
"""
from __future__ import annotations

import json
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.utils.safestring import SafeString, mark_safe

# Characters that are legal inside a JSON string but dangerous (or, for
# the separators, historically illegal) when the JSON sits inside an
# inline <script> element. Each maps to its \uXXXX escape, which every
# conforming JSON parser decodes back to the original character.
_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    " ": "\\u2028",
    " ": "\\u2029",
}


def safe_json_for_script(
    data: Any,
    *,
    cls: type[json.JSONEncoder] = DjangoJSONEncoder,
    **dumps_kwargs: Any,
) -> SafeString:
    """Serialize ``data`` to JSON safe for an inline ``<script>`` block.

    Defaults to :class:`DjangoJSONEncoder` so dates/Decimals in payloads
    serialize the same way ``json.dumps(..., cls=DjangoJSONEncoder)``
    did. ``ensure_ascii`` is always forced to ``False`` (CJK stays
    readable); any caller-supplied value is ignored. The returned string
    is wrapped in :func:`mark_safe`, so render it with ``{{ value }}``
    (or the redundant ``{{ value|safe }}``) — never re-escape it through
    ``escapejs`` or ``|escape``.
    """
    dumps_kwargs.pop("ensure_ascii", None)
    raw = json.dumps(data, cls=cls, ensure_ascii=False, **dumps_kwargs)
    for char, escape in _ESCAPES.items():
        raw = raw.replace(char, escape)
    return mark_safe(raw)
