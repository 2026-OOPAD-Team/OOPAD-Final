"""Template context processors used app-wide.

Currently exposes one flag: ``is_teacher``. The navigation template
swaps its link set (我的儀表板 / 我的課程 / ...) when the viewer is a
faculty member, so the desktop nav needs cheap access to "is the
current user a teacher?" without re-running the lookup on every page.

The result is memoised on the request object so the same render that
hits both ``_nav.html`` and (e.g.) a sidebar that also checks the flag
doesn't pay the DB cost twice. Anonymous traffic short-circuits to
``False`` without touching the DB at all.
"""
from __future__ import annotations

from apps.core.models import TeacherRecord


def is_teacher(request) -> dict[str, bool]:
    """Expose ``is_teacher`` on every template.

    True iff:
      * the request is authenticated, and
      * a ``TeacherRecord`` row matches the username (the login flow
        binds the two together).

    ``User.is_staff`` is deliberately not part of the test: it grants a
    Django Admin session, so using it as the teacher marker meant the
    publicly printed demo teacher credential doubled as an admin login.
    ``TeacherRecord`` is the same source of truth
    ``apps.teacher.views.TeacherOnlyMixin`` authorises on.
    """
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return {"is_teacher": False}

    cached = getattr(request, "_is_teacher_cache", None)
    if cached is not None:
        return {"is_teacher": cached}

    flag = TeacherRecord.objects.filter(email=user.username).exists()
    request._is_teacher_cache = flag
    return {"is_teacher": flag}
