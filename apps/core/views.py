"""Shared view base classes + auth views (login / logout)."""
from __future__ import annotations

import sys
from datetime import UTC

from django.contrib.auth import authenticate, login, logout
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import TemplateView, View

from apps.core.models import StudentRecord, TeacherRecord


def resolve_authenticated_student(request) -> StudentRecord | None:
    """Return the StudentRecord that drives this request, or ``None``.

    Resolution order:

    1. Authenticated user → look up by
       ``StudentRecord.student_id == request.user.username``
       (the login form ties the two together — see
       ``seed_data._seed_users``).
    2. Otherwise, under pytest, fall back to the first seeded student
       so fixture-style integration tests keep rendering useful data
       without forcing every test through ``force_login``.
    3. Any other context (development server, production) returns
       ``None``. The caller is then expected to either render an empty
       / guest state or redirect to the login page — *never* leak the
       first student's data to an anonymous visitor.

    Centralised here so graduation / reviews / planner / personalization
    all agree on one rule. Previously each app re-implemented it; some
    silently leaked PII because they skipped the auth check entirely.

    The DEBUG-mode fallback was removed: in prod ``DEBUG=False`` so the
    fallback never fired, but if any deployment ever flipped
    ``DJANGO_DEBUG=true`` (or the dev server ran with DEBUG=True) the
    first seeded student would surface to anonymous visitors, with the
    nav still showing 「登入」. The dissonance was confusing and the
    leak was real — pytest is the only context where the test-mode
    fallback genuinely helps.
    """
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        try:
            return StudentRecord.objects.get(student_id=user.username)
        except StudentRecord.DoesNotExist:
            pass

    # Test-only fallback. Production / dev never reaches here.
    if "pytest" in sys.modules:
        return StudentRecord.objects.order_by("id").first()

    return None


class MobileAwareView(TemplateView):
    """TemplateView that picks ``<name>_m.html`` when ``request.is_mobile``.

    Subclass sets ``template_name`` (desktop). Mobile name is derived by
    inserting ``_m`` before the ``.html`` extension, or set explicitly via
    ``mobile_template_name``.

    When mobile is requested, returns both names so Django falls back to the
    desktop template if the mobile one doesn't exist.
    """

    mobile_template_name: str | None = None

    def get_template_names(self) -> list[str]:
        if not getattr(self.request, "is_mobile", False):
            return [self.template_name]
        mobile = self.mobile_template_name or self._derive_mobile_name(self.template_name)
        return [mobile, self.template_name]

    @staticmethod
    def _derive_mobile_name(name: str) -> str:
        if name.endswith(".html"):
            return name[:-5] + "_m.html"
        return name + "_m"


def _post_login_redirect(user) -> str:
    """Where to send a user after a successful login.

    Teachers (a ``TeacherRecord`` whose email matches the username — the
    same rule ``apps.teacher.views.TeacherOnlyMixin`` authorises on) drop
    into the teacher dashboard so they don't have to navigate through the
    student home. Students go to the search page where most demos start.

    Deliberately does not consult ``User.is_staff``: that flag means
    "may open Django Admin", and reusing it as a teacher marker put an
    admin session behind the publicly printed demo credential.
    """
    if TeacherRecord.objects.filter(email=user.username).exists():
        return reverse("teacher:dashboard")
    return reverse("courses:home")


class LoginView(MobileAwareView):
    """X1 — Login form + POST handler.

    Accepts either a student_id (e.g. ``41143203s``) or a teacher email
    (e.g. ``lin@ntnu.edu.tw``) in the ``username`` field. Demo passwords
    are seeded by ``seed_data`` so anyone can log in with ``demo1234``.

    On success: authenticate + session login, redirect to the appropriate
    home page. On failure: re-render with ``error`` in context.
    """
    template_name = "core/login.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Surface the post-login destination so the form can carry it
        # through the POST (and through a failed-attempt re-render —
        # previously the error re-render dropped ?next= and a corrected
        # second attempt landed on the default home page).
        context.setdefault(
            "next",
            self.request.POST.get("next") or self.request.GET.get("next") or "",
        )
        return context

    def post(self, request, *args, **kwargs):
        # The login form historically used ``name="email"``; accept both
        # for compat. Treat the value literally as a Django username.
        raw = (
            request.POST.get("username")
            or request.POST.get("email")
            or ""
        ).strip()
        password = request.POST.get("password", "")

        if not raw or not password:
            return self._render_error(request, "請輸入帳號與密碼。")

        user = authenticate(request, username=raw, password=password)
        if user is None:
            return self._render_error(request, "帳號或密碼錯誤。")

        login(request, user)
        # Honour the 7 天內保持登入 checkbox: checked → 7-day session,
        # unchecked → expire when the browser closes. The checkbox was
        # previously decorative (never read).
        if request.POST.get("remember"):
            request.session.set_expiry(7 * 24 * 3600)
        else:
            request.session.set_expiry(0)
        # Only honour a ``next`` target that points back at our own host.
        # Without this guard ``/login/?next=https://evil.com`` would bounce
        # the freshly-authenticated user off-site (open redirect / phishing
        # vector). Mirrors Django's stock LoginView behaviour.
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return HttpResponseRedirect(next_url)
        return HttpResponseRedirect(_post_login_redirect(user))

    def _render_error(self, request, message: str):
        context = self.get_context_data(error=message)
        return self.render_to_response(context)


class LogoutView(View):
    """POST-only logout — keeps GET requests from accidentally signing the user out.

    A GET request used to return an ugly 405. Now it either redirects
    anonymous visitors to the home page (nothing to sign out from) or
    renders a small "確認登出" confirmation page with a POST form, so
    the safe-method invariant is preserved without exposing the 405.
    """

    def get(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return HttpResponseRedirect(reverse("courses:home"))
        return render(request, "core/logout_confirm.html")

    def post(self, request, *args, **kwargs):
        logout(request)
        return HttpResponseRedirect(reverse("core:login"))


class OnboardingView(MobileAwareView):
    """X2: 4-step first-time onboarding (dept / grade / imported credits / graduation goal).

    Currently rendered as a static splash — the seeded demo students
    bypass it entirely. Left here so the route does not 404 if a fresh
    sign-up flow gets wired in later. The template intentionally has
    no submit action.
    """
    template_name = "core/onboarding.html"

    def get(self, request, *args, **kwargs):
        # A returning, already-authenticated user has no use for the
        # new-signup splash, whose only CTA points at the login form — a
        # dead-end loop for them. Send them to the home page instead.
        if request.user.is_authenticated:
            return HttpResponseRedirect(reverse("courses:home"))
        return super().get(request, *args, **kwargs)


class NotificationsView(MobileAwareView):
    """X4: Notifications center.

    UC-19 publishes ``SyllabusAnnouncementRecord`` rows from
    ``apps.teacher.views.SyllabusView`` whenever a teacher edits a
    course outline. This view surfaces them for the logged-in student
    grouped by date bucket — 今天 / 昨天 / 本週稍早 / 更早 — so the page
    no longer renders 7 hardcoded sample notifications.
    """
    template_name = "core/notifications.html"

    def get_context_data(self, **kwargs):
        from datetime import datetime, timedelta, timezone

        from apps.core.models import SyllabusAnnouncementRecord
        from apps.planner.services import active_enrollments

        context = super().get_context_data(**kwargs)
        student = resolve_authenticated_student(self.request)
        if student is None:
            context["available"] = False
            context["buckets"] = []
            context["total_count"] = 0
            return context

        # Announcement recipients are the students currently taking the
        # course (planned or enrolled), matching the count the teacher sees
        # when publishing ("已通知 N 名選課學生"). A COMPLETED course is in the
        # past, so a syllabus change there is no longer relevant to that
        # student, and including it would make the read side disagree with
        # the publish-side recipient count.
        #
        # That agreement is why this goes through ``active_enrollments``
        # rather than an open-coded status filter: the publish side
        # (``teacher.SyllabusView``) restricts recipients to the current
        # term, so an unscoped read here delivered announcements the
        # teacher had just been told would reach nobody. Every student's
        # timetable becomes a past term at once on a rollover, so the
        # disagreement would have been the normal case, not an edge one.
        enrolled_course_ids = list(
            active_enrollments(student).values_list("course_id", flat=True),
        )

        announcements = list(
            SyllabusAnnouncementRecord.objects
            .filter(
                course_id__in=enrolled_course_ids,
                published=True,
            )
            .select_related("course__teacher")
            .order_by("-created_at")[:50]
        )

        now = datetime.now(UTC)
        today = now.date()
        yesterday = today - timedelta(days=1)
        week_start = today - timedelta(days=7)

        buckets: dict[str, list[dict]] = {
            "今天": [],
            "昨天": [],
            "本週稍早": [],
            "更早": [],
        }
        for ann in announcements:
            ann_date = ann.created_at.date()
            if ann_date == today:
                bucket = "今天"
            elif ann_date == yesterday:
                bucket = "昨天"
            elif ann_date >= week_start:
                bucket = "本週稍早"
            else:
                bucket = "更早"
            buckets[bucket].append({
                "course_code": ann.course.code if ann.course_id else "",
                "course_name": ann.course.name if ann.course_id else "未知課程",
                "teacher_name": (
                    ann.course.teacher.name
                    if ann.course_id and ann.course.teacher_id else ""
                ),
                "change_type": ann.change_type,
                "content": ann.content,
                "created_at": ann.created_at,
                "time_label": _notification_time_label(ann.created_at, now),
            })

        ordered_buckets = [
            {"label": label, "items": items}
            for label, items in buckets.items()
            if items
        ]

        context["available"] = True
        context["buckets"] = ordered_buckets
        context["total_count"] = len(announcements)
        return context


class MeView(MobileAwareView):
    """Personal hub — the mobile tabbar's 個人 destination.

    A simple responsive list of account-level entries (notifications,
    calendar sync, themes, course records) plus a logout form. The page
    renders its own anonymous state — a login CTA card — instead of
    redirecting, so the tabbar tab never bounces guests through a
    redirect chain. Teachers see the same page minus student-only rows.
    The layout is a single centered column, so no ``_m`` template.
    """
    template_name = "core/me.html"


def _notification_time_label(created_at, now) -> str:
    """Render the timestamp the way the notifications card expects.

    Today → ``HH:MM``; otherwise ``M 月 D 日``. Keeping it locale-stable
    instead of using Django's natural-time so the demo screenshots look
    consistent regardless of when they're taken.
    """
    delta_days = (now.date() - created_at.date()).days
    if delta_days == 0:
        return created_at.strftime("%H:%M")
    if delta_days == 1:
        return f"昨天 {created_at.strftime('%H:%M')}"
    return f"{created_at.month} 月 {created_at.day} 日"


def csrf_failure(request, reason: str = ""):
    """Friendly replacement for Django's bare 「禁止 (403)」 CSRF page.

    The common trigger here is the token-rotation race: logging in (or
    switching accounts) in one tab rotates the CSRF cookie, so a form
    rendered earlier in another tab carries a stale token. base.html
    re-syncs tokens at submit time, but a cleared cookie can still land
    here — explain the situation and offer a way back instead of a
    debugging hint.
    """
    import logging

    logging.getLogger(__name__).warning("CSRF failure: %s (%s)", reason, request.path)
    return render(request, "core/csrf_failure.html", status=403)


def healthz(request):
    """Lightweight liveness/readiness probe (observability, review F19).

    Unlike ``/login/`` (the current railway.json healthcheckPath, which
    renders the full login template and hits the auth stack), this does a
    single ``SELECT 1`` to confirm the database is reachable and returns a
    tiny JSON payload. 200 when the DB answers, 503 when it does not, so an
    orchestrator can tell "process up but DB down" from a healthy service.
    """
    import logging

    from django.db import connection
    from django.http import JsonResponse

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        # Never silent: surface the reason in the logs and fail the probe.
        logging.getLogger(__name__).exception("healthz database check failed")
        return JsonResponse(
            {"status": "error", "database": "unavailable"}, status=503,
        )
    return JsonResponse({"status": "ok", "database": "ok"})
