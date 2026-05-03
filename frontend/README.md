# Frontend Prototype — NTNU Smart Course Scheduling

Static design prototype produced by Claude Design (handoff bundle imported 2026-05-03).
This is a high-fidelity HTML/Tailwind/React prototype of the full UI; it will later
be ported into Django Templates as part of the main application.

## Preview locally

```bash
# from project root
python3 -m http.server 8766 --directory frontend
# then open
#   http://localhost:8766/             — design canvas (browse all artboards)
#   http://localhost:8766/pages/...    — open any individual page directly
```

The launch config `frontend-prototype` in `.claude/launch.json` does the same.

## What's here

| Path | Contents |
|---|---|
| `index.html` | Design canvas — React-based preview that loads each artboard as an iframe. Includes a Tweaks panel for primary color / accent / radius / density / dark mode. |
| `pages/` | 26 HTML files (14 desktop + 11 mobile + design-system). Each page is self-contained: pulls in `../styles/tokens.css` and the relevant scripts in `../js/`. |
| `pages/design-system.html` | Token swatches, typography scale, 14 component states (Card / Button / Form / Modal / Toast / Tabs / Chip / Avatar / TimeSlot Grid / Multi-Identity Progress / Course Card / Rating Radar / Grade Distribution / Empty State). |
| `styles/tokens.css` | All design tokens — color (light + dark), typography, spacing, radius, shadow. Theme-switchable via `[data-theme="dark"]` and `[data-primary="..."]` on `<html>`. |
| `js/icons.js` | Heroicons-style SVG inline registry. |
| `js/mock-data.js` | NTNU CSIE / general-ed course names, Taiwanese teacher names, ratings, time slots. |
| `js/nav.js` | Shared top navigation rendering. |
| `js/planner-app.jsx` | React app for `pages/planner.html` and `pages/planner-compare.html` (deep state — multi-version timetable + side-by-side compare). |
| `js/timeslot-grid.js` | TimeSlot Grid component with drag-select, shift-click, right-click clear, conflict detection, mobile touch. |

## Page index (matches `index.html` artboard layout)

Desktop (1440px):

| ID | Page | URL |
|---|---|---|
| P0 | 首頁 / 儀表板 | `pages/home.html` |
| P1 | 課程搜尋 | `pages/search.html` |
| P3 | 課表編輯 (主畫面) | `pages/planner.html` |
| P4 | 方案並排比較 | `pages/planner-compare.html` |
| P5 | 我的方案集 | `pages/my-schedules.html` |
| P6 | 批次加入候選池 | `pages/batch-add.html` |
| P7 | 衝堂偵測 + 替代方案 | `pages/conflict-resolver.html` |
| P8 | 教師檔案頁 | `pages/teacher-profile.html` |
| P9 | 系所開課總覽 | `pages/dept-catalog.html` |
| P10 | 畢業規劃儀表板 | `pages/graduation.html` |
| P11 | 學分試算抵免 | `pages/credit-transfer.html` |
| P12 | 評價瀏覽 | `pages/reviews.html` |
| P13 | 撰寫評價 | `pages/write-review.html` |
| P14 | 課程詳情 + 評價 | `pages/course-detail.html` |
| 00 | Design System | `pages/design-system.html` |

Mobile (390×844, iOS): `*-m.html` variants for P1, P3, P4, P6, P7, P8, P9, P10, P11, P13, P14.

## Notes from handoff

- Design AI initially mistitled the canvas as "NCCU CourseHub · 政大選課平台". Corrected to NTNU during import. All page content was already NTNU-aligned (CSIE course codes, Taiwanese names).
- The canvas (`index.html`) is a developer tool, not part of the shipping product. End users will see individual pages via Django Templates after porting.
- Tailwind / React / Babel / Chart.js are pulled from CDN. No build step required for the prototype. Production build will be added when porting to Django (`django-tailwind` for production CSS).

## Original handoff materials

The original Claude Design tarball, README, and chat transcripts are kept under
`.design-archive/` at project root for reference.
