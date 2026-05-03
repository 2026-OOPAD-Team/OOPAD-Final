# OOPAD-Final 地基設計 Spec

日期：2026-05-03
作者：黃以謙（地基實作者）
團隊：5 人（黃以謙、張呈義、呂益鈞、蔡政翰、周星瑀）+ Group E、G 待分配
專案：CSC0005 OOAD 期末 — NTNU Smart Course Scheduling System

## 0. 目標

由團隊組長（黃以謙）先實作前端 + Python class 地基，讓組員們在已對齊的介面與測試契約上「填空」實作各自負責的 UC。本 spec 為實作計畫的設計依據，本身不含程式碼。

## 1. 整體架構

採用「薄 Django + 厚純 OO Domain」分層：

```
oopad-final/
├── pyproject.toml           # uv 管依賴；Python 3.12 / Django 5.x / psycopg[binary]
├── manage.py
├── README.md                # 給組員的 onboarding（已存在，後續擴充）
├── .github/workflows/ci.yml # PR 自動跑 pytest + import-linter
├── config/                  # Django 設定（base / dev SQLite / prod PG）
├── apps/                    # Django apps（薄 controller，每群一 app）
│   ├── core/                #   共用 model + base view
│   ├── courses/             #   Group A
│   ├── planner/             #   Group B+D+F
│   ├── graduation/          #   Group C
│   ├── teacher/             #   Group H
│   ├── reviews/             #   Group E（佔位）
│   └── personalization/     #   Group G（佔位）
├── domain/                  # 純 OO（組員填空主戰場）
│   ├── core/                #   BaseCourse, Student, Teacher, TimeSlot, Subject/Observer
│   ├── search/              #   Group A
│   ├── planner/             #   Group B+D+F (planner 子集)
│   ├── tools/               #   Group B+D+F (tools 子集)
│   ├── graduation/          #   Group C
│   ├── reviews/             #   Group E（空殼 + TODO）
│   ├── personalization/     #   Group G（空殼 + TODO）
│   └── teacher/             #   Group H
├── templates/               # Django Templates（從 frontend/pages/ 改寫而來）
├── static/css|js/           # 從 frontend/styles/, frontend/js/ 整理而來
├── frontend/                # 高保真原型（已存在，作為 templates 參考來源）
└── tests/
    ├── domain/              #   純 domain 單元測試（pytest，不依賴 Django）
    ├── apps/                #   Django 整合測試（pytest-django）
    ├── contracts/           #   跨群介面契約測試
    └── conftest.py
```

關鍵原則：

- `apps/<group>/` 跟 `domain/<group>/` 命名一對一對應 — 組員只要記住「我負責 reviews」，就同時知道兩邊路徑
- Django Model 只是「持久化用的 row」，業務邏輯一律在 `domain/`。Views.py 把 ORM row 轉 domain object → 呼叫 domain 方法 → 結果寫回 ORM
- `domain/<X>/` 只能 `import domain.core` 與同層或更上層的 abstract，不可 import 別群的 concrete 類；用 `import-linter` 在 CI 強制
- 群間溝通必須走 `domain/core/observer.py` 的 Subject/Observer 或 `domain/core/` 的共用介面

## 2. 共享地基（黃以謙完整實作）

### 2.1 `domain/core/` 全寫死

| 檔案 | 內容 |
|---|---|
| `course.py` | `BaseCourse` 抽象 + `RequiredCourse` / `ElectiveCourse` / `GeneralEduCourse` 三 concrete 子類；屬性 `name / credits / timeslots / prereqs / teacher`；方法 `conflicts(other) → bool`、`get_credits() → int`、`get_avg_rating() → float`、`get_grade_dist() → GradeDist` |
| `student.py` | `Student`：`enrolled_courses[]` / `planned_versions[]` / `identity_profiles[]` / `authored_reviews[]` |
| `teacher.py` | `Teacher`：`name / email / department / title` |
| `timeslot.py` | `TimeSlot`：`day / period / week_parity（單雙週）`；`overlaps(other) → bool` |
| `observer.py` | `Subject` 抽象（`attach / detach / notify`）+ `Observer` 抽象（`update(event)`）+ `Event` dataclass |

### 2.2 各群 abstract（黃以謙寫 ABC + 簽名 stub，組員填邏輯）

| 群 | 抽象 / 介面 | concrete（誰填）|
|---|---|---|
| A 搜尋 | `FilterStrategy` ABC：`apply(courses, context) → list[BaseCourse]`；`SearchFacade` 接收 strategies 的 entry point | `ConflictFilter` / `TimeSlotGridFilter` / `RatingFilter` / `GradeDistFilter` / `NLQueryCommand` 由呂益鈞填 |
| B+D+F 排課 | `TimetablePlanner` 類別（`add_candidate / generate_combinations / save_version / undo / redo` 簽名）；`TimetableMemento` dataclass（直接寫死）；`ConflictDetector` 簽名 | 排列組合演算法、衝堂偵測、版本儲存：黃以謙 + 張呈義 |
| B+D+F 工具 | `EnrollmentSimulator` / `HistoryAnalyzer` / `EmailTemplateGenerator` / `SlotRecommender` 四類簽名 + 輸入輸出 dataclass（`EnrollmentReport`、`OfferingPrediction`）| 邏輯本體：黃以謙 + 張呈義 |
| C 畢業 | `IdentityProfile` ABC（`check_credits / get_deficit / get_rules`）；`RuleNode` Composite 全寫到能跑（`RuleGroup` / `CreditRule` 含遞迴 traverse 範例）；`DeficitReport` dataclass | `Major` / `DoubleMajor` / `Minor` / `Program` 四 concrete IdentityProfile、`GraduationTracker` / `FeasibilityChecker` / `ProgramRecommender`：蔡政翰 |
| H 教師 | `TeacherPortal` 簽名；`SyllabusUpdate(Subject)` 繼承關係 + `publish` 呼叫 `notify` 的骨架 | 通知內容、教師後台 CRUD、評價統計聚合：周星瑀 |
| E 評價 | `BaseReview` ABC + `validate / publish` Template Method 骨架 + `ReviewTemplate` 六大欄位定義 | 後期分配 |
| G 個人化 | `CalendarSyncAdapter` ABC（Adapter 介面）+ `TimetableTheme` ABC | 後期分配 |

### 2.3 跨群契約測試（最重要的「黏合劑」）

兩條跨群介面必須先用契約測試鎖死：

1. Planner ↔ Graduation：`GraduationTracker.evaluate(version) → DeficitReport`
2. Teacher ↔ Student：`SyllabusUpdate.publish(course, changes)` 透過 `Subject.notify` 通知訂閱該課的學生

契約測試先寫紅，組員實作到變綠才能 PR merge。

## 3. 前端

`frontend/` 已從 Claude Design 匯入 26 個 HTML 頁面（14 桌機 + 11 手機 + design system）。設計 tokens、tailwind 風格、暗色模式、TimeSlot Grid 互動皆完成。後續 porting 流程：

1. `frontend/pages/*.html` → `templates/<group>/*.html`，加上 `{% extends %}`、`{% url %}`、`{% for %}` 等 Django tag
2. `frontend/styles/tokens.css` → `static/css/tokens.css`（路徑改 `{% static %}` 引用）
3. `frontend/js/*` → `static/js/*`（同上）
4. `frontend/index.html`（設計畫布）保留為純 dev 工具，不進 templates

Templating 策略：

- 共用 `base.html`（nav + sidebar + content + toast）
- 共用 components 用 `{% include %}`（card / button / form_field / modal / timeslot_grid / progress_bar / course_card / rating_radar / grade_dist_bar）
- 各 UC 群有自己的 partial 目錄（`templates/courses/`、`templates/planner/`、…）

## 4. 測試

| 層 | 工具 | 覆蓋範圍 | 目標 |
|---|---|---|---|
| Unit | pytest（純 domain）| `domain/**` 所有 ABC 與 concrete | NFR-10 ≥ 80% |
| Contract | pytest（mock-driven）| 跨群介面 | 100% 介面覆蓋 |
| Integration | pytest-django | `apps/**` views + ORM | 主要 happy path |
| E2E（後期）| Playwright（可選）| 5 條核心流程 | smoke level |

`conftest.py` 共用 fixture：模擬學生、模擬課程清單、模擬歷史開課資料、模擬 GraduationTracker。

## 5. CI

GitHub Actions（每個 PR 觸發）：

1. `uv sync` 安裝依賴
2. `pytest` 跑 domain + contract + integration（必須全綠）
3. `import-linter` 跑 layer / group 隔離規則（任何群跨群 import concrete 即失敗）
4. `ruff check` 跑風格與簡單 lint
5. coverage report 留 artifact，PR 顯示

主分支保護：以上 4 項全綠才能 merge。

## 6. 執行順序（黃以謙地基階段）

階段 A — 基礎建設（1 天）

1. 建立 GitHub repo（GitHub Team 既有 org）+ branch 保護 + PR template
2. `uv init` + `pyproject.toml`（Django 5.x、psycopg[binary]、pytest、pytest-django、import-linter、ruff、coverage）
3. `django-admin startproject config .` + 7 個 app（`apps/core / apps/courses / apps/planner / apps/graduation / apps/reviews / apps/personalization / apps/teacher`）
4. PostgreSQL（dev：local docker compose；test：sqlite）
5. settings 三層分割（base / dev / prod）
6. CI workflow 骨架（先跑 echo hello world）

階段 B — Domain Core（2 天）

7. `domain/core/observer.py`（Subject + Observer + Event）
8. `domain/core/timeslot.py`（含 `overlaps` + 單雙週邏輯）
9. `domain/core/teacher.py`、`domain/core/student.py`
10. `domain/core/course.py`（`BaseCourse` 抽象 + 三子類）
11. 對應 unit tests（覆蓋率 ≥ 90%）

階段 C — 各群 Abstract + 契約測試（3–4 天）

12. `domain/search/`：`FilterStrategy` ABC + `SearchFacade`
13. `domain/planner/`：`TimetablePlanner` skeleton + `TimetableMemento` 完整實作 + `ConflictDetector` ABC
14. `domain/tools/`：4 個 stub class + 對應 dataclass
15. `domain/graduation/`：`IdentityProfile` ABC + `RuleNode` Composite 完整實作 + `GraduationTracker` ABC + `DeficitReport` dataclass
16. `domain/teacher/`：`SyllabusUpdate(Subject)` 骨架
17. `domain/reviews/` 與 `domain/personalization/`：空殼 + TODO 註解
18. `tests/contracts/`：兩支關鍵契約測試
19. `import-linter` 規則檔（`.importlinter`）

階段 D — Django Apps 骨架（2 天）

20. 各 app 的 `urls.py` + `views.py`（class-based view stub，呼叫 domain 物件）
21. `apps/core/models.py`：基本 ORM model（CourseRecord、StudentRecord、TeacherRecord）
22. ORM ↔ domain 轉換層（`apps/<group>/services.py`：`record_to_domain` / `domain_to_record`）
23. URL 配置串起所有 stub view

階段 E — 前端 Porting（3–4 天）

24. `templates/base.html`（從 `frontend/pages/` 共通結構抽取）
25. `templates/components/*.html`（11 個共用元件）
26. 5 個核心 demo 頁完整 porting（home / search / planner / planner-compare / graduation）
27. 其他 14 頁 layout porting（內容用 stub_card 引導組員填）
28. `static/css/tokens.css`、`static/js/*` 整理 + collectstatic 設定

階段 F — Onboarding 文件（1 天）

29. `README.md` 補上「組員快速上手」段落（clone → uv sync → migrate → runserver）
30. `docs/contributing.md`：填空格式說明（看 docstring 的 `UC-X 待 [name] 實作` → 寫到契約測試綠）
31. PR template + issue template

合計約 12–14 天工作量（單人專注），地基完成後組員可開始平行填空。E、G 兩群可在地基完成後再分配人選，他們的 abstract 已準備好，concrete 直接套用同樣模板。

## 7. 不在本階段做的事（YAGNI）

- 不建 React 前端（用 Django Templates + 少量 vanilla JS 即可，原型已是 server-rendable HTML）
- 不接 Google Calendar 真實 API（domain 層只放 Adapter ABC，UC-16 實作時組員寫 mock 即可，期末若有空再接真實 API）
- 不接 LLM 真實 API（UC-2 自然語言搜尋同上）
- 不做使用者註冊（用 Django Admin 預先建好 seed 學生，登入功能晚一週做）
- 不做 mobile responsive 微調（原型已有 mobile 版本，porting 時保留即可）
- 不做 production deploy（期末 demo 跑 local runserver 即可）

## 8. 風險與對應

| 風險 | 觸發條件 | 對應 |
|---|---|---|
| 跨群介面變動 | 組員寫到一半發現 API 不對 | 先過 PR 改契約測試 → 影響組員一起 review → 改完地基才能 merge concrete |
| 組員程序卡關 | 組員某 UC 卡住超過 3 天 | 開 GitHub Issue，地基作者協助；如為介面問題降級為 abstract 改動 |
| 組員 PR 沒測試 | concrete 實作沒寫對應 unit test | CI coverage 未過 80% 就阻擋 merge |
| E、G 太晚分配 | 期末前一週還沒人填 | abstract 已寫好；地基作者可在最後一週用最小成本補 concrete（每群 ~2 天） |
| 前端 porting 比預期久 | Tailwind class 巢狀調整、JS 邏輯整合 | 先做 5 個核心頁，其他 14 頁延後到組員 view 邏輯完成後再 polish |
