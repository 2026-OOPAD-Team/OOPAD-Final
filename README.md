# OOPAD-Final — NTNU Smart Course Scheduling System

CSC0005 OOAD 期末專案。Web Application、5 人團隊、20 個 Use Cases、Django + 純 OO Domain 分層架構。

## 專案狀態

20 個 Use Cases 全數實作完成，883 個自動化測試全數通過，已部署至
production（https://ntnu-course-hub.aioproduction.com/）。

| 階段 | 狀態 |
|---|---|
| Proposal 簡報 + 規格 | 完成（見 `期末Project規格.md`）|
| 系統架構視覺圖 | 完成（見 `architecture.html`）|
| 前端高保真原型 | 完成（見 `frontend/`，含 X1-X7 補強頁）|
| Django + Domain 骨架 | 完成（tag `v0.1.0-foundation`）|
| 跨群介面契約測試 | 完成（`tests/contracts/`）|
| 前端 Templates porting | 完成（32 桌機高保真 + 28 mobile + 6 共用元件）|
| 輔助頁（auth / notifications）| 完成（`/login/`、`/notifications/`）|
| 各群 UC 實作 | 完成（UC-1 ~ UC-20）|
| 部署 | 完成（Railway + Cloudflare）|

## 結構

```
OOPAD-Final/
├── README.md
├── 期末Project規格.md          # 規格 + 簡報 + Appendix（OO 設計）
├── architecture.html           # 系統架構視覺圖（Django MTV 五層）
├── pyproject.toml              # uv 管依賴
├── manage.py
├── docker-compose.yml          # postgres dev DB
├── .github/workflows/ci.yml    # ruff + import-linter + pytest + coverage
├── .importlinter               # 跨群隔離規則
├── config/                     # Django 設定（base / dev / prod / test 分層）
├── apps/                       # 7 個 Django app（薄 controller）
│   ├── core/                   #   ORM models + ORM↔domain services + MobileAware* base
│   │                           #   + auth/onboarding/notifications views（X1/X2/X4）
│   ├── courses/                #   Group A（UC-1, UC-2）
│   ├── planner/                #   Group B+D+F（UC-3,4,5,9,10,14,15）
│   ├── graduation/             #   Group C（UC-6,7,8）
│   ├── reviews/                #   Group E（UC-11,12,13）
│   ├── personalization/        #   Group G（UC-16,17）
│   └── teacher/                #   Group H（UC-18,19,20）
├── domain/                     # 純 OO domain 層（零 Django import）
│   ├── core/                   #   BaseCourse / Student / Teacher / TimeSlot / Subject / Observer
│   ├── search/                 #   FilterStrategy + 16 個具體策略 + SearchFacade（Strategy）
│   ├── planner/                #   TimetablePlanner + TimetableMemento（Memento）+ ConflictDetector
│   ├── tools/                  #   HistoryAnalyzer / EnrollmentSimulator / EmailTemplate / SlotRecommender
│   ├── graduation/             #   IdentityProfile + RuleNode / CreditRule / RuleGroup（Composite）
│   ├── reviews/                #   BaseReview + CourseRating / StructuredReview（Template Method）
│   ├── personalization/        #   CalendarSyncAdapter + IcsExportAdapter（Adapter）+ 8 種 TimetableTheme（Strategy）
│   └── teacher/                #   SyllabusUpdate (Subject) + DjangoAnnouncementObserver（Observer）+ TeacherPortal
├── templates/                  # Django Templates（66 個）
│   ├── base.html、base_mobile.html
│   ├── components/             #   _nav / _mobile_tabbar / _stub_card
│   │                           #   _empty_state / _loading / _error（X3 共用 partial）
│   ├── core/                   #   login / onboarding / notifications（X1/X2/X4）
│   ├── courses|planner|graduation|reviews|personalization|teacher/
│   └── 32 桌機高保真 + 28 mobile（每頁皆有對應 _m.html 或 fallback 至桌機 RWD）
├── static/                     # tokens.css + 4 共用 JS（從 frontend/ port 來）
├── tests/                      # pytest（883 tests / 101 個測試檔案）
│   ├── domain/                 #   純 domain unit tests
│   ├── apps/                   #   Django 整合 + URL routing smoke
│   └── contracts/              #   跨群契約 test（Planner↔Graduation、Teacher↔Student）
├── frontend/                   # 原始高保真原型（Tailwind + React 設計畫布，作為 templates 參考來源）
├── docs/
│   ├── contributing.md         #   團隊開發工作流程
│   └── user-flow.md            #   6 條 user journey 串接（X6 文字版）
└── .vscode/launch.json         # 原型預覽 server 設定
```

## 團隊分工

- Group A（呂益鈞）：智慧搜尋 UC-1, 2 — `domain/search/` + `apps/courses/`
- Group B+D+F（張呈義）：排課引擎與選課工具 UC-3,4,5,9,10,14,15 — `domain/planner/`、`domain/tools/` + `apps/planner/`
- Group C（蔡政翰）：畢業規劃 UC-6,7,8 — `domain/graduation/` + `apps/graduation/`
- Group E+G（黃以謙）：課程評價與個人化 UC-11,12,13,16,17 — `domain/reviews/`、`domain/personalization/` + `apps/reviews/`、`apps/personalization/`
- Group H（周星瑀）：教師功能 UC-18,19,20 — `domain/teacher/` + `apps/teacher/`

跨群介面以 `tests/contracts/` 契約測試鎖定；開發流程紀錄見 [`docs/contributing.md`](docs/contributing.md)。

## 安裝與執行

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

### 3. 啟動資料庫 + 載入範例課程資料

```bash
docker compose up -d db
uv run python manage.py migrate
uv run python manage.py seed_data    # 10 老師 / 24 課 / 6 學生（含 5 位團隊成員）
```

`seed_data` 是 idempotent — 重複跑只會更新不會重複插入。要清空重來：`python manage.py seed_data --reset`。

### 4. 跑開發伺服器

```bash
uv run python manage.py runserver
# → http://localhost:8000/
```

### 5. 課程資料抓取與匯入

本系統支援自動化抓取跨校課程資料，並會自動將節次代碼轉換為絕對時間。目前支援師大資料。

#### 首次設定爬蟲環境

爬蟲透過 Playwright 控制 Chromium，第一次跑前需安裝 browser binaries：

```bash
uv sync                                  # 安裝含 playwright/pandas 在內的依賴
uv run playwright install chromium       # 下載 Chromium (約 150 MB)
```

預設以 headless 模式執行；要看視窗 debug 時用：

```bash
SCRAPER_HEADED=1 uv run python manage.py scrape_data --school ntnu --year 114 --term 1
```

#### 快速執行指令
一次完成節次初始化、資料抓取與資料匯入：
```bash
uv run python manage.py setup_schedules
uv run python manage.py scrape_data --school ntnu --year 114 113 --term 1 2
uv run python manage.py import_data --school ntnu
```

#### 強制重新解析
若需要重新解析原始資料或更新擋修規則，請在匯入時加上相關參數：
```bash
uv run python manage.py import_data --reparse
```

#### 快取路徑

每校各自隔離存放：

```
cache/<school>/raw/       # 原始下載檔 (XLS)
cache/<school>/staged/    # 解析後 JSON
```

### 6. 跑測試

```bash
uv run pytest                # all tests
uv run pytest --cov          # with coverage
uv run lint-imports          # group isolation rules
uv run ruff check .          # style + lint
```

## 部署

Production 走 Railway 跑 Django + Postgres，Cloudflare Pages 託管 static
資產。完整步驟（含 env vars、CF Pages 設定、custom domain）見
[`docs/deployment.md`](docs/deployment.md)。

關鍵檔案：

- `config/settings/prod.py` — env-driven prod settings
- `Procfile` + `nixpacks.toml` + `railway.json` — Railway 設定
- `static/_headers` — CF Pages 的 cache + CORS rules
- `.env.example` — 必填 env vars 一覽

CF Pages 與 Railway 都直接從 GitHub 連 git，各自 build 不互相依賴。
