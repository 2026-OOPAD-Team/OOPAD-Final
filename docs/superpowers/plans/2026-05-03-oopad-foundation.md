# OOPAD-Final 地基實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 為 OOPAD-Final 期末專案建立完整的「地基」— Django + 純 OO Domain 分層、跨群介面契約測試、20 個 UC 的前端 Templates，讓 4 位組員能直接在 stub 上「填空」實作各自的 UC。

**Architecture:** 薄 Django app（views.py 只做 ORM↔domain 轉換）+ 厚 domain 純 OO（abstract + concrete 拆分；Composite / Strategy / Template Method / Memento / Observer 等 Pattern 在 domain 體現）。前端從 `frontend/` 高保真原型 porting 為 Django Templates。CI 用 import-linter 強制群間隔離。

**Tech Stack:** Python 3.12、Django 5.x、PostgreSQL（dev via Docker、test via SQLite）、pytest + pytest-django、import-linter、ruff、Tailwind via CDN、GitHub Actions、uv 管依賴。

**Spec reference:** `docs/superpowers/specs/2026-05-03-oopad-foundation-design.md`

---

## Phase A — Infrastructure（Tasks 1-7）

### Task 1: Initialize git repo + project metadata

**Files:**
- Create: `.gitignore`
- Create: `LICENSE`（MIT 即可，期末專案）
- Modify: `README.md`（已存在，更新 Phase 進度）

- [ ] **Step 1: Initialize git and add gitignore**

```bash
cd /home/camel0311/code/OOPAD-Final
git init -b main
```

Create `.gitignore`:

```gitignore
# Python
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
.venv/
venv/
env/
.pytest_cache/
.coverage
htmlcov/
.mypy_cache/
.ruff_cache/

# Django
*.log
local_settings.py
db.sqlite3
db.sqlite3-journal
media/
staticfiles/

# uv
.venv/

# Editor
.vscode/
.idea/
*.swp
.DS_Store

# Project
.design-fetch/
.env
.env.local
```

- [ ] **Step 2: First commit**

```bash
git add .gitignore README.md frontend/ architecture.html 期末Project規格.md docs/ .design-archive/ .claude/launch.json
git commit -m "chore: initial repo with design proposal, frontend prototype, and design archive"
```

- [ ] **Step 3: Create GitHub repo and push**

```bash
gh repo create <org>/OOPAD-Final --private --source=. --remote=origin --push
git branch --set-upstream-to=origin/main main
```

- [ ] **Step 4: Verify**

Run: `git log --oneline; git remote -v`
Expected: one commit visible, origin pointing to GitHub.

---

### Task 2: uv project init + dependencies

**Files:**
- Create: `pyproject.toml`
- Create: `uv.lock`（自動產生）

- [ ] **Step 1: Initialize uv and pyproject.toml**

```bash
uv init --python 3.12 --no-package
```

- [ ] **Step 2: Replace pyproject.toml with full config**

```toml
[project]
name = "oopad-final"
version = "0.1.0"
description = "NTNU Smart Course Scheduling System (CSC0005 OOAD final project)"
requires-python = ">=3.12"
dependencies = [
    "django>=5.0,<6.0",
    "psycopg[binary]>=3.2",
    "python-dotenv>=1.0",
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "pytest-django>=4.8",
    "pytest-cov>=5.0",
    "import-linter>=2.0",
    "ruff>=0.6",
]

[tool.pytest.ini_options]
DJANGO_SETTINGS_MODULE = "config.settings.test"
python_files = ["test_*.py"]
addopts = "-ra --strict-markers"
testpaths = ["tests"]

[tool.coverage.run]
source = ["domain", "apps"]
omit = ["*/migrations/*", "*/tests/*"]

[tool.coverage.report]
fail_under = 80
show_missing = true

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "N", "UP", "B", "C4", "SIM"]
```

- [ ] **Step 3: Sync dependencies**

```bash
uv sync
```

- [ ] **Step 4: Verify**

Run: `uv run python -c "import django; print(django.VERSION)"`
Expected: `(5, 0, X, 'final', 0)` or similar.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "chore: add uv-managed deps (Django 5, pytest, import-linter, ruff)"
```

---

### Task 3: Django project + 7 apps scaffolding

**Files:**
- Create: `manage.py`
- Create: `config/__init__.py`、`config/asgi.py`、`config/wsgi.py`、`config/urls.py`
- Create: `apps/__init__.py`
- Create: `apps/core/`、`apps/courses/`、`apps/planner/`、`apps/graduation/`、`apps/teacher/`、`apps/reviews/`、`apps/personalization/` 各 7 個 Django app
- Create: `domain/__init__.py`（空，後續填）

- [ ] **Step 1: Start Django project**

```bash
uv run django-admin startproject config .
```

- [ ] **Step 2: Create apps directory and 7 apps**

```bash
mkdir -p apps domain
touch apps/__init__.py domain/__init__.py
cd apps
for name in core courses planner graduation teacher reviews personalization; do
    uv run django-admin startapp "$name"
done
cd ..
```

- [ ] **Step 3: Update each app's apps.py to use dotted name**

For each `apps/<name>/apps.py`, change `name = '<name>'` to `name = 'apps.<name>'`. Example for `apps/core/apps.py`:

```python
from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
```

Repeat for the other 6 apps.

- [ ] **Step 4: Verify Django can find all apps**

```bash
uv run python manage.py check
```

Expected: `System check identified no issues (0 silenced).`

- [ ] **Step 5: Commit**

```bash
git add manage.py config/ apps/ domain/
git commit -m "feat: scaffold Django project with 7 apps (core/courses/planner/graduation/teacher/reviews/personalization)"
```

---

### Task 4: settings split (base / dev / prod / test)

**Files:**
- Delete: `config/settings.py`
- Create: `config/settings/__init__.py`、`base.py`、`dev.py`、`prod.py`、`test.py`

- [ ] **Step 1: Create settings package**

```bash
rm config/settings.py
mkdir config/settings
touch config/settings/__init__.py
```

- [ ] **Step 2: Write `config/settings/base.py`**

```python
"""Shared settings (imported by dev/prod/test)."""
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-secret-do-not-use-in-prod")
DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.courses",
    "apps.planner",
    "apps.graduation",
    "apps.teacher",
    "apps.reviews",
    "apps.personalization",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

LANGUAGE_CODE = "zh-hant"
TIME_ZONE = "Asia/Taipei"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
```

- [ ] **Step 3: Write `config/settings/dev.py`**

```python
"""Development settings — local PostgreSQL via docker-compose."""
from .base import *  # noqa: F403, F401

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "oopad",
        "USER": "oopad",
        "PASSWORD": "oopad",
        "HOST": "localhost",
        "PORT": "5432",
    }
}
```

- [ ] **Step 4: Write `config/settings/test.py`**

```python
"""Test settings — fast SQLite in-memory."""
from .base import *  # noqa: F403, F401

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Speed up password hashing in tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
```

- [ ] **Step 5: Write `config/settings/prod.py`**

```python
"""Production settings — env-driven."""
import os
from .base import *  # noqa: F403, F401

DEBUG = False
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.environ["DB_HOST"],
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}
```

- [ ] **Step 6: Update `manage.py` and `wsgi.py` to use `config.settings.dev`**

In `manage.py`, change `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")` to `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")`.

In `config/wsgi.py` and `config/asgi.py`, change `"config.settings"` to `"config.settings.prod"`.

- [ ] **Step 7: Verify**

```bash
DJANGO_SETTINGS_MODULE=config.settings.test uv run python manage.py check
```

Expected: `System check identified no issues (0 silenced).`

- [ ] **Step 8: Commit**

```bash
git add config/
git commit -m "feat: split settings into base/dev/prod/test"
```

---

### Task 5: PostgreSQL via docker-compose for dev

**Files:**
- Create: `docker-compose.yml`
- Create: `.env.example`

- [ ] **Step 1: Write `docker-compose.yml`**

```yaml
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: oopad
      POSTGRES_PASSWORD: oopad
      POSTGRES_DB: oopad
    ports:
      - "5432:5432"
    volumes:
      - oopad-db:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "oopad"]
      interval: 5s
      timeout: 5s
      retries: 5

volumes:
  oopad-db:
```

- [ ] **Step 2: Write `.env.example`**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev
DJANGO_SECRET_KEY=dev-only-replace-in-prod
```

- [ ] **Step 3: Verify db starts and migrations run**

```bash
docker compose up -d db
sleep 3
uv run python manage.py migrate
```

Expected: `Operations to perform: ... Applying ... OK` for all built-in migrations.

- [ ] **Step 4: Tear down for clean state**

```bash
docker compose down
```

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml .env.example
git commit -m "feat: add postgres docker-compose for dev"
```

---

### Task 6: pytest + import-linter + ruff configs

**Files:**
- Create: `.importlinter`
- Create: `tests/__init__.py`、`tests/conftest.py`、`tests/test_smoke.py`

- [ ] **Step 1: Write `.importlinter` (group isolation rules)**

```ini
[importlinter]
root_packages = domain, apps

[importlinter:contract:domain-layered]
name = Domain groups must not import each other's concrete classes
type = layers
layers =
    domain.search | domain.planner | domain.tools | domain.graduation | domain.teacher | domain.reviews | domain.personalization
    domain.core
ignore_imports =
    domain.* -> domain.core.*

[importlinter:contract:no-django-in-domain]
name = Pure domain must not depend on Django
type = forbidden
source_modules =
    domain
forbidden_modules =
    django
```

- [ ] **Step 2: Write `tests/__init__.py` (empty) and `tests/conftest.py` skeleton**

`tests/conftest.py`:

```python
"""Shared pytest fixtures.

Domain fixtures live in tests/domain/conftest.py (no Django).
Django fixtures live in tests/apps/conftest.py.
"""
```

- [ ] **Step 3: Write `tests/test_smoke.py`**

```python
"""Sanity check that pytest discovery works."""


def test_python_works() -> None:
    assert 1 + 1 == 2
```

- [ ] **Step 4: Run pytest**

```bash
uv run pytest -q
```

Expected: `1 passed`

- [ ] **Step 5: Run import-linter**

```bash
uv run lint-imports
```

Expected: `Contracts: 2 kept, 0 broken.`

- [ ] **Step 6: Run ruff**

```bash
uv run ruff check .
```

Expected: `All checks passed!`

- [ ] **Step 7: Commit**

```bash
git add .importlinter tests/
git commit -m "test: add pytest, import-linter, ruff configs and smoke test"
```

---

### Task 7: GitHub Actions CI

**Files:**
- Create: `.github/workflows/ci.yml`
- Create: `.github/PULL_REQUEST_TEMPLATE.md`

- [ ] **Step 1: Write `.github/workflows/ci.yml`**

```yaml
name: CI

on:
  pull_request:
  push:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Install uv
        uses: astral-sh/setup-uv@v3
        with:
          version: "latest"

      - name: Set up Python
        run: uv python install 3.12

      - name: Install dependencies
        run: uv sync

      - name: Ruff
        run: uv run ruff check .

      - name: Import-linter
        run: uv run lint-imports

      - name: Pytest with coverage
        run: uv run pytest --cov=domain --cov=apps --cov-report=term-missing --cov-report=xml

      - name: Upload coverage
        uses: actions/upload-artifact@v4
        with:
          name: coverage-xml
          path: coverage.xml
```

- [ ] **Step 2: Write `.github/PULL_REQUEST_TEMPLATE.md`**

```markdown
## 變更內容

<!-- 簡述這個 PR 做了什麼 -->

## 對應 UC / 模組

- [ ] UC-? · <模組>
- 負責人：

## Checklist

- [ ] 新增的 abstract / concrete 都有對應 unit test
- [ ] 跨群介面如有變動，已更新 `tests/contracts/` 並通知相關組員
- [ ] `uv run pytest` 全綠
- [ ] `uv run lint-imports` 全綠
- [ ] `uv run ruff check .` 全綠
- [ ] coverage ≥ 80%（CI 自動檢查）
```

- [ ] **Step 3: Commit and push**

```bash
git add .github/
git commit -m "ci: add GitHub Actions workflow (ruff + import-linter + pytest with coverage)"
git push
```

- [ ] **Step 4: Verify CI passes on first push**

Open the GitHub repo's Actions tab. Expected: workflow `CI` runs, all 4 steps green.

---

## Phase B — Domain Core（Tasks 8-13）

### Task 8: domain/core/observer.py — Subject + Observer + Event

**Files:**
- Create: `domain/core/__init__.py`
- Create: `domain/core/observer.py`
- Create: `tests/domain/__init__.py`、`tests/domain/core/__init__.py`、`tests/domain/core/test_observer.py`

- [ ] **Step 1: Write the failing tests**

`tests/domain/core/test_observer.py`:

```python
"""Tests for Subject/Observer base abstractions (domain/core/observer.py)."""
from dataclasses import dataclass
from domain.core.observer import Subject, Observer, Event


@dataclass(frozen=True)
class _Greeting(Event):
    msg: str


class _Recorder(Observer):
    def __init__(self) -> None:
        self.received: list[Event] = []

    def update(self, event: Event) -> None:
        self.received.append(event)


class _Speaker(Subject):
    def say(self, msg: str) -> None:
        self.notify(_Greeting(msg=msg))


def test_attach_then_notify_delivers_event() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)

    speaker.say("hi")

    assert len(recorder.received) == 1
    assert recorder.received[0].msg == "hi"  # type: ignore[attr-defined]


def test_detach_stops_delivery() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)
    speaker.detach(recorder)

    speaker.say("hi")

    assert recorder.received == []


def test_attach_same_observer_twice_only_delivers_once() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)
    speaker.attach(recorder)

    speaker.say("hi")

    assert len(recorder.received) == 1


def test_multiple_observers_each_get_event() -> None:
    speaker = _Speaker()
    a, b = _Recorder(), _Recorder()
    speaker.attach(a)
    speaker.attach(b)

    speaker.say("hello")

    assert len(a.received) == 1
    assert len(b.received) == 1
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/core/test_observer.py -v
```

Expected: `ModuleNotFoundError: No module named 'domain.core.observer'`

- [ ] **Step 3: Write the implementation**

`domain/core/__init__.py`: empty.

`domain/core/observer.py`:

```python
"""Subject / Observer / Event base abstractions for cross-module signaling.

Observer Pattern (GoF). Used by:
  - domain.teacher.SyllabusUpdate (Subject)  → notifies subscribed students
  - domain.reviews.ReviewFeed   (Subject)    → notifies feed subscribers (later)
  - domain.planner.TimetablePlanner          → reacts to syllabus changes (Observer)

Pure Python — must not import Django or domain.<group>.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    """Marker base for all domain events."""


class Observer(ABC):
    """Reacts to events emitted by a Subject."""

    @abstractmethod
    def update(self, event: Event) -> None:
        """Handle an emitted event."""


class Subject:
    """Mixin / base class — emits events to attached Observers.

    Concrete subjects either inherit Subject or compose one.
    """

    def __init__(self) -> None:
        self._observers: list[Observer] = []

    def attach(self, observer: Observer) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def detach(self, observer: Observer) -> None:
        if observer in self._observers:
            self._observers.remove(observer)

    def notify(self, event: Event) -> None:
        for observer in list(self._observers):
            observer.update(event)
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/core/test_observer.py -v
```

Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/core/__init__.py domain/core/observer.py tests/domain/
git commit -m "feat(core): add Subject/Observer/Event base abstractions"
```

---

### Task 9: domain/core/timeslot.py — TimeSlot

**Files:**
- Create: `domain/core/timeslot.py`
- Create: `tests/domain/core/test_timeslot.py`

- [ ] **Step 1: Write the failing tests**

`tests/domain/core/test_timeslot.py`:

```python
"""Tests for TimeSlot (domain/core/timeslot.py)."""
import pytest
from domain.core.timeslot import TimeSlot, WeekParity


def _slot(day: int, period: int, week: WeekParity = WeekParity.BOTH) -> TimeSlot:
    return TimeSlot(day=day, period=period, week_parity=week)


def test_same_day_same_period_overlaps() -> None:
    a = _slot(1, 3)
    b = _slot(1, 3)
    assert a.overlaps(b) is True


def test_different_day_does_not_overlap() -> None:
    assert _slot(1, 3).overlaps(_slot(2, 3)) is False


def test_different_period_does_not_overlap() -> None:
    assert _slot(1, 3).overlaps(_slot(1, 4)) is False


def test_odd_and_even_week_do_not_overlap() -> None:
    assert _slot(1, 3, WeekParity.ODD).overlaps(_slot(1, 3, WeekParity.EVEN)) is False


def test_odd_and_both_overlap() -> None:
    assert _slot(1, 3, WeekParity.ODD).overlaps(_slot(1, 3, WeekParity.BOTH)) is True


def test_invalid_day_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=0, period=3, week_parity=WeekParity.BOTH)
    with pytest.raises(ValueError):
        TimeSlot(day=6, period=3, week_parity=WeekParity.BOTH)


def test_invalid_period_rejected() -> None:
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=0, week_parity=WeekParity.BOTH)
    with pytest.raises(ValueError):
        TimeSlot(day=1, period=16, week_parity=WeekParity.BOTH)


def test_repr_is_human_readable() -> None:
    s = _slot(3, 5)
    assert "週三" in repr(s)
    assert "5" in repr(s)
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/core/test_timeslot.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write the implementation**

`domain/core/timeslot.py`:

```python
"""TimeSlot — atomic scheduling unit (one weekday × one period × week parity).

NTNU course periods: 1–15 (08:10 ~ 22:00).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class WeekParity(Enum):
    """Single / double-week scheduling. ``BOTH`` = every week (default)."""

    BOTH = "both"
    ODD = "odd"
    EVEN = "even"


_DAY_LABELS = {1: "週一", 2: "週二", 3: "週三", 4: "週四", 5: "週五"}


@dataclass(frozen=True)
class TimeSlot:
    """A single weekday × period × parity tuple.

    Args:
        day: 1 (Monday) – 5 (Friday).
        period: 1 – 15 (NTNU period number).
        week_parity: BOTH / ODD / EVEN.
    """

    day: int
    period: int
    week_parity: WeekParity = WeekParity.BOTH

    def __post_init__(self) -> None:
        if not 1 <= self.day <= 5:
            raise ValueError(f"day must be in 1..5, got {self.day}")
        if not 1 <= self.period <= 15:
            raise ValueError(f"period must be in 1..15, got {self.period}")

    def overlaps(self, other: TimeSlot) -> bool:
        """Return True if this slot conflicts with ``other``.

        Two slots overlap iff same day, same period, and parities are compatible
        (both BOTH, both same, or one is BOTH).
        """
        if self.day != other.day or self.period != other.period:
            return False
        return self._parity_overlaps(other.week_parity)

    def _parity_overlaps(self, other: WeekParity) -> bool:
        if self.week_parity == WeekParity.BOTH or other == WeekParity.BOTH:
            return True
        return self.week_parity == other

    def __repr__(self) -> str:
        parity = "" if self.week_parity == WeekParity.BOTH else f"({self.week_parity.value})"
        return f"TimeSlot[{_DAY_LABELS[self.day]} 第{self.period}節{parity}]"
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/core/test_timeslot.py -v
```

Expected: `8 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/core/timeslot.py tests/domain/core/test_timeslot.py
git commit -m "feat(core): add TimeSlot with single/double-week parity"
```

---

### Task 10: domain/core/teacher.py — Teacher

**Files:**
- Create: `domain/core/teacher.py`
- Create: `tests/domain/core/test_teacher.py`

- [ ] **Step 1: Write the failing tests**

`tests/domain/core/test_teacher.py`:

```python
"""Tests for Teacher (domain/core/teacher.py)."""
import pytest
from domain.core.teacher import Teacher


def test_teacher_has_required_fields() -> None:
    t = Teacher(name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授")
    assert t.name == "林軒田"
    assert t.email == "lin@ntnu.edu.tw"


def test_email_must_be_valid_format() -> None:
    with pytest.raises(ValueError):
        Teacher(name="X", email="not-an-email", department="CSIE", title="教授")


def test_full_label_combines_title_and_name() -> None:
    t = Teacher(name="陳怡君", email="chen@ntnu.edu.tw", department="MATH", title="副教授")
    assert t.full_label == "陳怡君 副教授"
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/core/test_teacher.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write the implementation**

`domain/core/teacher.py`:

```python
"""Teacher — course owner. Used by BaseCourse, evaluated by reviews."""
from __future__ import annotations

import re
from dataclasses import dataclass

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class Teacher:
    """Faculty member who owns one or more courses.

    Args:
        name: Display name (Chinese).
        email: Contact email.
        department: Department code (e.g. "CSIE").
        title: Position title (e.g. "教授" / "副教授" / "助理教授" / "兼任").
    """

    name: str
    email: str
    department: str
    title: str

    def __post_init__(self) -> None:
        if not _EMAIL_RE.match(self.email):
            raise ValueError(f"invalid email: {self.email!r}")

    @property
    def full_label(self) -> str:
        """Display string e.g. '林軒田 教授'."""
        return f"{self.name} {self.title}"
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/core/test_teacher.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/core/teacher.py tests/domain/core/test_teacher.py
git commit -m "feat(core): add Teacher with email validation"
```

---

### Task 11: domain/core/course.py — BaseCourse + 3 concrete subclasses

**Files:**
- Create: `domain/core/course.py`
- Create: `tests/domain/core/test_course.py`
- Create: `tests/domain/conftest.py`（共用 fixture）

- [ ] **Step 1: Write `tests/domain/conftest.py` with shared fixtures**

```python
"""Shared domain fixtures (no Django)."""
import pytest
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


@pytest.fixture
def teacher() -> Teacher:
    return Teacher(name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授")


@pytest.fixture
def slot_mon_3() -> TimeSlot:
    return TimeSlot(day=1, period=3)


@pytest.fixture
def slot_mon_4() -> TimeSlot:
    return TimeSlot(day=1, period=4)


@pytest.fixture
def slot_tue_3() -> TimeSlot:
    return TimeSlot(day=2, period=3)
```

- [ ] **Step 2: Write the failing tests**

`tests/domain/core/test_course.py`:

```python
"""Tests for BaseCourse + 3 concrete subclasses."""
import pytest
from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


def _make_required(teacher: Teacher, slots: list[TimeSlot]) -> RequiredCourse:
    return RequiredCourse(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        timeslots=tuple(slots),
        prereqs=(),
        teacher=teacher,
    )


def test_basecourse_is_abstract() -> None:
    with pytest.raises(TypeError):
        BaseCourse(  # type: ignore[abstract]
            code="X", name="Y", credits=3, timeslots=(), prereqs=(), teacher=None,
        )


def test_required_course_get_credits(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = _make_required(teacher, [slot_mon_3])
    assert c.get_credits() == 3


def test_two_courses_at_same_slot_conflict(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    a = _make_required(teacher, [slot_mon_3])
    b = ElectiveCourse(
        code="CSIE3210", name="演算法", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert a.conflicts(b) is True


def test_two_courses_at_different_slots_do_not_conflict(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    a = _make_required(teacher, [slot_mon_3])
    b = _make_required(teacher, [slot_tue_3])
    assert a.conflicts(b) is False


def test_general_edu_course_is_concrete(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    c = GeneralEduCourse(
        code="GETW1102", name="臺灣文學概論", credits=2,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    assert c.get_credits() == 2


def test_avg_rating_default_zero_when_no_reviews(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    c = _make_required(teacher, [slot_mon_3])
    assert c.get_avg_rating() == 0.0


def test_negative_credits_rejected(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    with pytest.raises(ValueError):
        RequiredCourse(
            code="X", name="Y", credits=-1,
            timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
        )
```

- [ ] **Step 3: Run tests, verify they fail**

```bash
uv run pytest tests/domain/core/test_course.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 4: Write the implementation**

`domain/core/course.py`:

```python
"""BaseCourse hierarchy — Inheritance Pattern (Ch.1 §9 Polymorphism).

  BaseCourse (abstract)
    ├ RequiredCourse
    ├ ElectiveCourse
    └ GeneralEduCourse

Each concrete subclass may override hooks for credit calculation, conflict
detection, and rating retrieval. Default behavior is shared in BaseCourse.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from domain.core.timeslot import TimeSlot

if TYPE_CHECKING:
    from domain.core.teacher import Teacher


@dataclass(frozen=True)
class GradeDist:
    """Historical grade distribution for a course offering."""

    a_plus_pct: float = 0.0
    a_pct: float = 0.0
    b_pct: float = 0.0
    c_pct: float = 0.0
    fail_pct: float = 0.0


@dataclass(frozen=True)
class BaseCourse(ABC):
    """Abstract base for all courses.

    Args:
        code: Course code (e.g. "CSIE2030").
        name: Course name (Chinese).
        credits: Credit hours (must be ≥ 0).
        timeslots: Tuple of TimeSlot objects this course occupies.
        prereqs: Tuple of prerequisite course codes.
        teacher: The Teacher who runs this course.
    """

    code: str
    name: str
    credits: int
    timeslots: tuple[TimeSlot, ...]
    prereqs: tuple[str, ...]
    teacher: Teacher

    def __post_init__(self) -> None:
        if self.credits < 0:
            raise ValueError(f"credits must be ≥ 0, got {self.credits}")
        # Force concrete subclass — abstract dataclass needs this guard.
        if type(self) is BaseCourse:
            raise TypeError("BaseCourse is abstract")

    def get_credits(self) -> int:
        return self.credits

    def conflicts(self, other: BaseCourse) -> bool:
        """Return True iff any timeslot of self overlaps any of ``other``."""
        return any(a.overlaps(b) for a in self.timeslots for b in other.timeslots)

    def get_avg_rating(self) -> float:
        """Average 4-dim rating. Default 0; concrete subclasses may override
        once a rating service is wired in (Group E).
        """
        return 0.0

    def get_grade_dist(self) -> GradeDist:
        """Historical grade distribution. Default empty; populated by
        HistoryAnalyzer (Group B+D+F)."""
        return GradeDist()

    @abstractmethod
    def category_label(self) -> str:
        """Human-readable category (Required / Elective / GenEd)."""


@dataclass(frozen=True)
class RequiredCourse(BaseCourse):
    """必修課程。"""

    def category_label(self) -> str:
        return "必修"


@dataclass(frozen=True)
class ElectiveCourse(BaseCourse):
    """選修課程。"""

    def category_label(self) -> str:
        return "選修"


@dataclass(frozen=True)
class GeneralEduCourse(BaseCourse):
    """通識課程。"""

    def category_label(self) -> str:
        return "通識"
```

- [ ] **Step 5: Run tests, verify they pass**

```bash
uv run pytest tests/domain/core/test_course.py -v
```

Expected: `7 passed`

- [ ] **Step 6: Commit**

```bash
git add domain/core/course.py tests/domain/conftest.py tests/domain/core/test_course.py
git commit -m "feat(core): add BaseCourse hierarchy (Required/Elective/GeneralEdu)"
```

---

### Task 12: domain/core/student.py — Student

**Files:**
- Create: `domain/core/student.py`
- Create: `tests/domain/core/test_student.py`

- [ ] **Step 1: Write the failing tests**

`tests/domain/core/test_student.py`:

```python
"""Tests for Student (domain/core/student.py)."""
from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


def _student() -> Student:
    return Student(student_id="41143203s", name="黃以謙", department="CSIE", grade=2)


def test_student_has_id_and_name() -> None:
    s = _student()
    assert s.student_id == "41143203s"
    assert s.name == "黃以謙"


def test_enroll_adds_course(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c)
    assert c in s.enrolled_courses


def test_enroll_idempotent(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c = RequiredCourse(
        code="CSIE2030", name="資料結構", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c)
    s.enroll(c)
    assert s.enrolled_courses.count(c) == 1


def test_total_credits_sums_enrolled(teacher: Teacher, slot_mon_3: TimeSlot) -> None:
    s = _student()
    c1 = RequiredCourse(
        code="A", name="A", credits=3,
        timeslots=(slot_mon_3,), prereqs=(), teacher=teacher,
    )
    s.enroll(c1)
    assert s.total_credits == 3
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/core/test_student.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write the implementation**

`domain/core/student.py`:

```python
"""Student — the central actor.

Holds enrolled courses, planned timetable versions, identity profiles
(major / double-major / minor / program), and authored reviews.

This module only defines the Student aggregate root; the lists it holds
reference types from other domain modules — those are forward-typed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    # Forward references — concrete types live in other groups.
    from domain.graduation.identity_profile import IdentityProfile
    from domain.planner.timetable_version import TimetableVersion
    from domain.reviews.base_review import BaseReview


@dataclass
class Student:
    """A university student, the central actor.

    Args:
        student_id: NTNU student ID (e.g. "41143203s").
        name: Display name.
        department: Department code.
        grade: Year of study (1–4 for undergrad, 5+ for delayed graduation).
    """

    student_id: str
    name: str
    department: str
    grade: int
    enrolled_courses: list[BaseCourse] = field(default_factory=list)
    planned_versions: list[TimetableVersion] = field(default_factory=list)
    identity_profiles: list[IdentityProfile] = field(default_factory=list)
    authored_reviews: list[BaseReview] = field(default_factory=list)

    def enroll(self, course: BaseCourse) -> None:
        """Add ``course`` to enrolled list (idempotent)."""
        if course not in self.enrolled_courses:
            self.enrolled_courses.append(course)

    def drop(self, course: BaseCourse) -> None:
        """Remove ``course`` from enrolled list (no-op if not enrolled)."""
        if course in self.enrolled_courses:
            self.enrolled_courses.remove(course)

    @property
    def total_credits(self) -> int:
        """Sum of credits across enrolled courses."""
        return sum(c.get_credits() for c in self.enrolled_courses)
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/core/test_student.py -v
```

Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/core/student.py tests/domain/core/test_student.py
git commit -m "feat(core): add Student aggregate root"
```

---

### Task 13: Domain core coverage check

- [ ] **Step 1: Run all domain core tests with coverage**

```bash
uv run pytest tests/domain/ --cov=domain.core --cov-report=term-missing
```

Expected: total coverage ≥ 90%; all tests green.

- [ ] **Step 2: If any module < 90%, add missing-branch tests**

Common gaps: `__post_init__` validators, edge cases in `overlaps`, `enroll` idempotency. Add tests until ≥ 90%.

- [ ] **Step 3: Run import-linter**

```bash
uv run lint-imports
```

Expected: `Contracts: 2 kept, 0 broken.`

- [ ] **Step 4: Commit any added tests**

```bash
git add tests/domain/
git commit -m "test(core): bring domain.core coverage to ≥90%"
```

---

## Phase C — Group Abstracts + Contracts（Tasks 14-23）

### Task 14: domain/search/ — FilterStrategy ABC + SearchFacade

**Files:**
- Create: `domain/search/__init__.py`
- Create: `domain/search/filter_strategy.py`
- Create: `domain/search/search_facade.py`
- Create: `tests/domain/search/__init__.py`、`tests/domain/search/test_filter_strategy.py`、`tests/domain/search/test_search_facade.py`

- [ ] **Step 1: Write failing tests for FilterStrategy and SearchFacade**

`tests/domain/search/test_filter_strategy.py`:

```python
"""Contract tests for FilterStrategy ABC."""
import pytest
from domain.search.filter_strategy import FilterStrategy, SearchContext
from domain.core.course import BaseCourse


def test_filter_strategy_is_abstract() -> None:
    with pytest.raises(TypeError):
        FilterStrategy()  # type: ignore[abstract]


def test_concrete_strategy_must_implement_apply() -> None:
    class _Bad(FilterStrategy):
        pass

    with pytest.raises(TypeError):
        _Bad()  # type: ignore[abstract]


def test_search_context_carries_student_and_extras() -> None:
    ctx = SearchContext(student=None, extras={"max_credits": 18})
    assert ctx.extras["max_credits"] == 18
```

`tests/domain/search/test_search_facade.py`:

```python
"""Tests for SearchFacade — the entry point that chains strategies."""
from domain.search.search_facade import SearchFacade
from domain.search.filter_strategy import FilterStrategy, SearchContext


class _AcceptAll(FilterStrategy):
    def apply(self, courses, context):
        return list(courses)


class _RejectAll(FilterStrategy):
    def apply(self, courses, context):
        return []


def test_no_strategies_returns_all_courses() -> None:
    facade = SearchFacade(strategies=[])
    out = facade.search(courses=[1, 2, 3], context=SearchContext(student=None))
    assert out == [1, 2, 3]


def test_strategies_compose_in_order() -> None:
    facade = SearchFacade(strategies=[_AcceptAll(), _RejectAll()])
    out = facade.search(courses=[1, 2], context=SearchContext(student=None))
    assert out == []
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/search/ -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write skeleton implementation**

`domain/search/__init__.py`: empty.

`domain/search/filter_strategy.py`:

```python
"""FilterStrategy — Strategy Pattern for course filtering.

Owner: 呂益鈞 (Group A, UC-1, UC-2)
Concrete subclasses to be added by owner:
  - ConflictFilter        (UC-1: 不衝堂篩選)
  - TimeSlotGridFilter    (UC-1: 時段格子點選)
  - RatingFilter          (filter by avg rating ≥ N)
  - GradeDistFilter       (filter by A+ rate ≥ N%)
  - NLQueryCommand        (UC-2: 自然語言 → strategy chain)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass
class SearchContext:
    """Context passed to every strategy. Holds the student and arbitrary extras
    (slot grid selection, requested credit count, etc.)."""

    student: Student | None
    extras: dict[str, Any] = field(default_factory=dict)


class FilterStrategy(ABC):
    """Single-responsibility filter. Composable via SearchFacade."""

    @abstractmethod
    def apply(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        """Return the subset of ``courses`` matching this strategy.

        Must be pure — no I/O, no mutation of inputs.
        """
```

`domain/search/search_facade.py`:

```python
"""SearchFacade — entry point for course search.

Composes a list of FilterStrategy instances and applies them in order.
Empty strategy list is allowed (returns all courses).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from domain.search.filter_strategy import FilterStrategy, SearchContext

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


@dataclass
class SearchFacade:
    """Apply a chain of filter strategies to a course list."""

    strategies: list[FilterStrategy]

    def search(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        result = list(courses)
        for strategy in self.strategies:
            result = strategy.apply(result, context)
        return result
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/search/ -v
```

Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/search/ tests/domain/search/
git commit -m "feat(search): add FilterStrategy ABC + SearchFacade entry point"
```

---

### Task 15: domain/planner/ — TimetableMemento (full impl)

**Files:**
- Create: `domain/planner/__init__.py`
- Create: `domain/planner/memento.py`
- Create: `domain/planner/timetable_version.py`
- Create: `tests/domain/planner/__init__.py`、`tests/domain/planner/test_memento.py`

- [ ] **Step 1: Write failing tests**

`tests/domain/planner/test_memento.py`:

```python
"""Tests for TimetableMemento + TimetableVersion."""
from domain.planner.memento import TimetableMemento
from domain.planner.timetable_version import TimetableVersion


def test_version_is_immutable_snapshot() -> None:
    v = TimetableVersion(version_id="v1", course_codes=("CSIE2030",))
    # frozen dataclass — should not allow mutation
    import pytest
    with pytest.raises(Exception):
        v.version_id = "v2"  # type: ignore[misc]


def test_memento_captures_version_set() -> None:
    versions = [TimetableVersion("v1", ("A",)), TimetableVersion("v2", ("B",))]
    m = TimetableMemento(versions=tuple(versions), active_version_id="v1")
    assert m.active_version_id == "v1"
    assert len(m.versions) == 2


def test_memento_lookup_active_version() -> None:
    versions = [TimetableVersion("v1", ("A",)), TimetableVersion("v2", ("B",))]
    m = TimetableMemento(versions=tuple(versions), active_version_id="v2")
    assert m.get_active().course_codes == ("B",)
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/planner/test_memento.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write implementation**

`domain/planner/__init__.py`: empty.

`domain/planner/timetable_version.py`:

```python
"""TimetableVersion — one saved version of a student's timetable.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TimetableVersion:
    """An immutable snapshot of a student's chosen courses.

    Args:
        version_id: Stable opaque ID (e.g. "v1", "spring-conservative").
        course_codes: Tuple of course codes in this version.
    """

    version_id: str
    course_codes: tuple[str, ...]
```

`domain/planner/memento.py`:

```python
"""TimetableMemento — Memento Pattern for undo/redo.

Captures a snapshot of all TimetableVersions plus which one is active.
TimetablePlanner pushes Mementos onto an undo stack; undo() pops and restores.

Owner: 黃以謙 + 張呈義 (Group B+D+F, UC-5)
"""
from __future__ import annotations

from dataclasses import dataclass

from domain.planner.timetable_version import TimetableVersion


@dataclass(frozen=True)
class TimetableMemento:
    """Frozen snapshot of all versions + the active one."""

    versions: tuple[TimetableVersion, ...]
    active_version_id: str

    def get_active(self) -> TimetableVersion:
        """Return the active TimetableVersion. Raises KeyError if not found."""
        for v in self.versions:
            if v.version_id == self.active_version_id:
                return v
        raise KeyError(f"active_version_id {self.active_version_id!r} not in versions")
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/planner/test_memento.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/planner/__init__.py domain/planner/memento.py domain/planner/timetable_version.py tests/domain/planner/
git commit -m "feat(planner): add TimetableVersion + Memento (full impl)"
```

---

### Task 16: domain/planner/ — TimetablePlanner skeleton + ConflictDetector ABC

**Files:**
- Create: `domain/planner/conflict_detector.py`
- Create: `domain/planner/timetable_planner.py`
- Create: `tests/domain/planner/test_planner_skeleton.py`

- [ ] **Step 1: Write failing tests for skeleton structure**

`tests/domain/planner/test_planner_skeleton.py`:

```python
"""Skeleton-level tests for TimetablePlanner — ensure signatures + stub raise.

Concrete behavior tests are added by 黃以謙 + 張呈義 when they implement.
"""
import pytest
from domain.planner.timetable_planner import TimetablePlanner


def test_add_candidate_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.add_candidate("mon-3", course=None)


def test_generate_combinations_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-3"):
        planner.generate_combinations()


def test_undo_raises_not_implemented() -> None:
    planner = TimetablePlanner.__new__(TimetablePlanner)
    planner._candidates = {}
    planner._versions = []
    planner._undo_stack = []
    planner._redo_stack = []
    with pytest.raises(NotImplementedError, match="UC-5"):
        planner.undo()
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/planner/test_planner_skeleton.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write implementation skeleton**

`domain/planner/conflict_detector.py`:

```python
"""ConflictDetector — pairwise timetable conflict checks.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


class ConflictDetector(ABC):
    """Detect time conflicts between courses."""

    @abstractmethod
    def find_conflicts(
        self, courses: list[BaseCourse]
    ) -> list[tuple[BaseCourse, BaseCourse]]:
        """Return all pairs of courses that conflict in time."""

    @abstractmethod
    def is_valid_combination(self, courses: list[BaseCourse]) -> bool:
        """Return True iff no two courses in the list conflict."""
```

`domain/planner/timetable_planner.py`:

```python
"""TimetablePlanner — multi-version planner with undo/redo.

UC-3: build candidate buckets and enumerate conflict-free combinations.
UC-4: side-by-side compare (uses save_version + caller picks 2-3).
UC-5: undo / redo via Memento stack.

Owner: 黃以謙 + 張呈義 (Group B+D+F)
Depends on: domain.graduation.tracker.GraduationTracker (cross-group, see contract)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from domain.planner.memento import TimetableMemento
from domain.planner.timetable_version import TimetableVersion

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student
    from domain.graduation.tracker import GraduationTracker


class TimetablePlanner:
    """Aggregate root for UC-3 / UC-4 / UC-5.

    Args:
        student: The owning student.
        tracker: Cross-group dependency. See tests/contracts/.
    """

    def __init__(self, student: Student, tracker: GraduationTracker) -> None:
        self.student = student
        self.tracker = tracker
        self._candidates: dict[str, list[BaseCourse]] = {}
        self._versions: list[TimetableVersion] = []
        self._undo_stack: list[TimetableMemento] = []
        self._redo_stack: list[TimetableMemento] = []

    def add_candidate(self, slot_key: str, course: BaseCourse) -> None:
        """UC-3 step 1: add a candidate course to a slot bucket.

        Each slot may hold up to 5 candidates (NFR — combination explosion guard).
        Owner: 張呈義
        """
        raise NotImplementedError("UC-3 待 張呈義 實作")

    def generate_combinations(self) -> list[TimetableVersion]:
        """UC-3 step 2: enumerate all conflict-free combinations of candidates.

        Returns:
            All TimetableVersion objects whose courses do not pairwise conflict.
            Empty list if no valid combination exists.

        Performance: must complete in < 2 s for ≤ 5 candidates per slot (NFR-3).
        See contract: tests/contracts/test_planner_graduation.py
        Owner: 黃以謙
        """
        raise NotImplementedError("UC-3 待 黃以謙 實作")

    def save_version(self, version: TimetableVersion) -> None:
        """Persist a version. Owner: 張呈義"""
        raise NotImplementedError("UC-3 待 張呈義 實作")

    def undo(self) -> TimetableVersion:
        """UC-5: pop last memento, push current to redo stack, return restored version.

        Raises:
            IndexError: if undo stack is empty.

        Owner: 黃以謙
        """
        raise NotImplementedError("UC-5 待 黃以謙 實作")

    def redo(self) -> TimetableVersion:
        """UC-5: inverse of undo. Owner: 黃以謙"""
        raise NotImplementedError("UC-5 待 黃以謙 實作")
```

- [ ] **Step 4: Run tests, verify skeleton tests pass**

```bash
uv run pytest tests/domain/planner/test_planner_skeleton.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/planner/conflict_detector.py domain/planner/timetable_planner.py tests/domain/planner/test_planner_skeleton.py
git commit -m "feat(planner): add TimetablePlanner skeleton + ConflictDetector ABC"
```

---

### Task 17: domain/tools/ — 4 stub classes + dataclasses

**Files:**
- Create: `domain/tools/__init__.py`
- Create: `domain/tools/history_analyzer.py`
- Create: `domain/tools/enrollment_simulator.py`
- Create: `domain/tools/email_template.py`
- Create: `domain/tools/slot_recommender.py`
- Create: `tests/domain/tools/__init__.py`、`tests/domain/tools/test_skeletons.py`

- [ ] **Step 1: Write failing skeleton tests**

`tests/domain/tools/test_skeletons.py`:

```python
"""Skeleton tests for Group B+D+F tools."""
import pytest
from domain.tools.email_template import EmailTemplateGenerator
from domain.tools.enrollment_simulator import EnrollmentSimulator, EnrollmentReport
from domain.tools.history_analyzer import HistoryAnalyzer, OfferingPrediction
from domain.tools.slot_recommender import SlotRecommender


def test_history_analyzer_predict_raises() -> None:
    h = HistoryAnalyzer()
    with pytest.raises(NotImplementedError, match="UC-9"):
        h.predict_offerings(["CSIE2030"])


def test_enrollment_simulator_simulate_raises() -> None:
    s = EnrollmentSimulator()
    with pytest.raises(NotImplementedError, match="UC-14"):
        s.simulate([], identity=None)


def test_email_template_raises() -> None:
    e = EmailTemplateGenerator()
    with pytest.raises(NotImplementedError, match="UC-15"):
        e.generate(course=None)


def test_slot_recommender_raises() -> None:
    r = SlotRecommender()
    with pytest.raises(NotImplementedError, match="UC-10"):
        r.recommend(student=None, empty_slots=[])


def test_enrollment_report_dataclass_shape() -> None:
    rep = EnrollmentReport(course_code="CSIE2030", probability=0.62, sample_size=120)
    assert rep.probability == 0.62


def test_offering_prediction_dataclass_shape() -> None:
    p = OfferingPrediction(course_code="CSIE2030", semester="2026-1", confidence=0.8)
    assert p.confidence == 0.8
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/tools/test_skeletons.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write skeleton implementations**

`domain/tools/__init__.py`: empty.

`domain/tools/history_analyzer.py`:

```python
"""HistoryAnalyzer — UC-9 four-year planning + UC-8 offering prediction.

Owner: 黃以謙 + 張呈義
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OfferingPrediction:
    """Predicted future offering of a course."""

    course_code: str
    semester: str
    confidence: float  # 0.0 – 1.0


class HistoryAnalyzer:
    """Encapsulates historical course-offering and grade-distribution queries."""

    def predict_offerings(self, course_codes: list[str]) -> list[OfferingPrediction]:
        """Predict which semesters the given courses will be offered.

        Owner: 張呈義
        """
        raise NotImplementedError("UC-9 待 張呈義 實作")
```

`domain/tools/enrollment_simulator.py`:

```python
"""EnrollmentSimulator — UC-14 first-stage enrollment lottery simulation.

Owner: 黃以謙 + 張呈義
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.graduation.identity_profile import IdentityProfile


@dataclass(frozen=True)
class EnrollmentReport:
    """Predicted enrollment chance for a single course."""

    course_code: str
    probability: float  # 0.0 – 1.0
    sample_size: int


class EnrollmentSimulator:
    """Estimate the probability a student gets each course in stage-1 lottery."""

    def simulate(
        self, course_codes: list[str], identity: IdentityProfile | None
    ) -> list[EnrollmentReport]:
        """Owner: 黃以謙"""
        raise NotImplementedError("UC-14 待 黃以謙 實作")
```

`domain/tools/email_template.py`:

```python
"""EmailTemplateGenerator — UC-15 add-class petition email.

Owner: 張呈義
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


class EmailTemplateGenerator:
    """Produce ``mailto:`` URLs for add-class petitions."""

    def generate(self, course: BaseCourse | None) -> str:
        """Return a mailto URL with subject + body filled in.

        Owner: 張呈義
        """
        raise NotImplementedError("UC-15 待 張呈義 實作")
```

`domain/tools/slot_recommender.py`:

```python
"""SlotRecommender — UC-10 empty-slot course recommendation.

Owner: 黃以謙
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student
    from domain.core.timeslot import TimeSlot


class SlotRecommender:
    """Suggest courses to fill a student's empty slots."""

    def recommend(
        self, student: Student | None, empty_slots: list[TimeSlot]
    ) -> list[BaseCourse]:
        """Rank candidates by graduation urgency × course rating.

        Owner: 黃以謙
        """
        raise NotImplementedError("UC-10 待 黃以謙 實作")
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/tools/ -v
```

Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/tools/ tests/domain/tools/
git commit -m "feat(tools): add HistoryAnalyzer/EnrollmentSimulator/EmailTemplate/SlotRecommender skeletons"
```

---

### Task 18: domain/graduation/ — RuleNode Composite (full impl)

**Files:**
- Create: `domain/graduation/__init__.py`
- Create: `domain/graduation/rule_node.py`
- Create: `tests/domain/graduation/__init__.py`、`tests/domain/graduation/test_rule_node.py`

- [ ] **Step 1: Write failing tests**

`tests/domain/graduation/test_rule_node.py`:

```python
"""Tests for RuleNode Composite (full impl)."""
import pytest
from domain.graduation.rule_node import (
    CreditRule,
    RuleGroup,
    RuleNode,
    RuleResult,
)


def _credit(code_prefix: str, required: int) -> CreditRule:
    return CreditRule(name=code_prefix, code_prefix=code_prefix, required_credits=required)


def test_credit_rule_passes_when_credits_meet_threshold() -> None:
    r = _credit("CSIE", 60)
    result = r.evaluate(taken_credits={"CSIE": 65})
    assert result.satisfied is True
    assert result.deficit == 0


def test_credit_rule_reports_deficit() -> None:
    r = _credit("CSIE", 60)
    result = r.evaluate(taken_credits={"CSIE": 40})
    assert result.satisfied is False
    assert result.deficit == 20


def test_rule_group_all_passes_when_every_child_passes() -> None:
    g = RuleGroup(name="主修畢業", children=[
        _credit("CSIE", 60),
        _credit("MATH", 12),
    ])
    result = g.evaluate(taken_credits={"CSIE": 60, "MATH": 12})
    assert result.satisfied is True
    assert result.deficit == 0


def test_rule_group_deficit_sums_children() -> None:
    g = RuleGroup(name="主修畢業", children=[
        _credit("CSIE", 60),
        _credit("MATH", 12),
    ])
    result = g.evaluate(taken_credits={"CSIE": 50, "MATH": 8})
    assert result.satisfied is False
    assert result.deficit == 14  # 10 + 4


def test_nested_rule_groups_traverse_recursively() -> None:
    inner = RuleGroup(name="必修", children=[_credit("CSIE", 30)])
    outer = RuleGroup(name="主修", children=[inner, _credit("MATH", 12)])
    result = outer.evaluate(taken_credits={"CSIE": 25, "MATH": 8})
    assert result.satisfied is False
    assert result.deficit == 9  # 5 + 4


def test_rule_node_is_abstract() -> None:
    with pytest.raises(TypeError):
        RuleNode()  # type: ignore[abstract]
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/graduation/test_rule_node.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write full implementation**

`domain/graduation/__init__.py`: empty.

`domain/graduation/rule_node.py`:

```python
"""RuleNode — Composite Pattern for graduation requirement trees.

  RuleNode (abstract)
    ├ RuleGroup    (composite — children are RuleNodes)
    └ CreditRule   (leaf — required credits per code-prefix bucket)

This is the canonical Composite Pattern example for the project. Group C
(蔡政翰) writes IdentityProfile subclasses that build trees out of these.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RuleResult:
    """Outcome of evaluating a RuleNode against a student's taken credits."""

    name: str
    satisfied: bool
    deficit: int  # credits still needed (0 if satisfied)


class RuleNode(ABC):
    """Tree node — either a RuleGroup (internal) or CreditRule (leaf)."""

    name: str

    @abstractmethod
    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        """Compute satisfied/deficit for this node.

        Args:
            taken_credits: Mapping from code-prefix bucket → credits earned.
                e.g. ``{"CSIE": 65, "MATH": 12, "GE": 24}``.
        """


@dataclass(frozen=True)
class CreditRule(RuleNode):
    """Leaf rule: require ≥ ``required_credits`` from a single bucket."""

    name: str
    code_prefix: str
    required_credits: int

    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        earned = taken_credits.get(self.code_prefix, 0)
        deficit = max(0, self.required_credits - earned)
        return RuleResult(
            name=self.name,
            satisfied=deficit == 0,
            deficit=deficit,
        )


@dataclass(frozen=True)
class RuleGroup(RuleNode):
    """Composite rule: AND of all children. Deficit is the sum of child deficits."""

    name: str
    children: list[RuleNode] = field(default_factory=list)

    def evaluate(self, taken_credits: dict[str, int]) -> RuleResult:
        results = [child.evaluate(taken_credits) for child in self.children]
        total_deficit = sum(r.deficit for r in results)
        return RuleResult(
            name=self.name,
            satisfied=total_deficit == 0,
            deficit=total_deficit,
        )
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/graduation/test_rule_node.py -v
```

Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/graduation/__init__.py domain/graduation/rule_node.py tests/domain/graduation/
git commit -m "feat(graduation): add RuleNode Composite (full impl) — Composite Pattern reference"
```

---

### Task 19: domain/graduation/ — IdentityProfile ABC + GraduationTracker ABC

**Files:**
- Create: `domain/graduation/identity_profile.py`
- Create: `domain/graduation/tracker.py`
- Create: `tests/domain/graduation/test_identity_profile_skeleton.py`、`test_tracker_skeleton.py`

- [ ] **Step 1: Write failing tests**

`tests/domain/graduation/test_identity_profile_skeleton.py`:

```python
"""Skeleton tests for IdentityProfile ABC."""
import pytest
from domain.graduation.identity_profile import IdentityProfile


def test_identity_profile_is_abstract() -> None:
    with pytest.raises(TypeError):
        IdentityProfile()  # type: ignore[abstract]
```

`tests/domain/graduation/test_tracker_skeleton.py`:

```python
"""Skeleton tests for GraduationTracker ABC + DeficitReport."""
import pytest
from domain.graduation.tracker import DeficitReport, GraduationTracker


def test_tracker_is_abstract() -> None:
    with pytest.raises(TypeError):
        GraduationTracker()  # type: ignore[abstract]


def test_deficit_report_dataclass_shape() -> None:
    r = DeficitReport(per_identity={"主修": 12, "輔修": 6}, can_graduate=False)
    assert r.per_identity["主修"] == 12
    assert r.can_graduate is False
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/graduation/test_identity_profile_skeleton.py tests/domain/graduation/test_tracker_skeleton.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write implementations**

`domain/graduation/identity_profile.py`:

```python
"""IdentityProfile ABC — multi-identity credit tracking (UC-6).

  IdentityProfile (abstract)
    ├ Major          (concrete, by 蔡政翰)
    ├ DoubleMajor    (concrete, by 蔡政翰)
    ├ Minor          (concrete, by 蔡政翰)
    └ Program        (concrete, by 蔡政翰)

Owner: 蔡政翰 (Group C)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.graduation.rule_node import RuleNode, RuleResult


class IdentityProfile(ABC):
    """A student identity (主修/雙主修/輔修/學程) with its own rule tree."""

    @abstractmethod
    def get_rules(self) -> RuleNode:
        """Return the root RuleNode for this identity."""

    @abstractmethod
    def check_credits(self, taken_credits: dict[str, int]) -> RuleResult:
        """Evaluate the rules against the given credit map."""

    @abstractmethod
    def get_deficit(self, taken_credits: dict[str, int]) -> int:
        """Total credits still needed for this identity to graduate."""
```

`domain/graduation/tracker.py`:

```python
"""GraduationTracker ABC + DeficitReport.

Group C entry point. Used by Group B+D+F's TimetablePlanner via
the cross-group contract — see tests/contracts/test_planner_graduation.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.planner.timetable_version import TimetableVersion


@dataclass(frozen=True)
class DeficitReport:
    """Per-identity remaining credits + overall feasibility."""

    per_identity: dict[str, int]  # identity name → credits still needed
    can_graduate: bool


class GraduationTracker(ABC):
    """Aggregate the credit deficit for a student across all their identities."""

    @abstractmethod
    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        """Compute the deficit assuming the student takes ``version``.

        Owner: 蔡政翰
        """
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/graduation/ -v
```

Expected: `9 passed`（含前一 task 的 6 + 此 task 的 3）

- [ ] **Step 5: Commit**

```bash
git add domain/graduation/identity_profile.py domain/graduation/tracker.py tests/domain/graduation/
git commit -m "feat(graduation): add IdentityProfile and GraduationTracker ABCs + DeficitReport"
```

---

### Task 20: domain/teacher/ — SyllabusUpdate (Subject) skeleton

**Files:**
- Create: `domain/teacher/__init__.py`
- Create: `domain/teacher/syllabus_update.py`
- Create: `domain/teacher/teacher_portal.py`
- Create: `tests/domain/teacher/__init__.py`、`tests/domain/teacher/test_syllabus_update.py`

- [ ] **Step 1: Write failing tests**

`tests/domain/teacher/test_syllabus_update.py`:

```python
"""Tests for SyllabusUpdate (Subject)."""
import pytest
from domain.core.observer import Event, Observer
from domain.teacher.syllabus_update import SyllabusChangedEvent, SyllabusUpdate


class _Listener(Observer):
    def __init__(self) -> None:
        self.events: list[Event] = []

    def update(self, event: Event) -> None:
        self.events.append(event)


def test_syllabus_changed_event_is_event_subclass() -> None:
    e = SyllabusChangedEvent(course_code="CSIE2030", changes={"grading": "more participation"})
    assert isinstance(e, Event)


def test_publish_raises_not_implemented_until_owner_fills() -> None:
    s = SyllabusUpdate()
    with pytest.raises(NotImplementedError, match="UC-19"):
        s.publish(course=None, changes={})


def test_subject_attach_works_on_skeleton() -> None:
    s = SyllabusUpdate()
    listener = _Listener()
    s.attach(listener)
    s.notify(SyllabusChangedEvent(course_code="X", changes={}))
    assert len(listener.events) == 1
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/domain/teacher/test_syllabus_update.py -v
```

Expected: `ModuleNotFoundError`

- [ ] **Step 3: Write skeleton implementation**

`domain/teacher/__init__.py`: empty.

`domain/teacher/syllabus_update.py`:

```python
"""SyllabusUpdate — UC-19: teacher publishes syllabus changes, students notified.

Subject side of an Observer Pattern. The owner fills in ``publish``;
``notify`` is inherited from Subject.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from domain.core.observer import Event, Subject

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


@dataclass(frozen=True)
class SyllabusChangedEvent(Event):
    """Emitted when a teacher publishes a syllabus change."""

    course_code: str
    changes: dict[str, Any] = field(default_factory=dict)


class SyllabusUpdate(Subject):
    """Teacher-side aggregate root for syllabus updates."""

    def publish(self, course: BaseCourse | None, changes: dict[str, Any]) -> None:
        """Publish a syllabus change and notify all subscribed students.

        Should call ``self.notify(SyllabusChangedEvent(...))``.
        Owner: 周星瑀
        """
        raise NotImplementedError("UC-19 待 周星瑀 實作")
```

`domain/teacher/teacher_portal.py`:

```python
"""TeacherPortal — UC-18 / UC-20 teacher-side dashboard aggregate.

Owner: 周星瑀 (Group H)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.teacher import Teacher


class TeacherPortal:
    """Aggregate root for a teacher's view: their courses + analytics."""

    def __init__(self, teacher: Teacher) -> None:
        self.teacher = teacher

    def list_my_courses(self) -> list[BaseCourse]:
        """UC-18 / UC-20. Owner: 周星瑀"""
        raise NotImplementedError("UC-18 待 周星瑀 實作")
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
uv run pytest tests/domain/teacher/ -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add domain/teacher/ tests/domain/teacher/
git commit -m "feat(teacher): add SyllabusUpdate (Subject) and TeacherPortal skeletons"
```

---

### Task 21: domain/reviews/ + domain/personalization/ — placeholder ABCs

**Files:**
- Create: `domain/reviews/__init__.py`、`domain/reviews/base_review.py`、`domain/reviews/README.md`
- Create: `domain/personalization/__init__.py`、`domain/personalization/calendar_sync.py`、`domain/personalization/theme.py`、`domain/personalization/README.md`

- [ ] **Step 1: Write `domain/reviews/__init__.py`**

```python
```

- [ ] **Step 2: Write `domain/reviews/base_review.py` (Template Method skeleton)**

```python
"""BaseReview hierarchy — Template Method Pattern.

  BaseReview (abstract, validate/publish skeleton)
    ├ CourseRating       (concrete — 4-dim numeric ratings)
    ├ StructuredReview   (concrete — 6-field NTU-Rating-style template)
    └ CourseComment      (concrete — free-form short comment)

Owner: TBD (Group E — UC-11, UC-12, UC-13)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass
class BaseReview(ABC):
    """Template Method: ``publish`` calls ``validate`` then ``_persist``."""

    course: BaseCourse
    author: Student

    def publish(self) -> None:
        """Template Method: validate → persist → notify. Do not override."""
        self.validate()
        self._persist()

    @abstractmethod
    def validate(self) -> None:
        """Raise ValueError if this review is invalid."""

    @abstractmethod
    def _persist(self) -> None:
        """Save this review to the relevant aggregate."""
```

- [ ] **Step 3: Write `domain/reviews/README.md`**

```markdown
# domain/reviews/ — Group E placeholder

UC: UC-11 (multi-dim rating) · UC-12 (grade distribution view) · UC-13 (structured review + wanted board)

**Owner:** TBD — to be assigned.

This module currently contains only the `BaseReview` Template Method skeleton.
Concrete implementations (`CourseRating`, `StructuredReview`, `CourseComment`),
`ReviewTemplate`, `ReviewFeed` (Observer/Subject), `WantedReviewBoard`, and
`GradeDistribution` are to be added by the assigned owner.

See spec: `docs/superpowers/specs/2026-05-03-oopad-foundation-design.md` §2.2.
```

- [ ] **Step 4: Write `domain/personalization/__init__.py` and skeletons**

`domain/personalization/__init__.py`: empty.

`domain/personalization/calendar_sync.py`:

```python
"""CalendarSyncAdapter ABC — UC-16 Google Calendar sync.

Adapter Pattern. Owner: TBD (Group G)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.planner.timetable_version import TimetableVersion


class CalendarSyncAdapter(ABC):
    """Adapt a calendar service to the planner's TimetableVersion."""

    @abstractmethod
    def sync(self, version: TimetableVersion) -> None:
        """Push or update the given version to the underlying calendar."""
```

`domain/personalization/theme.py`:

```python
"""TimetableTheme + ThemeStore — UC-17 theme store.

Strategy Pattern. Owner: TBD (Group G)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class TimetableTheme(ABC):
    """A swappable visual theme for the timetable view."""

    name: str

    @abstractmethod
    def css_variables(self) -> dict[str, str]:
        """Return CSS variable overrides for this theme."""


@dataclass
class ThemeStore:
    """Catalog of available themes. Owner: TBD"""

    themes: list[TimetableTheme]
```

- [ ] **Step 5: Write `domain/personalization/README.md`**

```markdown
# domain/personalization/ — Group G placeholder

UC: UC-16 (Google Calendar sync) · UC-17 (theme store)

**Owner:** TBD — to be assigned.

This module currently contains only the Adapter and Strategy ABCs.
Concrete `CalendarSyncAdapter` (Google API), `TimetableTheme` subclasses
(deep / pastel / minimal / etc.), and `ThemeStore` query methods are to be
added by the assigned owner.
```

- [ ] **Step 6: Quick sanity test**

```bash
uv run python -c "from domain.reviews.base_review import BaseReview; from domain.personalization.calendar_sync import CalendarSyncAdapter; from domain.personalization.theme import TimetableTheme, ThemeStore; print('OK')"
```

Expected: `OK`

- [ ] **Step 7: Commit**

```bash
git add domain/reviews/ domain/personalization/
git commit -m "feat(reviews,personalization): add placeholder ABCs for E and G groups"
```

---

### Task 22: tests/contracts/ — Planner ↔ Graduation contract

**Files:**
- Create: `tests/contracts/__init__.py`、`tests/contracts/test_planner_graduation.py`

- [ ] **Step 1: Write the contract test**

`tests/contracts/test_planner_graduation.py`:

```python
"""Cross-group contract: TimetablePlanner ↔ GraduationTracker.

Locks the call signature: the planner must be able to ask the tracker
"how many credits short is this version?" via ``tracker.evaluate(version)``
returning a ``DeficitReport``.

This test must pass for ALL implementations — concrete trackers (Group C)
and any test doubles must conform.
"""
from __future__ import annotations

from domain.graduation.tracker import DeficitReport, GraduationTracker
from domain.planner.timetable_version import TimetableVersion


class _StubTracker(GraduationTracker):
    """Test-double tracker. Group C's concrete tracker must match this signature."""

    def __init__(self) -> None:
        self.calls: list[TimetableVersion] = []

    def evaluate(self, version: TimetableVersion) -> DeficitReport:
        self.calls.append(version)
        return DeficitReport(per_identity={"主修": 12}, can_graduate=False)


def test_planner_can_query_tracker_with_version() -> None:
    """The planner is expected to call tracker.evaluate(version)."""
    tracker = _StubTracker()
    version = TimetableVersion(version_id="v1", course_codes=("CSIE2030",))

    report = tracker.evaluate(version)

    assert tracker.calls == [version]
    assert isinstance(report, DeficitReport)
    assert report.per_identity == {"主修": 12}


def test_deficit_report_is_immutable() -> None:
    """DeficitReport must be a frozen dataclass — mutation should fail."""
    r = DeficitReport(per_identity={"主修": 12}, can_graduate=False)
    import pytest
    with pytest.raises(Exception):
        r.can_graduate = True  # type: ignore[misc]


def test_can_graduate_true_when_all_identities_satisfied() -> None:
    r = DeficitReport(per_identity={"主修": 0, "輔修": 0}, can_graduate=True)
    assert r.can_graduate is True


def test_concrete_tracker_must_implement_evaluate() -> None:
    """Any subclass of GraduationTracker must implement evaluate."""

    class _Bad(GraduationTracker):
        pass

    import pytest
    with pytest.raises(TypeError):
        _Bad()  # type: ignore[abstract]
```

- [ ] **Step 2: Run the contract test**

```bash
uv run pytest tests/contracts/test_planner_graduation.py -v
```

Expected: `4 passed`

- [ ] **Step 3: Commit**

```bash
git add tests/contracts/
git commit -m "test(contracts): lock Planner↔Graduation tracker.evaluate contract"
```

---

### Task 23: tests/contracts/ — Teacher ↔ Student observer contract

**Files:**
- Create: `tests/contracts/test_teacher_observer.py`

- [ ] **Step 1: Write the contract test**

```python
"""Cross-group contract: SyllabusUpdate (teacher) ↔ Student (observer).

Locks: a Subject's notify() must deliver SyllabusChangedEvent to all
attached observers.
"""
from __future__ import annotations

from domain.core.observer import Event, Observer
from domain.teacher.syllabus_update import SyllabusChangedEvent, SyllabusUpdate


class _StudentNotifier(Observer):
    """Test-double observer that records every event it receives."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def update(self, event: Event) -> None:
        self.events.append(event)


def test_syllabus_changed_event_reaches_attached_observer() -> None:
    subject = SyllabusUpdate()
    observer = _StudentNotifier()
    subject.attach(observer)

    subject.notify(SyllabusChangedEvent(course_code="CSIE2030", changes={"grading": "X"}))

    assert len(observer.events) == 1
    e = observer.events[0]
    assert isinstance(e, SyllabusChangedEvent)
    assert e.course_code == "CSIE2030"


def test_detached_observer_does_not_receive_event() -> None:
    subject = SyllabusUpdate()
    observer = _StudentNotifier()
    subject.attach(observer)
    subject.detach(observer)

    subject.notify(SyllabusChangedEvent(course_code="X", changes={}))

    assert observer.events == []


def test_event_subclasses_must_carry_course_code() -> None:
    """Contract: any SyllabusChangedEvent must expose ``course_code``."""
    e = SyllabusChangedEvent(course_code="X", changes={})
    assert hasattr(e, "course_code")
```

- [ ] **Step 2: Run the contract test**

```bash
uv run pytest tests/contracts/test_teacher_observer.py -v
```

Expected: `3 passed`

- [ ] **Step 3: Run all tests + import-linter**

```bash
uv run pytest -q && uv run lint-imports
```

Expected: all green; `Contracts: 2 kept, 0 broken.`

- [ ] **Step 4: Commit**

```bash
git add tests/contracts/test_teacher_observer.py
git commit -m "test(contracts): lock Teacher↔Student SyllabusChangedEvent contract"
```

---

## Phase D — Django Apps Skeleton（Tasks 24-27, 含 25b mobile prereq）

### Task 24: apps/core/ ORM models + initial migration

**Files:**
- Modify: `apps/core/models.py`
- Create: `apps/core/migrations/__init__.py`、`apps/core/migrations/0001_initial.py`（auto-gen）
- Create: `tests/apps/__init__.py`、`tests/apps/core/__init__.py`、`tests/apps/core/test_models.py`

- [ ] **Step 1: Write `apps/core/models.py`**

```python
"""Persistence layer for core domain entities.

These ORM rows are NOT the source of truth — they are persistence shadows
of domain objects in `domain/core/`. The conversion lives in services.py.
"""
from django.db import models


class TeacherRecord(models.Model):
    name = models.CharField(max_length=64)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=16)
    title = models.CharField(max_length=32)

    def __str__(self) -> str:
        return f"{self.name} {self.title}"


class CourseRecord(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=128)
    credits = models.PositiveSmallIntegerField()
    teacher = models.ForeignKey(TeacherRecord, on_delete=models.PROTECT)
    category = models.CharField(
        max_length=16,
        choices=[("required", "必修"), ("elective", "選修"), ("ge", "通識")],
    )
    prereq_codes = models.JSONField(default=list, blank=True)
    timeslots = models.JSONField(default=list, blank=True)

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class StudentRecord(models.Model):
    student_id = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    department = models.CharField(max_length=16)
    grade = models.PositiveSmallIntegerField()

    def __str__(self) -> str:
        return f"{self.student_id} {self.name}"
```

- [ ] **Step 2: Generate migration**

```bash
DJANGO_SETTINGS_MODULE=config.settings.test uv run python manage.py makemigrations core
```

Expected: `Migrations for 'core': apps/core/migrations/0001_initial.py - Create model TeacherRecord, CourseRecord, StudentRecord`

- [ ] **Step 3: Write smoke test**

`tests/apps/core/test_models.py`:

```python
"""Smoke tests for core ORM models."""
import pytest
from apps.core.models import CourseRecord, StudentRecord, TeacherRecord

pytestmark = pytest.mark.django_db


def test_teacher_record_round_trip() -> None:
    t = TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    fetched = TeacherRecord.objects.get(pk=t.pk)
    assert fetched.name == "林軒田"


def test_course_record_with_teacher() -> None:
    t = TeacherRecord.objects.create(
        name="A", email="a@ntnu.edu.tw", department="CSIE", title="教授",
    )
    c = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, teacher=t, category="required",
        prereq_codes=[], timeslots=[{"day": 1, "period": 3, "parity": "both"}],
    )
    assert c.teacher.name == "A"


def test_student_record() -> None:
    s = StudentRecord.objects.create(
        student_id="41143203s", name="黃以謙", department="CSIE", grade=2,
    )
    assert s.student_id == "41143203s"
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/apps/core/test_models.py -v
```

Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/core/models.py apps/core/migrations/ tests/apps/
git commit -m "feat(core-app): add CourseRecord/TeacherRecord/StudentRecord ORM models"
```

---

### Task 25: apps/<group>/services.py — record↔domain conversion

**Files:**
- Create: `apps/core/services.py`
- Create: `tests/apps/core/test_services.py`

- [ ] **Step 1: Write failing tests**

`tests/apps/core/test_services.py`:

```python
"""Tests for core services — ORM ↔ domain conversion."""
import pytest
from apps.core.models import CourseRecord, TeacherRecord
from apps.core.services import course_record_to_domain, teacher_record_to_domain
from domain.core.course import RequiredCourse
from domain.core.teacher import Teacher

pytestmark = pytest.mark.django_db


def test_teacher_record_to_domain() -> None:
    record = TeacherRecord.objects.create(
        name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授",
    )
    teacher = teacher_record_to_domain(record)
    assert isinstance(teacher, Teacher)
    assert teacher.name == "林軒田"


def test_course_record_to_domain_required() -> None:
    t = TeacherRecord.objects.create(
        name="X", email="x@ntnu.edu.tw", department="CSIE", title="教授",
    )
    record = CourseRecord.objects.create(
        code="CSIE2030", name="資料結構", credits=3, teacher=t, category="required",
        prereq_codes=["CSIE1001"],
        timeslots=[{"day": 1, "period": 3, "parity": "both"}],
    )
    course = course_record_to_domain(record)
    assert isinstance(course, RequiredCourse)
    assert course.code == "CSIE2030"
    assert course.prereqs == ("CSIE1001",)
    assert len(course.timeslots) == 1
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/apps/core/test_services.py -v
```

Expected: `ModuleNotFoundError: apps.core.services`

- [ ] **Step 3: Write `apps/core/services.py`**

```python
"""ORM ↔ domain conversion for core entities.

This is the boundary: views.py call these to materialize domain objects from
ORM rows, do business logic, then persist results back via the inverse path.
"""
from __future__ import annotations

from apps.core.models import CourseRecord, TeacherRecord
from domain.core.course import (
    BaseCourse,
    ElectiveCourse,
    GeneralEduCourse,
    RequiredCourse,
)
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot, WeekParity


def teacher_record_to_domain(record: TeacherRecord) -> Teacher:
    return Teacher(
        name=record.name,
        email=record.email,
        department=record.department,
        title=record.title,
    )


def _timeslot_from_dict(d: dict) -> TimeSlot:
    parity = WeekParity(d.get("parity", "both"))
    return TimeSlot(day=d["day"], period=d["period"], week_parity=parity)


_CATEGORY_MAP = {
    "required": RequiredCourse,
    "elective": ElectiveCourse,
    "ge": GeneralEduCourse,
}


def course_record_to_domain(record: CourseRecord) -> BaseCourse:
    cls = _CATEGORY_MAP[record.category]
    return cls(
        code=record.code,
        name=record.name,
        credits=record.credits,
        timeslots=tuple(_timeslot_from_dict(d) for d in record.timeslots),
        prereqs=tuple(record.prereq_codes),
        teacher=teacher_record_to_domain(record.teacher),
    )
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/apps/core/test_services.py -v
```

Expected: `2 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/core/services.py tests/apps/core/test_services.py
git commit -m "feat(core-app): add ORM↔domain conversion services"
```

---

### Task 25b: Mobile detection middleware + MobileAwareView base

**Files:**
- Create: `apps/core/middleware.py`
- Create: `apps/core/views.py`（覆寫 Django 預設）
- Modify: `config/settings/base.py`（加 middleware）
- Create: `tests/apps/core/test_middleware.py`、`test_views.py`

- [ ] **Step 1: Write the failing tests**

`tests/apps/core/test_middleware.py`:

```python
"""Tests for MobileDetectionMiddleware — sets request.is_mobile from User-Agent."""
import pytest
from django.test import RequestFactory
from apps.core.middleware import MobileDetectionMiddleware


def _process(ua: str) -> bool:
    rf = RequestFactory()
    request = rf.get("/", HTTP_USER_AGENT=ua)
    mw = MobileDetectionMiddleware(get_response=lambda r: None)
    mw(request)
    return request.is_mobile


def test_iphone_is_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ) is True


def test_android_is_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    ) is True


def test_desktop_chrome_not_mobile() -> None:
    assert _process(
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ) is False


def test_empty_ua_not_mobile() -> None:
    assert _process("") is False
```

`tests/apps/core/test_views.py`:

```python
"""Tests for MobileAwareView — picks _m.html when request.is_mobile."""
from django.test import RequestFactory
from apps.core.views import MobileAwareView


class _MyView(MobileAwareView):
    template_name = "planner/planner.html"


def test_desktop_returns_only_desktop_template() -> None:
    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = False
    view = _MyView()
    view.request = req
    assert view.get_template_names() == ["planner/planner.html"]


def test_mobile_prefers_underscore_m_then_falls_back() -> None:
    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = True
    view = _MyView()
    view.request = req
    assert view.get_template_names() == ["planner/planner_m.html", "planner/planner.html"]


def test_explicit_mobile_template_name_overrides_derived() -> None:
    class _Custom(MobileAwareView):
        template_name = "x/y.html"
        mobile_template_name = "x/custom_mobile.html"

    rf = RequestFactory()
    req = rf.get("/")
    req.is_mobile = True
    view = _Custom()
    view.request = req
    assert view.get_template_names() == ["x/custom_mobile.html", "x/y.html"]
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
uv run pytest tests/apps/core/test_middleware.py tests/apps/core/test_views.py -v
```

Expected: `ModuleNotFoundError: apps.core.middleware` (and apps.core.views).

- [ ] **Step 3: Write `apps/core/middleware.py`**

```python
"""Mobile detection — sets ``request.is_mobile`` from User-Agent.

Simple regex match — no external dep. Detects iPhone / iPad-mini-portrait /
Android phone / generic "Mobile" UAs. Tablets in landscape are treated as
desktop (visual layout fits 1024+).
"""
from __future__ import annotations

import re
from typing import Callable

from django.http import HttpRequest, HttpResponse

_MOBILE_RE = re.compile(
    r"iPhone|iPod|Android.*Mobile|Windows Phone|BlackBerry|webOS",
    re.IGNORECASE,
)


class MobileDetectionMiddleware:
    """Set ``request.is_mobile = True`` for phone-sized clients."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        ua = request.META.get("HTTP_USER_AGENT", "")
        request.is_mobile = bool(_MOBILE_RE.search(ua))
        return self.get_response(request)
```

- [ ] **Step 4: Write `apps/core/views.py`**

```python
"""Shared view base classes."""
from __future__ import annotations

from django.views.generic import TemplateView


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
```

- [ ] **Step 5: Add middleware to `config/settings/base.py`**

In `MIDDLEWARE` list, add `"apps.core.middleware.MobileDetectionMiddleware"` immediately after `"django.middleware.common.CommonMiddleware"`:

```python
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.core.middleware.MobileDetectionMiddleware",  # ← new
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
```

- [ ] **Step 6: Run tests**

```bash
uv run pytest tests/apps/core/test_middleware.py tests/apps/core/test_views.py -v
```

Expected: `7 passed`

- [ ] **Step 7: Commit**

```bash
git add apps/core/middleware.py apps/core/views.py config/settings/base.py tests/apps/core/test_middleware.py tests/apps/core/test_views.py
git commit -m "feat(core-app): add MobileDetectionMiddleware + MobileAwareView base"
```

---

### Task 26: apps/<group>/views.py + urls.py stubs (all 7 apps)

**Files:**
- Modify: `apps/courses/views.py`、`apps/planner/views.py`、`apps/graduation/views.py`、`apps/teacher/views.py`、`apps/reviews/views.py`、`apps/personalization/views.py`
- Create: `apps/<each>/urls.py`
- Modify: `config/urls.py`

- [ ] **Step 1: Write `config/urls.py`**

```python
"""Top-level URL routing."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.courses.urls")),
    path("planner/", include("apps.planner.urls")),
    path("graduation/", include("apps.graduation.urls")),
    path("reviews/", include("apps.reviews.urls")),
    path("calendar-sync/", include("apps.personalization.urls")),
    path("teacher/", include("apps.teacher.urls")),
]
```

- [ ] **Step 2: Write each app's `urls.py` and `views.py` stub**

`apps/courses/urls.py`:

```python
from django.urls import path
from apps.courses import views

app_name = "courses"

urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("search/", views.SearchView.as_view(), name="search"),
    path("search/nl/", views.NLSearchView.as_view(), name="search-nl"),
]
```

`apps/courses/views.py`:

```python
"""Group A views — UC-1, UC-2.

Owner: 呂益鈞
Stub views — to be filled.
"""
from apps.core.views import MobileAwareView


class HomeView(MobileAwareView):
    """P0 home / dashboard."""
    template_name = "courses/home.html"


class SearchView(MobileAwareView):
    """UC-1: course search with TimeSlot Grid + filters."""
    template_name = "courses/search.html"


class NLSearchView(MobileAwareView):
    """UC-2: natural-language search."""
    template_name = "courses/search_nl.html"
```

`apps/planner/urls.py`:

```python
from django.urls import path
from apps.planner import views

app_name = "planner"

urlpatterns = [
    path("", views.PlannerView.as_view(), name="planner"),
    path("compare/", views.CompareView.as_view(), name="compare"),
    path("<str:version_id>/edit/", views.EditView.as_view(), name="edit"),
    path("four-year/", views.FourYearView.as_view(), name="four-year"),
    path("empty-slots/", views.EmptySlotsView.as_view(), name="empty-slots"),
    path("simulate/", views.SimulateView.as_view(), name="simulate"),
    path("<str:version_id>/email/", views.EmailView.as_view(), name="email"),
    path("my/", views.MySchedulesView.as_view(), name="my-schedules"),
    path("batch-add/", views.BatchAddView.as_view(), name="batch-add"),
    path("conflict/", views.ConflictResolverView.as_view(), name="conflict"),
]
```

`apps/planner/views.py`:

```python
"""Group B+D+F views.

Owner: 黃以謙 + 張呈義
"""
from apps.core.views import MobileAwareView


class PlannerView(MobileAwareView):  # UC-3
    template_name = "planner/planner.html"


class CompareView(MobileAwareView):  # UC-4
    template_name = "planner/compare.html"


class EditView(MobileAwareView):  # UC-5
    template_name = "planner/edit.html"


class FourYearView(MobileAwareView):  # UC-9
    template_name = "planner/four_year.html"


class EmptySlotsView(MobileAwareView):  # UC-10
    template_name = "planner/empty_slots.html"


class SimulateView(MobileAwareView):  # UC-14
    template_name = "planner/simulate.html"


class EmailView(MobileAwareView):  # UC-15
    template_name = "planner/email.html"


class MySchedulesView(MobileAwareView):  # supporting
    template_name = "planner/my_schedules.html"


class BatchAddView(MobileAwareView):  # supporting
    template_name = "planner/batch_add.html"


class ConflictResolverView(MobileAwareView):  # supporting
    template_name = "planner/conflict_resolver.html"
```

`apps/graduation/urls.py`:

```python
from django.urls import path
from apps.graduation import views

app_name = "graduation"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("feasibility/", views.FeasibilityView.as_view(), name="feasibility"),
    path("programs/", views.ProgramsView.as_view(), name="programs"),
    path("credit-transfer/", views.CreditTransferView.as_view(), name="credit-transfer"),
]
```

`apps/graduation/views.py`:

```python
"""Group C views.

Owner: 蔡政翰
"""
from apps.core.views import MobileAwareView


class DashboardView(MobileAwareView):  # UC-6
    template_name = "graduation/dashboard.html"


class FeasibilityView(MobileAwareView):  # UC-7
    template_name = "graduation/feasibility.html"


class ProgramsView(MobileAwareView):  # UC-8
    template_name = "graduation/programs.html"


class CreditTransferView(MobileAwareView):  # supporting
    template_name = "graduation/credit_transfer.html"
```

`apps/reviews/urls.py`:

```python
from django.urls import path
from apps.reviews import views

app_name = "reviews"

urlpatterns = [
    path("", views.ReviewsFeedView.as_view(), name="feed"),
    path("wanted/", views.WantedBoardView.as_view(), name="wanted"),
    path("write/", views.WriteReviewView.as_view(), name="write"),
    path("<str:course_code>/", views.CourseDetailView.as_view(), name="detail"),
]
```

`apps/reviews/views.py`:

```python
"""Group E views (placeholder)."""
from apps.core.views import MobileAwareView


class ReviewsFeedView(MobileAwareView):
    template_name = "reviews/feed.html"


class WantedBoardView(MobileAwareView):
    template_name = "reviews/wanted.html"


class WriteReviewView(MobileAwareView):
    template_name = "reviews/write.html"


class CourseDetailView(MobileAwareView):
    template_name = "reviews/course_detail.html"
```

`apps/personalization/urls.py`:

```python
from django.urls import path
from apps.personalization import views

app_name = "personalization"

urlpatterns = [
    path("", views.CalendarSyncView.as_view(), name="calendar"),
    path("themes/", views.ThemeStoreView.as_view(), name="themes"),
]
```

`apps/personalization/views.py`:

```python
"""Group G views (placeholder)."""
from apps.core.views import MobileAwareView


class CalendarSyncView(MobileAwareView):
    template_name = "personalization/calendar.html"


class ThemeStoreView(MobileAwareView):
    template_name = "personalization/themes.html"
```

`apps/teacher/urls.py`:

```python
from django.urls import path
from apps.teacher import views

app_name = "teacher"

urlpatterns = [
    path("", views.TeacherDashboardView.as_view(), name="dashboard"),
    path("profile/<str:teacher_id>/", views.TeacherProfileView.as_view(), name="profile"),
    path("courses/<str:course_code>/edit/", views.EditCourseView.as_view(), name="edit"),
    path("courses/<str:course_code>/syllabus/", views.SyllabusView.as_view(), name="syllabus"),
    path("dept-catalog/", views.DeptCatalogView.as_view(), name="dept-catalog"),
]
```

`apps/teacher/views.py`:

```python
"""Group H views.

Owner: 周星瑀
"""
from apps.core.views import MobileAwareView


class TeacherDashboardView(MobileAwareView):  # UC-20
    template_name = "teacher/dashboard.html"


class TeacherProfileView(MobileAwareView):  # supporting
    template_name = "teacher/profile.html"


class EditCourseView(MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"


class SyllabusView(MobileAwareView):  # UC-19
    template_name = "teacher/syllabus.html"


class DeptCatalogView(MobileAwareView):  # supporting
    template_name = "teacher/dept_catalog.html"
```

- [ ] **Step 3: Run check**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py check
```

Expected: `System check identified no issues (0 silenced).` (templates may warn about missing files — ignore for now)

- [ ] **Step 4: Commit**

```bash
git add apps/ config/urls.py
git commit -m "feat(apps): scaffold class-based views and urls for all 7 groups"
```

---

### Task 27: Smoke-test runserver (no templates yet — expect 500 on render)

- [ ] **Step 1: Start postgres + run migrate**

```bash
docker compose up -d db
sleep 3
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py migrate
```

Expected: `Operations to perform: ... OK`

- [ ] **Step 2: Start dev server in background**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2
```

- [ ] **Step 3: Verify URL routing reaches view (500 expected — templates not yet ported)**

```bash
curl -sI http://127.0.0.1:8000/admin/ | head -1
```

Expected: `HTTP/1.1 302` (redirects to login).

```bash
curl -sI http://127.0.0.1:8000/ | head -1
```

Expected: `HTTP/1.1 500` (TemplateDoesNotExist — that's correct at this phase).

- [ ] **Step 4: Tear down**

```bash
pkill -f "manage.py runserver"
docker compose down
```

- [ ] **Step 5: Commit (no code change, this is a phase-gate verification)**

This step has nothing to commit. Move to Phase E.

---

## Phase E — Frontend Porting（Tasks 28-32, 含 29b base_mobile + 31b 11 mobile pages）

### Task 28: Port `frontend/styles/tokens.css` and `frontend/js/*` to `static/`

**Files:**
- Create: `static/css/tokens.css`
- Create: `static/js/icons.js`、`mock-data.js`、`nav.js`、`timeslot-grid.js`
- Skip: `frontend/js/planner-app.jsx`（後期決定是否在 Django 階段保留 React，或改純模板 + JS）

- [ ] **Step 1: Copy assets**

```bash
mkdir -p static/css static/js
cp frontend/styles/tokens.css static/css/tokens.css
cp frontend/js/icons.js frontend/js/mock-data.js frontend/js/nav.js frontend/js/timeslot-grid.js static/js/
```

- [ ] **Step 2: Verify Django can collect**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py collectstatic --noinput --dry-run
```

Expected: lists tokens.css, icons.js, mock-data.js, nav.js, timeslot-grid.js as files to be copied.

- [ ] **Step 3: Commit**

```bash
git add static/
git commit -m "feat(frontend): port tokens.css + shared JS to Django static/"
```

---

### Task 29: `templates/base.html` — extracted skeleton

**Files:**
- Create: `templates/base.html`

- [ ] **Step 1: Read `frontend/pages/home.html` to extract head + nav structure**

```bash
head -60 frontend/pages/home.html
```

Inspect: identifies the `<head>` block with Tailwind/font links, top nav bar markup, body shell.

- [ ] **Step 2: Write `templates/base.html`**

```html
{% load static %}
<!doctype html>
<html lang="zh-Hant" data-primary="blue" data-accent="amber" data-radius="medium" data-theme="{{ theme|default:'light' }}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{% block title %}NTNU CourseHub{% endblock %}</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+TC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet"/>
<script src="https://cdn.tailwindcss.com"></script>
<link rel="stylesheet" href="{% static 'css/tokens.css' %}"/>
<style>
  body { font-family: var(--font-sans); background: var(--bg); color: var(--text); }
</style>
{% block extra_head %}{% endblock %}
</head>
<body>
{% include "components/_nav.html" %}

<main class="container mx-auto px-4 py-6 max-w-7xl">
  {% block content %}{% endblock %}
</main>

<script src="{% static 'js/icons.js' %}"></script>
<script src="{% static 'js/nav.js' %}"></script>
{% block extra_scripts %}{% endblock %}
</body>
</html>
```

- [ ] **Step 3: Write `templates/components/_nav.html`** (extract from `frontend/pages/home.html`)

```bash
sed -n '/<header /,/<\/header>/p' frontend/pages/home.html | head -40
```

Use the markup as a starting point; replace href values with `{% url 'app:name' %}` and the active-route check with simple `{% if request.resolver_match.namespace == 'courses' %}`. Save to `templates/components/_nav.html`.

`templates/components/_nav.html`:

```html
{% load static %}
<header class="border-b border-[var(--border)] bg-[var(--bg-elevated)]">
  <div class="container mx-auto px-4 flex items-center justify-between h-14 max-w-7xl">
    <a href="{% url 'courses:home' %}" class="flex items-center gap-2 font-semibold text-[var(--primary-700)]">
      <span class="inline-flex items-center justify-center w-8 h-8 rounded bg-[var(--primary-700)] text-white text-sm font-bold">排</span>
      <span>NTNU CourseHub</span>
    </a>
    <nav class="flex gap-1 text-sm">
      <a href="{% url 'courses:search' %}" class="px-3 py-1.5 rounded hover:bg-[var(--bg-subtle)] {% if request.resolver_match.namespace == 'courses' %}bg-[var(--primary-100)] text-[var(--primary-700)]{% endif %}">課程搜尋</a>
      <a href="{% url 'planner:planner' %}" class="px-3 py-1.5 rounded hover:bg-[var(--bg-subtle)] {% if request.resolver_match.namespace == 'planner' %}bg-[var(--primary-100)] text-[var(--primary-700)]{% endif %}">我的課表</a>
      <a href="{% url 'graduation:dashboard' %}" class="px-3 py-1.5 rounded hover:bg-[var(--bg-subtle)] {% if request.resolver_match.namespace == 'graduation' %}bg-[var(--primary-100)] text-[var(--primary-700)]{% endif %}">畢業規劃</a>
      <a href="{% url 'reviews:feed' %}" class="px-3 py-1.5 rounded hover:bg-[var(--bg-subtle)] {% if request.resolver_match.namespace == 'reviews' %}bg-[var(--primary-100)] text-[var(--primary-700)]{% endif %}">課程評價</a>
    </nav>
    <div class="flex items-center gap-2 text-sm text-[var(--text-muted)]">
      <span>黃以謙 · 資工二</span>
    </div>
  </div>
</header>
```

- [ ] **Step 4: Commit**

```bash
git add templates/base.html templates/components/_nav.html
git commit -m "feat(templates): add base.html with shared nav (extracted from frontend prototype)"
```

---

### Task 29b: `templates/base_mobile.html` + bottom-tab nav

Mobile uses different chrome than desktop: minimal top header (title + bell), full-width body with 80px bottom padding to clear a fixed 5-tab bottom navigation. This task ports that chrome from `frontend/pages/search-m.html` into a reusable base.

**Files:**
- Create: `templates/base_mobile.html`
- Create: `templates/components/_mobile_topbar.html`
- Create: `templates/components/_mobile_tabbar.html`

- [ ] **Step 1: Inspect mobile chrome from prototype**

```bash
sed -n '12,18p;46,55p' frontend/pages/search-m.html
```

Confirm: top is a simple `<header class="nav-bar">` with title + bell; bottom is a fixed 5-column grid `<nav>` with icons (search/cal/cap/star/user) and labels (搜尋 / 課表 / 畢業 / 評價 / 個人).

- [ ] **Step 2: Write `templates/components/_mobile_topbar.html`**

```html
{% load static %}
<header class="nav-bar" style="padding: 0 14px; height: 52px; display: flex; align-items: center; background: var(--bg-elevated); border-bottom: 1px solid var(--border);">
  <span class="font-semibold text-[14px]">{% block mobile_title %}NTNU CourseHub{% endblock %}</span>
  <div class="flex-1"></div>
  <button class="btn btn-ghost btn-sm" id="bell-btn" aria-label="通知"></button>
</header>
<script>
  document.getElementById('bell-btn').innerHTML = window.icon('bell','w-5 h-5');
</script>
```

- [ ] **Step 3: Write `templates/components/_mobile_tabbar.html`**

```html
{% load static %}
<nav id="mobile-tabbar" style="position: fixed; bottom: 0; left: 0; right: 0; height: 60px; background: var(--bg-elevated); border-top: 1px solid var(--border); display: grid; grid-template-columns: repeat(5, 1fr); z-index: 50;">
  <a href="{% url 'courses:search' %}" id="t-search" class="flex flex-col items-center justify-center gap-1 text-[10px]" style="color: {% if request.resolver_match.namespace == 'courses' %}var(--primary-700); font-weight:600;{% else %}var(--text-muted){% endif %}">
    <span></span>搜尋
  </a>
  <a href="{% url 'planner:planner' %}" id="t-planner" class="flex flex-col items-center justify-center gap-1 text-[10px]" style="color: {% if request.resolver_match.namespace == 'planner' %}var(--primary-700); font-weight:600;{% else %}var(--text-muted){% endif %}">
    <span></span>課表
  </a>
  <a href="{% url 'graduation:dashboard' %}" id="t-grad" class="flex flex-col items-center justify-center gap-1 text-[10px]" style="color: {% if request.resolver_match.namespace == 'graduation' %}var(--primary-700); font-weight:600;{% else %}var(--text-muted){% endif %}">
    <span></span>畢業
  </a>
  <a href="{% url 'reviews:feed' %}" id="t-rev" class="flex flex-col items-center justify-center gap-1 text-[10px]" style="color: {% if request.resolver_match.namespace == 'reviews' %}var(--primary-700); font-weight:600;{% else %}var(--text-muted){% endif %}">
    <span></span>評價
  </a>
  <a href="{% url 'personalization:calendar' %}" id="t-set" class="flex flex-col items-center justify-center gap-1 text-[10px]" style="color: {% if request.resolver_match.namespace == 'personalization' %}var(--primary-700); font-weight:600;{% else %}var(--text-muted){% endif %}">
    <span></span>個人
  </a>
</nav>
<script>
  [['t-search','search'],['t-planner','cal'],['t-grad','cap'],['t-rev','star'],['t-set','user']].forEach(([id,ic]) => {
    const span = document.getElementById(id).querySelector('span');
    if (span) span.innerHTML = window.icon(ic,'w-5 h-5');
  });
</script>
```

- [ ] **Step 4: Write `templates/base_mobile.html`**

```html
{% load static %}
<!doctype html>
<html lang="zh-Hant" data-primary="blue" data-accent="amber" data-radius="medium" data-theme="{{ theme|default:'light' }}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no"/>
<title>{% block title %}NTNU CourseHub{% endblock %}</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+TC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet"/>
<script src="https://cdn.tailwindcss.com"></script>
<link rel="stylesheet" href="{% static 'css/tokens.css' %}"/>
<style>
  body { font-family: var(--font-sans); background: var(--bg); color: var(--text); font-size: 14px; }
</style>
{% block extra_head %}{% endblock %}
</head>
<body>
{% include "components/_mobile_topbar.html" %}

<main style="padding: 14px 14px 80px;">
  {% block content %}{% endblock %}
</main>

{% include "components/_mobile_tabbar.html" %}

<script src="{% static 'js/icons.js' %}"></script>
{% block extra_scripts %}{% endblock %}
</body>
</html>
```

- [ ] **Step 5: Smoke test the base renders**

Create a temporary stub mobile template at `templates/courses/search_m.html`:

```html
{% extends "base_mobile.html" %}
{% block title %}課程搜尋 · NTNU CourseHub{% endblock %}
{% block mobile_title %}課程搜尋{% endblock %}
{% block content %}
<div class="app-card p-3">mobile base smoke test</div>
{% endblock %}
```

Then:

```bash
docker compose up -d db
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2
curl -s -A "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148" http://127.0.0.1:8000/search/ | grep -E "(mobile-tabbar|mobile base smoke)"
pkill -f "manage.py runserver"
```

Expected output contains both `mobile-tabbar` and `mobile base smoke test` — confirms the iPhone UA triggered MobileAwareView to pick `search_m.html`, which extended `base_mobile.html`.

- [ ] **Step 6: Remove the smoke-test stub**

```bash
rm templates/courses/search_m.html
```

(Real `search_m.html` is created in Task 31b.)

- [ ] **Step 7: Commit**

```bash
git add templates/base_mobile.html templates/components/_mobile_topbar.html templates/components/_mobile_tabbar.html
git commit -m "feat(templates): add base_mobile.html with bottom-tab nav (5 tabs)"
```

---

### Task 30: Port stub_card component + 14 stub pages

**Files:**
- Create: `templates/components/_stub_card.html`
- Create: 14 stub pages under `templates/{courses,planner,graduation,reviews,personalization,teacher}/`

- [ ] **Step 1: Write `templates/components/_stub_card.html`**

```html
{% comment %}
  args:
    uc:    "UC-9"
    owner: "張呈義"
    desc:  "四年預排：8 學期 timeline + 預測開課"
{% endcomment %}
<div class="border border-dashed border-[var(--border)] rounded-lg p-8 text-center bg-[var(--bg-subtle)]">
  <div class="inline-block px-2 py-0.5 rounded bg-[var(--accent-100)] text-[var(--accent-700)] text-xs font-mono mb-2">{{ uc }}</div>
  <h3 class="text-lg font-semibold mb-1">{{ desc }}</h3>
  <p class="text-sm text-[var(--text-muted)]">View 邏輯待 <strong>{{ owner }}</strong> 實作。模板樣式參考 <code>frontend/pages/</code>。</p>
</div>
```

- [ ] **Step 2: Generate all 14 stub pages**

Each stub extends `base.html` and includes `_stub_card.html` with the proper UC / owner / desc. Example:

`templates/courses/search_nl.html`:

```html
{% extends "base.html" %}
{% block title %}自然語言搜尋 · NTNU CourseHub{% endblock %}
{% block content %}
{% include "components/_stub_card.html" with uc="UC-2" owner="呂益鈞" desc="自然語言搜尋 — LLM 將自然語言轉為 filter strategy chain" %}
{% endblock %}
```

Repeat with the right UC / owner / desc for:
- `templates/planner/edit.html` — UC-5 / 黃以謙
- `templates/planner/four_year.html` — UC-9 / 張呈義
- `templates/planner/empty_slots.html` — UC-10 / 黃以謙
- `templates/planner/simulate.html` — UC-14 / 黃以謙
- `templates/planner/email.html` — UC-15 / 張呈義
- `templates/planner/my_schedules.html` — supporting / 黃以謙 + 張呈義
- `templates/planner/batch_add.html` — supporting / 黃以謙 + 張呈義
- `templates/planner/conflict_resolver.html` — supporting / 黃以謙 + 張呈義
- `templates/graduation/feasibility.html` — UC-7 / 蔡政翰
- `templates/graduation/programs.html` — UC-8 / 蔡政翰
- `templates/graduation/credit_transfer.html` — supporting / 蔡政翰
- `templates/reviews/wanted.html`、`templates/reviews/write.html`、`templates/reviews/course_detail.html` — UC-13/UC-13/UC-11+12 / TBD
- `templates/personalization/calendar.html` — UC-16 / TBD
- `templates/personalization/themes.html` — UC-17 / TBD
- `templates/teacher/profile.html`、`teacher/edit.html`、`teacher/syllabus.html`、`teacher/dept_catalog.html` — supporting / UC-18 / UC-19 / supporting / 周星瑀

- [ ] **Step 3: Commit**

```bash
git add templates/components/_stub_card.html templates/courses/ templates/planner/ templates/graduation/ templates/reviews/ templates/personalization/ templates/teacher/
git commit -m "feat(templates): add 14 stub pages with stub_card placeholder"
```

---

### Task 31: Port 6 core demo pages

**Files:**
- Create / replace: `templates/courses/home.html`、`courses/search.html`、`planner/planner.html`、`planner/compare.html`、`graduation/dashboard.html`、`reviews/feed.html`、`teacher/dashboard.html`

For each page, the porting recipe is the same — show it once, then repeat for the other pages.

- [ ] **Step 1: Read source page**

```bash
cat frontend/pages/home.html
```

- [ ] **Step 2: Port to `templates/courses/home.html`**

Extract everything inside `<body>` (skipping the existing `<header>` because base.html provides it). Wrap in `{% extends "base.html" %}{% block content %}...{% endblock %}`. Replace any `href="search.html"` with `{% url 'courses:search' %}` etc. Replace `<script src="../js/foo.js">` with `{% block extra_scripts %}<script src="{% static 'js/foo.js' %}"></script>{% endblock %}`.

- [ ] **Step 3: Verify renders**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2
curl -s http://127.0.0.1:8000/ | head -20
pkill -f "manage.py runserver"
```

Expected: HTML output containing the home page content (no `TemplateDoesNotExist`).

- [ ] **Step 4: Repeat for the remaining 6 pages**

`courses/search.html` ← `frontend/pages/search.html`
`planner/planner.html` ← `frontend/pages/planner.html`（保留 inline React，引用 `static/js/planner-app.jsx` — 注意 JSX 需要 babel CDN，在 `extra_head` 加上 `<script src="https://unpkg.com/@babel/standalone@7.29.0/babel.min.js"></script>`）
`planner/compare.html` ← `frontend/pages/planner-compare.html`
`graduation/dashboard.html` ← `frontend/pages/graduation.html`
`reviews/feed.html` ← `frontend/pages/reviews.html`
`teacher/dashboard.html` ← `frontend/pages/teacher-profile.html`（demo 頁，先用 teacher-profile.html 內容，後續組員可改）

- [ ] **Step 5: Commit**

```bash
git add templates/
git commit -m "feat(templates): port 6 core demo pages from frontend prototype"
```

---

### Task 31b: Port 11 mobile pages (`*-m.html` → `<group>/<page>_m.html`)

Source `frontend/pages/*-m.html` files map to Django paths matching their desktop counterparts (with `_m` suffix). Each mobile template extends `base_mobile.html`.

Mapping table:

| Source (`frontend/pages/`) | Destination (`templates/`) | Route hit on iPhone UA |
|---|---|---|
| `search-m.html` | `courses/search_m.html` | `/search/` |
| `course-detail-m.html` | `reviews/course_detail_m.html` | `/reviews/<code>/` |
| `planner-m.html` | `planner/planner_m.html` | `/planner/` |
| `compare-m.html` | `planner/compare_m.html` | `/planner/compare/` |
| `graduation-m.html` | `graduation/dashboard_m.html` | `/graduation/` |
| `batch-add-m.html` | `planner/batch_add_m.html` | `/planner/batch-add/` |
| `conflict-resolver-m.html` | `planner/conflict_resolver_m.html` | `/planner/conflict/` |
| `teacher-profile-m.html` | `teacher/profile_m.html` | `/teacher/profile/<id>/` |
| `dept-catalog-m.html` | `teacher/dept_catalog_m.html` | `/teacher/dept-catalog/` |
| `credit-transfer-m.html` | `graduation/credit_transfer_m.html` | `/graduation/credit-transfer/` |
| `write-review-m.html` | `reviews/write_m.html` | `/reviews/write/` |

**Files:** 11 new templates per the table above.

Porting recipe is identical for every page — show it once on the first one, then iterate.

- [ ] **Step 1: Read the prototype to identify the body content boundary**

```bash
sed -n '/<body[^>]*>/,/<\/body>/p' frontend/pages/search-m.html | head -60
```

Identify: everything **between** `<header class="nav-bar">…</header>` and `<nav style="position:fixed; bottom:0…">…</nav>` is the page-specific content. The header and bottom nav come from `base_mobile.html` instead.

- [ ] **Step 2: Port `search-m.html` → `templates/courses/search_m.html`**

```html
{% extends "base_mobile.html" %}
{% load static %}
{% block title %}搜尋 · NTNU CourseHub{% endblock %}
{% block mobile_title %}課程搜尋{% endblock %}
{% block content %}
<!-- BEGIN content extracted from frontend/pages/search-m.html (between </header> and <nav>) -->
<div class="app-card p-2 flex items-center gap-2 mb-3">
  <span style="color:var(--text-muted); padding-left: 6px" id="search-i"></span>
  <input class="flex-1 bg-transparent outline-none text-sm py-1" placeholder="搜尋課名 / 教師 / 課號…"/>
  <button class="btn btn-ghost btn-sm" id="filter-i" style="color: var(--accent-600)"></button>
</div>

<button class="app-card p-3 w-full mb-3 flex items-center gap-2 text-left">
  <span style="color: var(--accent-500)" id="cal-i"></span>
  <div class="flex-1">
    <p class="text-[13px] font-semibold">設定可用時段</p>
    <p class="text-[11px]" style="color:var(--text-muted)">已選 5 節 · 已剔除 6 門衝堂</p>
  </div>
  <span style="color: var(--text-muted)" id="chev"></span>
</button>

<div class="flex items-center gap-1.5 mb-3 overflow-x-auto pb-1" style="scrollbar-width:none">
  <span class="chip" data-selected="true" style="flex-shrink:0">資工系</span>
  <span class="chip" data-selected="true" style="flex-shrink:0">3 學分</span>
  <span class="chip" data-selected="true" style="flex-shrink:0">評分 ≥ 4.0</span>
  <span class="chip" style="flex-shrink:0">A+ ≥ 30%</span>
  <span class="chip" style="flex-shrink:0">負擔 ≤ 3.5</span>
</div>

<div class="flex items-center justify-between text-[12.5px] mb-2">
  <span><strong>14</strong> 門符合 · <span style="color:var(--text-muted)">剔 6 衝</span></span>
  <button class="btn btn-ghost btn-sm">綜合 ↓</button>
</div>

<div class="space-y-2" id="results"></div>
<!-- END content -->
{% endblock %}

{% block extra_scripts %}
<script src="{% static 'js/mock-data.js' %}"></script>
<script>
document.getElementById('search-i').innerHTML = window.icon('search','w-4 h-4');
document.getElementById('filter-i').innerHTML = window.icon('filter','w-4 h-4');
document.getElementById('cal-i').innerHTML = window.icon('cal','w-5 h-5');
document.getElementById('chev').innerHTML = window.icon('chevRight','w-4 h-4');

const list = MOCK.courses.filter(c => !MOCK.enrolled.includes(c.id)).slice(0,8);
document.getElementById('results').innerHTML = list.map((c,i) => {
  const conflict = i === 3;
  const aplus = c.aplus >= 30 ? `<span class="badge badge-aplus">A+ ${c.aplus}%</span>` : '';
  return `<a href="{% url 'reviews:detail' course_code='X' %}" class="app-card app-card-hover p-3 block" style="${conflict?'border-color:var(--danger-400); background:var(--danger-50);':''}">
    <div class="flex items-start justify-between gap-2 mb-1">
      <div class="min-w-0">
        <p class="text-[11px] font-mono" style="color:var(--text-muted)">${c.id}</p>
        <p class="text-[15px] font-semibold leading-tight">${c.name}</p>
      </div>
      <div class="flex flex-col gap-1 items-end flex-shrink-0">${aplus}${conflict ? '<span class="badge badge-conflict">衝堂</span>':''}</div>
    </div>
    <p class="text-[12px] mt-1" style="color:var(--text-muted)">${c.teacher} · ${c.credits} 學分</p>
  </a>`;
}).join('');
</script>
{% endblock %}
```

- [ ] **Step 3: Port the remaining 10 mobile pages using the same recipe**

For each row in the mapping table:

1. `cat frontend/pages/<source>` to read the prototype
2. Extract the `<body>` content between `</header>` (top) and `<nav>` (bottom)
3. Wrap with `{% extends "base_mobile.html" %}` + `{% block title %}` + `{% block mobile_title %}` + `{% block content %}`
4. Move all `<script>` blocks to `{% block extra_scripts %}`, replace `../js/foo.js` with `{% static 'js/foo.js' %}`
5. Replace any inline href like `course-detail.html` with `{% url 'reviews:detail' course_code='X' %}`-style references
6. Save to the destination path in the table

Pages to port:

- `course-detail-m.html` → `reviews/course_detail_m.html`
- `planner-m.html` → `planner/planner_m.html`（包含 React，需要 babel CDN — 在 `extra_head` 加 `<script src="https://unpkg.com/@babel/standalone@7.29.0/babel.min.js"></script>` 與 react/react-dom UMD）
- `compare-m.html` → `planner/compare_m.html`
- `graduation-m.html` → `graduation/dashboard_m.html`
- `batch-add-m.html` → `planner/batch_add_m.html`
- `conflict-resolver-m.html` → `planner/conflict_resolver_m.html`
- `teacher-profile-m.html` → `teacher/profile_m.html`
- `dept-catalog-m.html` → `teacher/dept_catalog_m.html`
- `credit-transfer-m.html` → `graduation/credit_transfer_m.html`
- `write-review-m.html` → `reviews/write_m.html`

- [ ] **Step 4: Verify mobile templates resolve under iPhone UA**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2

UA='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148'

for url in /search/ /planner/ /planner/compare/ /planner/batch-add/ /planner/conflict/ /graduation/ /graduation/credit-transfer/ /reviews/write/ /teacher/dept-catalog/; do
  body=$(curl -s -A "$UA" "http://127.0.0.1:8000$url")
  if echo "$body" | grep -q "mobile-tabbar"; then
    echo "  OK  $url (mobile chrome detected)"
  else
    echo "MISS  $url (desktop chrome — mobile template missing or middleware not firing)"
  fi
done

pkill -f "manage.py runserver"
```

Expected: every line `OK ...`. Any `MISS` means that page's `*_m.html` is absent or the URL doesn't map to a `MobileAwareView`.

- [ ] **Step 5: Commit**

```bash
git add templates/
git commit -m "feat(templates): port 11 mobile pages (search/planner/compare/grad/etc.)"
```

---

### Task 32: Visual smoke test of all routes (desktop + mobile UA)

- [ ] **Step 1: Start server**

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2
```

- [ ] **Step 2: curl every URL with desktop UA**

```bash
for url in / search/ search/nl/ planner/ planner/compare/ graduation/ reviews/ calendar-sync/ teacher/; do
  status=$(curl -sI -o /dev/null -w "%{http_code}" "http://127.0.0.1:8000/$url")
  echo "$status  /$url"
done
```

Expected: every status `200`. If any 500, fix the corresponding template path or `{% url %}` reference.

- [ ] **Step 3: curl mobile-bearing routes with iPhone UA — confirm mobile chrome served**

```bash
UA='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148'

for url in /search/ /planner/ /planner/compare/ /planner/batch-add/ /planner/conflict/ /graduation/ /graduation/credit-transfer/ /reviews/write/ /teacher/dept-catalog/; do
  body=$(curl -s -A "$UA" "http://127.0.0.1:8000$url")
  if echo "$body" | grep -q "mobile-tabbar"; then
    echo "MOBILE  $url"
  else
    echo "DESKTOP $url (no mobile template — falling back is OK if intended)"
  fi
done
```

Expected: routes listed above all show `MOBILE` (have a corresponding `*_m.html`). Routes without a mobile design (home, my-schedules, design-system, reviews feed, themes) intentionally show `DESKTOP` because no `_m.html` exists — the desktop template is responsive enough to render on a phone.

- [ ] **Step 4: Tear down**

```bash
pkill -f "manage.py runserver"
```

- [ ] **Step 5: No commit (verification only)**

---

## Phase F — Onboarding（Tasks 33-35）

### Task 33: Update top-level README with team onboarding

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Append onboarding section to existing README.md**

Add at the end:

```markdown
## 組員快速上手

### 1. Clone

```bash
git clone <repo-url> oopad-final
cd oopad-final
```

### 2. 安裝依賴

```bash
# install uv if needed
curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync
```

### 3. 啟動資料庫

```bash
docker compose up -d db
uv run python manage.py migrate
```

### 4. 跑開發伺服器

```bash
uv run python manage.py runserver
# → http://localhost:8000/
```

### 5. 找你負責的 UC

- Group A（呂益鈞）：`domain/search/` + `apps/courses/`
- Group B+D+F（黃以謙 + 張呈義）：`domain/planner/`、`domain/tools/` + `apps/planner/`
- Group C（蔡政翰）：`domain/graduation/` + `apps/graduation/`
- Group H（周星瑀）：`domain/teacher/` + `apps/teacher/`

打開負責的 `domain/<group>/*.py`，找到 `raise NotImplementedError("UC-X 待 [你] 實作")`，刪掉 raise 寫實作。完成後 `uv run pytest -v` 全綠就可以開 PR。

### 6. 跑測試

```bash
uv run pytest                # all tests
uv run pytest --cov          # with coverage
uv run lint-imports          # group isolation rules
uv run ruff check .          # style + lint
```
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add 組員 onboarding section to README"
```

---

### Task 34: docs/contributing.md — fill-in workflow

**Files:**
- Create: `docs/contributing.md`

- [ ] **Step 1: Write `docs/contributing.md`**

```markdown
# 組員填空工作流程

每個組員負責的 UC 在 `domain/<group>/*.py` 都有對應的 abstract 簽名與
`raise NotImplementedError("UC-X 待 [name] 實作")`。流程如下：

## 1. 開分支

```bash
git checkout -b feat/uc-3-generate-combinations
```

分支命名：`feat/uc-<編號>-<簡短描述>` 或 `fix/...`

## 2. 找你的方法

```bash
grep -rn "UC-3 待" domain/
```

打開檔案，看 docstring 的 Args / Returns / 性能要求 / `See contract:` 指向。

## 3. 先寫測試

對每個方法在 `tests/domain/<group>/test_<file>.py` 加測試：

- happy path（正常輸入 → 預期輸出）
- edge case（空輸入 / 邊界值）
- error path（無效輸入 → 預期 raise）

跑：`uv run pytest tests/domain/<group>/test_<file>.py -v`，應該全紅（因為實作還沒寫）。

## 4. 寫實作

刪掉 `raise NotImplementedError`，寫實作。type hint 必須完整。

## 5. 跑測試到全綠

```bash
uv run pytest tests/domain/<group>/ -v
```

## 6. 跑全 repo 檢查

```bash
uv run pytest                   # 所有測試（你的 + 別組的）
uv run lint-imports             # 你有沒有不小心 import 別組的 concrete 類
uv run ruff check .             # 風格
```

任一失敗，修到全綠才能開 PR。

## 7. 開 PR

PR 標題格式：`[UC-X] <一句話描述>`，例：`[UC-3] generate_combinations: 用 itertools.product`

PR template 會問你跑過哪些檢查、影響哪些跨群介面。誠實填。

## 8. 跨群介面變動

如果你發現某個 abstract 簽名不夠用、需要改，**不要直接改 abstract**。流程：

1. 先在 `tests/contracts/` 加你想要的新簽名測試（會紅）
2. 開 PR 標題 `[contract] <介面名> 變動`
3. tag 受影響的組員 review
4. 全部組員 OK 才能 merge

CI 會擋下任何破壞契約測試的 PR。

## 常見錯誤

- ❌ 在 view (`apps/<group>/views.py`) 寫商業邏輯。✅ 商業邏輯放 `domain/`，view 只做 ORM↔domain 轉換。
- ❌ `from domain.planner.timetable_planner import TimetablePlanner` 在 `domain/graduation/`。✅ 跨群只能 import `domain.core` 或 abstract。
- ❌ swallow exception。✅ 永遠讓錯誤可見。
```

- [ ] **Step 2: Commit**

```bash
git add docs/contributing.md
git commit -m "docs: add fill-in workflow guide for teammates"
```

---

### Task 35: Final integration smoke test + push

- [ ] **Step 1: Full local test run**

```bash
uv run pytest --cov=domain --cov=apps --cov-report=term-missing
```

Expected: all tests green; coverage ≥ 80%.

- [ ] **Step 2: Lint**

```bash
uv run lint-imports && uv run ruff check .
```

Expected: both green.

- [ ] **Step 3: Server smoke (all routes)**

```bash
docker compose up -d db
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py migrate
DJANGO_SETTINGS_MODULE=config.settings.dev uv run python manage.py runserver 8000 &
sleep 2

for url in / search/ search/nl/ planner/ planner/compare/ planner/four-year/ graduation/ graduation/feasibility/ reviews/ reviews/wanted/ calendar-sync/ themes/ teacher/ teacher/dept-catalog/; do
  status=$(curl -sI -o /dev/null -w "%{http_code}" "http://127.0.0.1:8000/$url")
  echo "$status  /$url"
done

pkill -f "manage.py runserver"
docker compose down
```

Expected: all `200`.

- [ ] **Step 4: Push to GitHub**

```bash
git push origin main
```

- [ ] **Step 5: Verify CI passes**

Open GitHub Actions tab. Expected: workflow `CI` runs all 4 steps green.

- [ ] **Step 6: Tag the foundation milestone**

```bash
git tag -a v0.1.0-foundation -m "Foundation complete — Django + domain layer + 6 demo pages + 14 stub pages"
git push --tags
```

地基階段完成。組員可以開始平行填空各自的 UC。

---

## 自審覆核

| 項目 | 結果 |
|---|---|
| Spec coverage | 全 8 段 spec 都有對應 task：§1 架構 → Task 3-4；§2 共享地基 → Task 8-12；§2.2 各群 abstract → Task 14-21；§2.3 跨群契約 → Task 22-23；§3 前端（含手機版）→ Task 25b, 28-32；§4 測試 → Task 6, 13, 22-23；§5 CI → Task 7；§6 執行順序對應整個 plan；§7 YAGNI 已尊重；§8 風險在 contributing.md 提及 |
| Mobile coverage | 11 個 `*-m.html` 全部 port 進 Django Templates（Task 31b），透過 `MobileDetectionMiddleware`（Task 25b）+ `MobileAwareView` 自動切換；4 個無手機設計的頁（home / my-schedules / design-system / reviews feed / themes）走桌機 RWD fallback；smoke test（Task 32）同時驗證桌機與 iPhone UA |
| Placeholder scan | 無 TBD / TODO / "implement later"；E、G 兩群「TBD owner」是設計決定（spec §0 已說明）|
| Type consistency | `TimetableVersion(version_id, course_codes)` 一致；`DeficitReport(per_identity, can_graduate)` 一致；`SyllabusChangedEvent(course_code, changes)` 一致 |
| 命名 | `apps.<group>` 與 `domain/<group>/` 一一對應；URL namespace 與 group 名一致；mobile template 一律 `<page>_m.html` 同層放置 |

執行選項

Plan complete and saved to `docs/superpowers/plans/2026-05-03-oopad-foundation.md`. 計畫共 35 個 task、約 12-14 天工作量。Two execution options:

1. Subagent-Driven (recommended) — 每個 task 派一個 fresh subagent，task 之間我來 review，迭代快
2. Inline Execution — 在當前 session 直接執行，批次跑、checkpoint 處停下讓你 review

選哪一種？
