# OOPAD-Final — NTNU Smart Course Scheduling System

CSC0005 OOAD 期末專案。Web Application、5 人團隊、20 個 Use Cases、Django + 純 OO Domain 分層架構。

## 目前狀態

| 階段 | 狀態 |
|---|---|
| Proposal 簡報 + 規格 | 完成（見 `期末Project規格.md`）|
| 系統架構視覺圖 | 完成（見 `architecture.html`）|
| 前端高保真原型 | 完成（見 `frontend/`，從 Claude Design 匯入）|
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
├── .design-archive/            # 原始 Claude Design 交付包（README、3 份 chat 紀錄、tar.gz）
└── .claude/launch.json         # 預覽伺服器設定（architecture / frontend-prototype）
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
3. 建立各 UC 群的 abstract 與簽名 stub（α 級）+ 跨群介面契約測試（β 級）
4. 組員依 stub 填入 concrete 實作

詳細分工與分層設計見 `期末Project規格.md` 的 Appendix A。
