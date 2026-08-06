# Deployment — Railway backend + Cloudflare Pages static

Live deployment:

- Railway origin: `https://web-production-523e9.up.railway.app`
- Custom domain: `https://ntnu-class.aioproduction.com` (CF DNS → Railway)
- Static assets (CF Workers): `https://oopad-final.kg-cheng777.workers.dev/`

Production split (matches `期末Project規格.md` Slide 3, Django MTV):

```
                        ┌─────────────────────────────────────┐
                        │ Cloudflare DNS (yourdomain.com)     │
                        │   ├─ static.<…>  → CF Pages         │
                        │   └─ <root>      → Railway origin   │
                        └─────────────────────────────────────┘
                                       │            │
                            <static.*> │            │ <root>
                                       ▼            ▼
                  ┌────────────────────────┐   ┌────────────────────────┐
                  │ Cloudflare Pages       │   │ Railway service        │
                  │ (git-integrated)       │   │ Django + gunicorn      │
                  │                        │   │ + WhiteNoise fallback  │
                  │ build: collectstatic   │   │                        │
                  │ output: staticfiles/   │   │ Postgres add-on        │
                  └────────────────────────┘   └────────────────────────┘
```

Both halves pull from the same GitHub repo. Cloudflare Pages and
Railway each run their own build on every push to `main`; no GitHub
Actions involved.

## One-time setup

### 1. Railway

1. Sign in to <https://railway.app> with GitHub.
2. **New Project → Deploy from GitHub repo** → pick `OOPAD-Final`.
3. Railway auto-detects Python via `nixpacks.toml`. The build runs:
   - `pip install uv && uv sync --frozen --no-dev`
   - `uv run python manage.py collectstatic --noinput`
4. **+ Add → Database → PostgreSQL**. Railway injects `DATABASE_URL`.
5. **Settings → Variables**, add:

   | Variable | Value |
   |---|---|
   | `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
   | `DJANGO_SECRET_KEY` | output of `python -c 'import secrets; print(secrets.token_urlsafe(64))'` |
   | `DJANGO_ALLOWED_HOSTS` | `<service>.up.railway.app,yourdomain.com` |
   | `STATIC_URL` | `https://<cf-pages-project>.pages.dev/` (or `https://static.yourdomain.com/`) |
   | `CSRF_TRUSTED_ORIGINS` | `https://yourdomain.com,https://<service>.up.railway.app` |
   | `DJANGO_TRUSTED_PROXY_IPS` | optional — see below; leave unset by default |

   `DJANGO_TRUSTED_PROXY_IPS` is a comma-separated list of addresses or
   CIDR ranges belonging to the reverse proxies in front of this
   service. Only a request whose socket address matches one of them has
   its `CF-Connecting-IP` header believed as the real client address;
   that address keys the NL-search LLM per-IP rate limiter. Leave it
   unset unless the Railway origin has been locked down to accept
   traffic from the proxy only — while the origin is directly
   reachable, any client can send the header, and trusting it lets one
   client mint a fresh quota bucket per request and drain the shared
   model budget. Unset means "trust nothing" and the limiter keys on
   the socket address instead.

6. Trigger first deploy. The `Procfile`'s `release:` runs `migrate`, then `web:` starts gunicorn.
7. Seed demo data via the Railway shell:
   ```bash
   uv run python manage.py seed_data
   ```

### 2. Cloudflare Workers / Pages (git-integrated)

Cloudflare's new project wizard routes static-site git deploys through
the **Workers Builds** UI rather than classic Pages. The mechanics are
the same; the difference is that the deploy step runs `wrangler deploy`
against the `wrangler.toml` checked into this repo.

1. Sign in to <https://dash.cloudflare.com>.
2. **Workers & Pages → Create → Connect to Git** → authorize and pick this repo.
3. Worker name: `oopad-final` (matches `name` in
   [`wrangler.toml`](../wrangler.toml) — change one if you change the
   other).
4. Production branch: `main`. Non-production branches deploy as
   versioned previews on each push.
5. **Build settings**:

   | Field | Value |
   |---|---|
   | Build command | `pip install django>=5.0 'whitenoise[brotli]>=6.6' dj-database-url>=2.1 && python manage.py collectstatic --noinput --settings=config.settings.prod` |
   | Deploy command | `npx wrangler deploy` (default — leave as-is) |
   | Non-production branch deploy command | `npx wrangler versions upload` (default) |
   | Path | `/` (default) |
   | Builds for non-production branches | ✅ (gives you preview deploys on PRs) |

   The slim build command intentionally **skips** `uv sync` and the
   heavy deps (`pandas`, `keybert`/`torch`, `playwright`).
   `collectstatic` only needs Django + WhiteNoise + dj-database-url;
   views aren't imported during the staticfile scan, so the search /
   scraper / ML deps never load. This keeps each build under a minute
   instead of 5–7 minutes for a full `uv sync`.

   `wrangler.toml` handles the deploy half:

   ```toml
   name = "oopad-final"
   compatibility_date = "2025-01-01"

   [assets]
   directory = "./staticfiles"
   not_found_handling = "404-page"
   ```

6. **Variables and Secrets** (Build):

   | Name | Value |
   |---|---|
   | `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
   | `DJANGO_SECRET_KEY` | `cf-pages-build-key-not-used-at-runtime` |
   | `DJANGO_ALLOWED_HOSTS` | `example.com` |
   | `DATABASE_URL` | `postgres://x:x@127.0.0.1:5432/x` |
   | `PYTHON_VERSION` | `3.12` |

   These are placeholders — `collectstatic` reads settings at import
   time but never connects to the DB or honors the host list. The
   real values live in Railway, not here.

7. **Save and Deploy**. First build takes about a minute; afterwards
   you get a public URL like
   `https://oopad-final.<your-subdomain>.workers.dev/`. Use
   that as the `STATIC_URL` env var on Railway (step 1.5). The URL
   must end in `/`.

### 3. Custom domain (optional)

In CF DNS for `yourdomain.com`:

| Type | Name | Target | Proxy |
|---|---|---|---|
| CNAME | `@` (root) | `<service>.up.railway.app` | proxied ✅ |
| CNAME | `static` | `<cf-pages-project>.pages.dev` | proxied ✅ |

In **CF SSL/TLS → Overview**: encryption mode `Full (strict)`.
In **Railway → Settings → Networking**: add `yourdomain.com` as a custom domain.
In **CF Pages → Custom domains**: add `static.yourdomain.com`.

## Routine deploys

- **Backend (Railway)**: every push to `main` triggers a Railway build
  via its GitHub integration.
- **Static (Cloudflare Pages)**: every push to `main` triggers a CF
  Pages build via its git integration. Preview deploys also fire on
  PRs / non-main branches.

Both pipelines run independently from the same commit; no shared state.

## One-off data repairs

These are **not** deploy steps. They are run by hand in the Railway
shell, once, after the deploy that ships them. Do not add them to
`railway.json`'s `preDeployCommand`: a failure there blocks every
subsequent deploy of the service.

### `resync_credit_buckets` — stranded 學分桶 keys

Run this once after deploying the graduation `0006` migration, and
again after any deploy that re-imports 課程架構 with changed rule
`code_prefix` values.

**Symptom it repairs.** A rule's `code_prefix` moved (migration 0006
re-keyed 學程 rules to `prefix#program_code`; `import_course_structure`
can move a 系選修 rule to the synthetic `prefix#E` key), but the
`graduation_studentcreditbucketrecord` rows already written under the
old key were not moved with it. Reads look credits up by exact key, so
the affected ring on 畢業進度 shows 0 earned with a full deficit and the
UC-7 feasibility verdict inherits the bogus shortfall.

**Before — record state on Postgres.** Open the Railway Postgres shell
and note the size of the table, so the run can be compared afterwards:

```sql
SELECT count(*) AS bucket_rows,
       count(DISTINCT student_id) AS students_with_buckets
FROM graduation_studentcreditbucketrecord;
```

Then count the bucket keys that no current rule of that student owns:

```sql
SELECT count(DISTINCT b.student_id) AS students,
       count(*)                     AS orphan_bucket_rows
FROM graduation_studentcreditbucketrecord b
WHERE NOT EXISTS (
    SELECT 1
    FROM graduation_requirementrulerecord r
    JOIN graduation_studentidentityrecord i
      ON i.requirement_id = r.requirement_id
    WHERE i.student_id = b.student_id
      AND r.code_prefix = b.code_prefix
);
```

Treat that number as a coarse signal only, never as the verdict. It
misses the common case where the stale key is still owned by a sibling
rule and what is actually missing is the NEW key: the bare `CSC` bucket
of a 學程 student is still owned by the 系選修 rule, and an `EDU` bucket
is still owned by 系必修 after the 系選修 rule moved to `EDU#E`. Zero
orphans does not mean the database is healthy. The command's
`--dry-run` is the only detector; these queries exist so the before /
after diff is checkable.

**Dry run first.** In the Railway shell (Deployments → the running
deployment → Shell):

```bash
uv run python manage.py resync_credit_buckets --dry-run
```

Healthy output on a database that needs no repair — nothing is written:

```
would re-sync 0 of 412 students (--dry-run, nothing written)
```

Output on a database that does need it, one line per affected student
(capped at 20 lines, the totals above are exact):

```
would re-sync 7 of 412 students (--dry-run, nothing written)
  skipped 3 with no completed enrollment rows (directly-seeded buckets left untouched)
  41143203s: CSC=6 -> CSC=3, CSC#AI-PROG-113=3
  41143204s: EDU=42 -> EDU=30, EDU#E=12
```

Read the arrows before continuing. Each line is
`before -> after`, and every one should split or move credits between
keys rather than drop them: the total on the right should equal the
total on the left, or exceed it when one course is designated by two
identities and now fills both rings. A line whose right-hand side lost
credits outright is worth investigating before the real run.

**Real run.** Same command without the flag:

```bash
uv run python manage.py resync_credit_buckets
```

It repeats the dry-run totals with `re-synced` instead of
`would re-sync`. The count and the per-student lines must match what
the dry run predicted. Any student it could not repair is reported
under `N students failed to re-sync (their buckets are unchanged)`
with the reason; that student's rows are rolled back, the rest still
commit.

**After — check on Postgres.** Re-run both queries above. The row count
should have grown by roughly the number of keys that were split, never
shrunk; `students_with_buckets` must be unchanged. The orphan count
should have dropped to whatever the skipped students account for. Then
load 畢業進度 for one student id from the output and confirm the ring
that read 0 now shows its real earned credits.

**Safety properties.** The command is idempotent — a second run reports
`re-synced 0 of N` and leaves the rows with their existing primary
keys. It scans only students who hold bucket rows, compares their
stored keys against the keys their current rules ask for, and writes
each repair in its own transaction. Students with no COMPLETED
enrollment rows, and students whose completed courses match no current
rule, are skipped and counted rather than wiped.

## Term rollover runbook (學期換季)

The app's idea of "this term" is one explicit value, not a date
calculation. `apps/core/semester.py` holds the checked-in fallback
(`FALLBACK_CODE`, `FALLBACK_START_MONDAY`,
`FALLBACK_NEXT_TERM_START_MONDAY`) and reads three optional overrides
from the environment:

| Variable | Example | Meaning |
|---|---|---|
| `NTNU_CURRENT_SEMESTER` | `115-1` | ROC academic year + term |
| `NTNU_SEMESTER_START_MONDAY` | `2026-09-07` | week-1 Monday, anchors the ICS export |
| `NTNU_NEXT_TERM_START_MONDAY` | `2027-02-22` | first teaching day of the term after this one |

Take both dates from the 學年度行事曆 on
<https://www.aa.ntnu.edu.tw/> and copy the first teaching day exactly.
NTNU has started on or near 9/1 since academic year 110, about a week
earlier than most Taiwanese universities, and the repo's constants were
all a week late until 2026-08. The ICS export anchors every weekly
recurring event on this value, so a wrong one ships every student a
timetable that is a week off. Verified first teaching days: 114-1
2025-09-01, 114-2 2026-02-23, 115-1 2026-09-07, 115-2 2027-02-22. The
value must also be a Monday; `apps/core/semester.py` logs an ERROR
naming the variable when it is not.

**Why it is not automatic.** `CourseOffering` rows are imported one term
at a time. `EnrollView._eligibility_gate` refuses any course with no
offering in the current term (`本學期未開課，無法選課`). If the term
moved on its own before the import landed, every 選課 on the site would
fail. That is why the value is a decision, and why the order below is
not negotiable.

**The alarm.** `tests/apps/core/test_semester_rollover.py::
test_the_configured_term_has_not_ended` fails once the configured term's
own calendar window has closed, plus `semester.ROLLOVER_GRACE_DAYS`
(3 days, enough to carry a term that ends on a Friday to the next
working Monday). It used to wait for `NEXT_TERM_START_MONDAY`, which
left the gap between two terms invisible: 114-2 ended 2026-07-31 and
115-1 begins 2026-09-07, so for five weeks CI stayed green while every
new enrollment row, every 本學期 view and the ICS export were stamped
with a term that was already over. A red line there is this runbook
asking to be run — do not bump the constants just to silence it, because
a term without its offerings is the outage described above.

### Importing a term's offerings (`import_term_offerings`)

Production's catalog holds 13590 `CourseRecord` rows, and teachers edit
those rows through the app. Neither older import path may be pointed at
it:

- `import_data` calls `update_or_create` on every `CourseRecord` in the
  export, so one run reverts the name, capacity, classroom, add rule and
  timeslots a teacher changed, for every course code the new term
  happens to contain. That is the regression F03 was written to prevent.
  It also drives the Playwright scraper, which does not run on the
  Railway host.
- `load_ntnu_fixture` refuses to run on a non-empty catalog for the same
  reason, and its `--force` reloads the whole bundled snapshot, reverting
  everything.

`import_term_offerings` is the additive path, and the only one safe to
run against production:

| Table | What the command does |
|---|---|
| `core_courseoffering` | upsert on `school + year + term + serial_number`; a row whose fields already match is not re-saved, so `updated_at` does not churn |
| `core_courseofferingtimeslot` | rewritten only when the resolved slot set actually differs |
| `core_courserecord` | created for a course code the catalog has never seen; never updated when the row already exists |
| `core_teacherrecord` | upserted on the same synthetic hashed email `import_data` uses, so no duplicate teachers appear |

It reads a gzipped copy of the scraped payload committed at
`data/offerings_<school>_<year>_<term>.json.gz` (115-1: 3243 records,
149 KB). Nothing in the command touches the network, the scraper or
Playwright.

**Preparing the data file** happens on a workstation, not on Railway,
and it is a repo change that must be merged before the import runs:

```bash
uv run python manage.py scrape_data --school ntnu --year 115 --term 1
uv run python -c "
import gzip, json, pathlib
recs = json.loads(pathlib.Path('cache/ntnu/staged/ntnu_115_1.json').read_text('utf-8'))
blob = json.dumps(recs, ensure_ascii=False, separators=(',', ':')).encode()
with gzip.GzipFile('data/offerings_ntnu_115_1.json.gz', 'wb', 9, mtime=0) as fh:
    fh.write(blob)
print(len(recs), 'records')
"
```

`mtime=0` keeps the committed bytes reproducible from the same scrape.
`tests/apps/core/test_import_term_offerings.py` then checks the file
parses, that `serial_number` keys the term uniquely, and that no value
exceeds the column width Postgres enforces.

**Dry run first**, in the Railway shell (Deployments → the running
deployment → Shell). It runs the real import inside a transaction and
rolls it back, so the numbers are exactly what the real run produces:

```bash
uv run python manage.py import_term_offerings --school ntnu --year 115 --term 1 --dry-run
```

Output from the 115-1 rehearsal, run against a scratch Postgres 16 that
was seeded with one teacher-edited catalog row:

```
ntnu 115-1: 3243 records from offerings_ntnu_115_1.json.gz
ntnu 115-1 dry run (nothing written):
  offerings created        3243
  offerings updated        0
  offerings unchanged      0
  course records created   2371
  course records untouched 872
  teachers created         1302
  timeslots written        7309
  timeslot sets unchanged  353
  skipped records          0
  skipped timeslots        14
    non-canonical period (14)
Nothing was written. Re-run without --dry-run to apply.
```

Read `course records untouched` before continuing: it counts offerings
whose catalog row already existed and was left alone, which is the whole
point of the command. On that near-empty rehearsal it is 872, almost all
of it the 871 offerings that share a course code with an earlier row in
the same payload (3243 offerings, 2372 distinct codes; the first row in
file order creates the catalog entry). Against real production expect
the opposite split: `created` small, `untouched` in the thousands. If
you see it the other way round on production, stop, because it means the
run is looking at an empty or wrong database.
`skipped timeslots` under `non-canonical period` is expected and
harmless: NTNU's 07:10 早自習 hour has period code `0`, which carries no
canonical 1..15 integer, so `import_data` drops it too. A skipped record
(`missing …`, `non-numeric credits/capacity`) means a malformed row in
the payload; the run continues and reports it rather than dying, but the
payload is worth re-scraping if the count is not zero.

**Real run.** Same command without the flag:

```bash
uv run python manage.py import_term_offerings --school ntnu --year 115 --term 1
```

The counters must match the dry run's. The whole term is one
transaction, so a failure leaves nothing half-written; it took about 20
seconds locally against Postgres 16 and will be slower over Railway's
network, holding write locks on the rows it touches for that long. Run
it outside 加退選 peak hours.

**Re-running is safe and is how a partial term gets completed.** A
second run on unchanged input reports zeroes across the board:

```
  offerings created        0
  offerings updated        0
  offerings unchanged      3243
  course records created   0
  course records untouched 3243
  timeslots written        0
```

**Known gap in the 115-1 payload.** It carries 3243 offerings against
5147 for 114-1, and the entire difference is 17 units that had not
published their 115-1 schedule when it was scraped, dominated by the
inter-university cross-listings (校際臺大 1268, 校際臺科大 530) and the
國訓 classes. NTNU's own departments are fully published: the
per-department median is 100 percent of last year's count, and the
required-course totals match (1421 for 115-1 against 1416 for 114-1).
Do not treat the smaller number as a failed scrape. Re-scrape, rebuild
`data/offerings_ntnu_115_1.json.gz`, merge, and run the command again
once those units publish; the missing offerings are added and everything
already imported is left alone.

### Closing the term you are leaving (`close_term`)

Moving the term forward does not settle the term you leave behind.
`StudentCourseEnrollmentRecord`'s docstring has promised
`enrolled --(finish term)--> completed` since the model was written and
nothing implemented it, so every row of every finished term is still
`enrolled`. Two consequences, both measured in the 115-1 rehearsal:

- The active-schedule queries are current-term scoped, so last term's
  rows correctly leave 當前課表. 歷年學期 now lists past-term rows
  whatever their status (marked `N 門尚未結算`), so the page is honest
  before this command runs — but the rows are not settled until it does.
- Nobody's 114-2 courses had ever counted toward their degree: credit
  accrual in `apps/graduation/services.py` reads `completed` rows only.

`close_term` settles exactly one finished term:

| Starting status | Becomes | Why |
|---|---|---|
| `enrolled` | `completed` | enrolled through the end of a term that is over is what "took the course" means |
| `planned` | `dropped` | a plan for a finished term was never acted on. It must not become `completed` (the student never enrolled, and awarding those credits would invent a transcript), and `dropped` is also what removes it from the feasibility planner's "already scheduled" map, which otherwise keeps reporting the course as scheduled in a term that is over |
| `dropped` | `dropped` | already settled, never rewritten |
| `completed` | `completed` | already settled, never rewritten |

`grade` and `credits_earned` are left untouched. This app has no grade
feed and inventing one would fabricate a transcript; `credits_earned`
being NULL already means "use the catalog credits" to every reader.

**It refuses the term the site is currently serving, and any future
term.** The authority is `NTNU_CURRENT_SEMESTER`, not today's date, for
the same reason the term itself is not derived from the calendar. So the
order is fixed: roll the term forward first (steps 1-4 below), then
close the one behind it.

**Expect graduation completion percentages to jump.** That is the point,
not a bug: a whole term's credits start counting for every student who
took a course in it, so 畢業進度, the UC-6 rings and the UC-7 feasibility
verdict all move on the same run. Say so before anyone reports it as a
data corruption. Nothing else about the site changes.

**Dry run first.** It runs the real settlement inside a transaction that
is rolled back, so the numbers are the ones the real run produces:

```bash
uv run python manage.py close_term --term 114-2 --dry-run
```

Output from the rehearsal, against a scratch Postgres 16 seeded with 25
students holding 139 rows in 114-2 and `NTNU_CURRENT_SEMESTER=115-1`:

```
close_term 114-2: 139 enrollment rows in this term
This rewrites student history. Take the status snapshot FIRST so the run can be undone:
  CREATE TABLE close_term_backup_114_2 AS SELECT id, status FROM core_studentcourseenrollmentrecord WHERE semester = '114-2';
114-2 dry run (nothing written):
  enrolled -> completed     100
  planned -> dropped        25
  completed (unchanged)     9
  dropped (unchanged)       5
  students resynced         25
Nothing was written. Re-run without --dry-run to apply.
```

`students resynced` counts students whose `StudentCreditBucketRecord`
snapshot is recomputed from their completed rows, which is what makes
the UC-6 rings agree with the new totals. Those per-student re-syncs run
in their own short transactions, deliberately outside the one holding
the status updates — on a real term that loop is thousands of students
long and holding write locks on every bucket row for its duration would
stall the site. A student whose re-sync fails keeps their old buckets
and is named in the report; `--resync-only` retries them.

**Take the snapshot, then run it.** The snapshot is the only thing that
makes the run reversible, so it is not optional:

```sql
CREATE TABLE close_term_backup_114_2 AS
SELECT id, status FROM core_studentcourseenrollmentrecord
WHERE semester = '114-2';
```

```bash
uv run python manage.py close_term --term 114-2
```

The counters must match the dry run's. Re-running is safe: a second run
reports zeroes on both transition rows and writes nothing.

### Undoing a `close_term` run

Restore the statuses from the snapshot table, then recompute the derived
學分桶 rows (the second step is what puts the graduation percentages
back; restoring statuses alone leaves the bucket snapshot stale):

```sql
UPDATE core_studentcourseenrollmentrecord AS r SET status = b.status
FROM close_term_backup_114_2 AS b
WHERE r.id = b.id AND r.status <> b.status;
```

```bash
uv run python manage.py close_term --term 114-2 --resync-only
```

`--resync-only` changes no status at all; it only rebuilds the buckets
of every student holding a row in that term. Verified end to end on
Postgres 16: the 139 rows went `100 enrolled / 25 planned / 9 completed
/ 5 dropped` → `109 completed / 30 dropped`, one student's total
completed credits 6 → 18, and after the two undo steps both were back to
their starting values byte for byte. Drop the snapshot table once you
are satisfied the run was correct.

### Order of operations

1. **Import the new term's offerings first.** This step is not optional
   and its order is not negotiable: `_eligibility_gate` rejects every
   course that has no offering in the configured term, so a term moved
   ahead of its import takes 選課 down site-wide. Merge the term's data
   file, then in the Railway shell (Deployments → the running deployment
   → Shell), for the term you are moving *to*:

   ```bash
   uv run python manage.py import_term_offerings --school ntnu --year 115 --term 1 --dry-run
   uv run python manage.py import_term_offerings --school ntnu --year 115 --term 1
   ```

   Never reach for `import_data` or `load_ntnu_fixture --force` here;
   both revert teacher edits across the whole catalog. See
   [Importing a term's offerings](#importing-a-terms-offerings-import_term_offerings)
   above for what each command writes and how to read the summary.

2. **Confirm the offerings actually landed**, before touching anything
   else. In the Railway Postgres shell:

   ```sql
   SELECT year, term, count(*) AS offerings
   FROM core_courseoffering
   WHERE school = 'ntnu'
   GROUP BY year, term
   ORDER BY year DESC, term DESC;
   ```

   Compare against the same half of the previous year rather than against
   a fixed number: one NTNU term is a few thousand offerings (114-1:
   5147, 115-1: 3243 with 17 units still unpublished), while the ~13.6K
   figure people remember is `core_courserecord`, the catalog across all
   terms. A row with a few hundred offerings means a partial scrape; fix
   that before step 3, not after.

3. **Move the term.** In Railway → Variables set all three together:

   ```
   NTNU_CURRENT_SEMESTER=115-1
   NTNU_SEMESTER_START_MONDAY=2026-09-07
   NTNU_NEXT_TERM_START_MONDAY=2027-02-22
   ```

   `START_MONDAY` must fall inside the term's own calendar window
   (autumn = August–January, spring = February–July). A term moved
   without its anchor leaves the ICS calendar export generating events
   for the previous semester while every other page shows the new one;
   the module logs an ERROR naming `NTNU_SEMESTER_START_MONDAY` when the
   two disagree, so check the deploy log after the restart.

4. **Update the fallbacks in the repo too**, in the same week. Edit the
   three `FALLBACK_*` constants at the top of `apps/core/semester.py` to
   match what Railway now serves and merge it. The environment keeps
   production right; the fallback keeps CI, local dev and any freshly
   provisioned environment right, and it is what the alarm test reads.

   Three repo-side companions to the same edit:
   - `.env.example` carries the same three values as commented examples,
     because it is where an operator provisioning a fresh environment
     learns the knobs exist at all.
     `tests/apps/core/test_semester_rollover.py` fails if the file and
     the fallbacks disagree, so they cannot drift apart.
   - `apps/courses/views.py: NTNU_KEY_DATES_BY_TERM` holds the home
     sidebar's academic-calendar rows per term. A term with no entry
     renders `<code> 校曆尚未更新` instead of another term's dates, so
     the page is never wrong; add the new term's 開學 / 退選截止 /
     加選截止 / 期中考 / 期末考 rows, copied verbatim from the 日間學制
     lines of the 學年度行事曆 PDF linked from
     <https://www.aa.ntnu.edu.tw/zh_tw/Calender>. Never estimate a row:
     the sidebar sits under the authoritative 本學期 heading, and the
     approximations it used to carry were a week out (加退選截止 3/1
     against the registrar's 3/8 and 3/9). If the office has not
     published the calendar yet, leave the term out.
   - `seed_data` needs no edit. Both halves of its demo data follow the
     configured term: the current-term `core.CourseOffering` rows are
     built for whichever term is configured (matching each seeded
     course's own half of the year), and `STUDENT_ENROLLMENTS` is
     re-anchored by `rebase_semester`, so the demo student's ENROLLED
     and PLANNED rows land in 本學期 with their history shifted behind
     it. Seeding literal terms was survivable while the app only
     labelled 本學期; now that the schedule queries scope to it, a
     database seeded at the new term used to give the demo account an
     empty 當前課表, an empty planner and an ICS export with no events.
     The command still skips the demo timeline entirely on an
     already-populated database unless `--force` is passed, so a
     redeploy never reverts a student's enrollment or a teacher's edit.

5. **Close the term you just left.** Only now, with the new term
   configured, will the command accept the old one. Snapshot first, dry
   run, then run it — see
   [Closing the term you are leaving](#closing-the-term-you-are-leaving-close_term)
   for what each status becomes and how to undo it:

   ```bash
   uv run python manage.py close_term --term 114-2 --dry-run
   uv run python manage.py close_term --term 114-2
   ```

   Every student who took a course last term gains its credits on this
   run, so 畢業進度 percentages jump site-wide. That is correct.

6. **Re-check after the restart:**
   - 課程搜尋 → 直接選課 on a course you know is offered — it must
     succeed rather than answer `本學期未開課，無法選課`.
   - 我的課表 (`/planner/my/`) — 本學期 should now be empty for a test
     student, with last term's courses under 歷年學期 rather than on the
     grid. Current-term scoping is what makes that split real. That
     panel reads past-term rows whatever their status, so it is populated
     even if step 5 has not run yet; before step 5 the row reads
     `N 門尚未結算`, after it the term shows its 門數 and 學分 outright.
   - 個人化 → 匯出行事曆 (.ics) — the first event must land in the new
     term's week 1, not the old one.
   - 畢業可行性 (UC-7) — the 本學期 tab should be the new term, and the
     completion percentage should have risen by last term's credits.

### Rolling back

Unset the three variables (or set them back to the previous term) and
restart. Steps 1-4 write nothing to the enrollment tables, so the only
state that changes is which semester string new enrollment rows are
stamped with; rows already written under the previous term keep their
own semester and simply drop out of 本學期 views.

Step 5 is the exception — `close_term` rewrites student history and is
undone separately, from the snapshot table, by
[Undoing a `close_term` run](#undoing-a-close_term-run). Undo the closure
FIRST, while the new term is still configured, then roll the variables
back: `--resync-only` is gated on the same "must be a past term" rule as
the closure itself, so once the variables say 114-2 again the command
refuses to touch 114-2 at all and the buckets stay stale.

## Troubleshooting

- **Build dies at `nix-env -if` with `No space left on device`**: the
  Metal build worker's local Nix store filled up (usually after a
  Railway platform incident leaves stale builds behind). Retry the
  deploy — Railway round-robins onto a fresh worker. If 2-3 retries
  in the same region all fail, switch region in
  Settings → Networking or wait 15-30 min for the pool to recover.
- **Health check returns 301 / service never goes Active**: Django
  is HTTPS-redirecting the internal HTTP probe. Make sure
  `DJANGO_SECURE_SSL_REDIRECT` is unset or `false`; the edge already
  upgrades HTTP → HTTPS for real user traffic.
- **`No DATABASE_URL environment variable set`** during preDeploy:
  the Postgres reference variable is not linked. In the web service
  Variables tab, ensure `DATABASE_URL = ${{Postgres.DATABASE_URL}}`
  exists as a reference, not a hardcoded string.

## How the static path actually works

1. `manage.py collectstatic` copies everything under `static/` into
   `staticfiles/`, content-hashing each file
   (`whitenoise.storage.CompressedManifestStaticFilesStorage`) and
   writing a `staticfiles.json` manifest of original → hashed name.
2. Railway and Cloudflare Pages both run their own `collectstatic` on
   the same commit. Hashed names are content-derived, so the manifests
   match by construction.
3. At request time, Django on Railway reads its local manifest.
   `{% static 'js/planner-app.jsx' %}` resolves to
   `<STATIC_URL>js/planner-app.<hash>.jsx`.
4. The browser fetches that URL from CF Pages. The `_headers` rules
   cache it for a year with `immutable` because the hash changes any
   time the file does.
5. If CF Pages is unavailable, browsers fall back to nothing — they'd
   need to hit `/static/...` on Railway, which WhiteNoise still
   answers. For a school demo, automatic fallback isn't worth a Worker
   in front.

## Local prod-mode smoke test

```bash
# 1. Start postgres
docker compose up -d db

# 2. Export prod env vars
export DJANGO_SETTINGS_MODULE=config.settings.prod
export DJANGO_SECRET_KEY=$(python -c 'import secrets; print(secrets.token_urlsafe(64))')
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
export CSRF_TRUSTED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
export DATABASE_URL=postgres://oopad:oopad@localhost:5432/oopad

# 3. Build static
uv run python manage.py collectstatic --noinput
uv run python manage.py migrate

# 4. Run gunicorn (NOT runserver — runserver doesn't honor STORAGES)
uv run gunicorn config.wsgi:application --bind 0.0.0.0:8000
```

Visit <http://localhost:8000/>. Inspect a page source — `/static/...`
URLs should have a hash like `planner-app.abc123def.jsx`. WhiteNoise
serves them locally; in real prod the same hashed URL points at CF
Pages.

## Cost ballpark

- Railway: $5 / month with the included $5 credit usually covers a
  single web service + small Postgres for a school project. After $5
  you pay per second of compute.
- CF Pages: free tier covers 500 builds/month + unlimited bandwidth.
- Custom domain: depends on your registrar; CF DNS itself is free.
