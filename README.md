# OOPAD-Final — NTNU Smart Course Scheduling System

CSC0005 OOAD 期末專案。Web Application、5 人團隊、20 個 Use Cases、Django + 純 OO Domain 分層架構。

## 目前狀態

| 階段 | 狀態 |
|---|---|
| Proposal 簡報 + 規格 | 完成（見 `期末Project規格.md`）|
| 系統架構視覺圖 | 完成（見 `architecture.html`）|
| 前端高保真原型 | 完成（見 `frontend/`，含 X1-X7 補強頁）|
| Django + Domain 骨架 | 完成（tag `v0.1.0-foundation`）|
| 跨群介面契約測試 | 完成（`tests/contracts/`，3 contracts kept）|
| 前端 Templates porting | 完成（32 桌機高保真 + 28 mobile + 6 共用元件 + 0 stub）|
| 輔助頁（auth / onboarding / notifications）| 完成（`/login/`、`/onboarding/`、`/notifications/`）|
| 各群 UC 實作 | 待組員填空 |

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
│   ├── reviews/                #   Group E（待分配）
│   ├── personalization/        #   Group G（待分配）
│   └── teacher/                #   Group H（UC-18,19,20）
├── domain/                     # 純 OO（組員填空主戰場）
│   ├── core/                   #   BaseCourse / Student / Teacher / TimeSlot / Subject / Observer
│   ├── search/                 #   FilterStrategy ABC
│   ├── planner/                #   TimetablePlanner skeleton + Memento + ConflictDetector
│   ├── tools/                  #   HistoryAnalyzer / EnrollmentSimulator / EmailTemplate / SlotRecommender
│   ├── graduation/             #   IdentityProfile + RuleNode (Composite, full impl) + Tracker ABC
│   ├── reviews/                #   BaseReview ABC（占位）
│   ├── personalization/        #   CalendarSyncAdapter + TimetableTheme ABC（占位）
│   └── teacher/                #   SyllabusUpdate (Subject) + TeacherPortal
├── templates/                  # Django Templates（66 個）
│   ├── base.html、base_mobile.html
│   ├── components/             #   _nav / _mobile_tabbar / _stub_card
│   │                           #   _empty_state / _loading / _error（X3 共用 partial）
│   ├── core/                   #   login / onboarding / notifications（X1/X2/X4）
│   ├── courses|planner|graduation|reviews|personalization|teacher/
│   └── 32 桌機高保真 + 28 mobile（每頁皆有對應 _m.html 或 fallback 至桌機 RWD）
├── static/                     # tokens.css + 4 共用 JS（從 frontend/ port 來）
├── tests/                      # pytest（83 tests, 87% coverage）
│   ├── domain/                 #   純 domain unit tests
│   ├── apps/                   #   Django 整合 + URL routing smoke
│   └── contracts/              #   跨群契約 test（Planner↔Graduation、Teacher↔Student）
├── frontend/                   # 原始高保真原型（Tailwind + React 設計畫布，作為 templates 參考來源）
├── docs/
│   ├── contributing.md         #   組員填空工作流程
│   └── user-flow.md            #   6 條 user journey 串接（X6 文字版）
└── .vscode/launch.json         # 原型預覽 server 設定
```

## 後續工作

組員填空各自負責的 UC，詳細流程見 [`docs/contributing.md`](docs/contributing.md)。
跨群介面已用 `tests/contracts/` 鎖死，動 abstract 簽名要過 contract review。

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

### 6. 找你負責的 UC


- Group A（呂益鈞）：`domain/search/` + `apps/courses/`
- Group B+D+F（黃以謙 + 張呈義）：`domain/planner/`、`domain/tools/` + `apps/planner/`
- Group C（蔡政翰）：`domain/graduation/` + `apps/graduation/`
- Group H（周星瑀）：`domain/teacher/` + `apps/teacher/`
- Group E（待分配）：`domain/reviews/` + `apps/reviews/`
- Group G（待分配）：`domain/personalization/` + `apps/personalization/`

打開負責的 `domain/<group>/*.py`，找到 `raise NotImplementedError("UC-X 待 [你] 實作")`，刪掉 raise 寫實作。完成後 `uv run pytest -v` 全綠就可以開 PR。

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
- `.github/workflows/deploy-static.yml` — 把 `collectstatic` 結果推到 CF Pages
- `static/_headers` — CF Pages 的 cache + CORS rules
- `.env.example` — 必填 env vars 一覽
