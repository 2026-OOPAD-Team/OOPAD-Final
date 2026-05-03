# OOPAD-Final — NTNU Smart Course Scheduling System

CSC0005 OOAD 期末專案。Web Application、5 人團隊、20 個 Use Cases、Django + 純 OO Domain 分層架構。

## 目前狀態

| 階段 | 狀態 |
|---|---|
| Proposal 簡報 + 規格 | 完成（見 `期末Project規格.md`）|
| 系統架構視覺圖 | 完成（見 `architecture.html`）|
| 前端高保真原型 | 完成（見 `frontend/`）|
| Django + Domain 骨架 | 待建立 |
| 跨群介面契約測試 | 待建立 |
| 各群 UC 實作 | 待組員填空 |

## 結構

```
OOPAD-Final/
├── README.md                   # 本檔
├── 期末Project規格.md          # 規格 + 簡報內容 + Appendix（OO 設計細節）
├── architecture.html           # 系統架構視覺圖（Django MTV 五層）
├── frontend/                   # 前端原型（Tailwind + React via CDN）
│   ├── README.md               #   原型使用說明
│   ├── index.html              #   設計畫布（瀏覽所有頁面）
│   ├── pages/                  #   26 個 HTML 頁面（14 桌機 + 11 手機 + design system）
│   ├── styles/tokens.css       #   設計 tokens（含暗色模式）
│   └── js/                     #   icons / mock-data / nav / planner-app / timeslot-grid
└── .vscode/launch.json         # 預覽伺服器設定（architecture / frontend-prototype）
```

## 預覽

```bash
# 系統架構圖
python3 -m http.server 8765
# → http://localhost:8765/architecture.html

# 前端原型畫布
python3 -m http.server 8766 --directory frontend
# → http://localhost:8766/
```

## 後續規劃

1. 依 `frontend/` 視覺，建立 Django 專案骨架（apps/ + domain/ + templates/）
2. 建立純 OO domain core（`BaseCourse`、`Student`、`Teacher`、`TimeSlot`、`Subject/Observer`）
3. 建立各 UC 群的 abstract 與簽名 stub + 跨群介面契約測試
4. 組員依 stub 填入 concrete 實作

詳細分工與分層設計見 `期末Project規格.md` 的 Appendix A。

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
