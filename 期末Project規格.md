# CSC0005 OOAD 期末 Project 規格

> 課程：國立臺灣師範大學 資訊工程學系 CSC0005
> 學期：2025-2 (Spring 2026)

---

## 1. 基本要求

| 項目 | 規定 |
|------|------|
| 團隊人數 | 4–5 人 |
| 每人負責 Use Cases | 2–4 個 |
| 總 Use Cases（4 人） | 8–16 個 |
| 總 Use Cases（5 人） | 10–20 個 |
| Use Case 數不足 | 成績按比例扣減 |

## 2. 架構選擇（至少符合其一）

- [ ] **Mobile App** — iOS / Android / Windows 手機或平板
- [ ] **Web Service** — 供 mobile app 存取，需實作簡易 client（不能只顯示 JSON/XML）
- [ ] **Web Application** — 設計於 mobile browser 顯示（需在實機或模擬器測試）

> 後兩者可使用 OO web framework（Django, Rails, .NET, JSP 等）

## 3. 專案內容限制

- 可以是遊戲、個人資訊管理、資料庫系統等
- **必須**能產生 non-trivial 的 class 結構，並套用 design patterns
- **禁止**直接使用現成系統作為整個專案
- **禁止**只靠安裝現有軟體完成
- **必須**有部分自行設計與實作的內容

## 4. Proposal 簡報要求

| 項目 | 規定 |
|------|------|
| 時間 | 5 分鐘 |
| 頁數上限 | 10 頁 |
| 格式 | PowerPoint 或 PDF（中英皆可） |
| 繳交期限 | **3/19（四）中午 12:00 前**上傳至課程廣場 |
| 報告日期 | **3/20（五）上午**，Google Meet 線上報告 |

### 簡報必須涵蓋三大方向

1. **Summary** — 專案高層概述：目標是什麼？完成後系統能做什麼？
2. **Requirements** — 功能性需求 + 非功能性需求（平台、使用者數量等）及其 responsibilities
3. **Users & Tasks** — 使用者類型、各類使用者的任務、以 Use Case 呈現（含異常流程），數量需與團隊人數匹配

---

## 5. 簡報內容（10 頁）

> 以下按簡報頁面編排，可直接轉為 PowerPoint / PDF。
> 聚焦三大方向：**Summary（2 頁）→ Requirements（2 頁）→ Users & Tasks（5 頁）**
> 技術實作細節見 [Appendix A](#appendix-a-oo-設計細節技術附錄)。

---

### Slide 1 — Title

| 項目 | 內容 |
|------|------|
| 題目 | **選課及預排課整合系統** (Smart Course Scheduling System) |
| 課程 | CSC0005 OOAD — 期末 Project Proposal |
| 架構 | Web Application（Django MTV = MVC） |
| 團隊 | 5 人（每人 4 個 Use Cases，共 20 個） |

---

### Slide 2 — Summary：問題與願景

**大學生選課痛點 → 我們的解法**

| # | 痛點 | 解法 |
|---|------|------|
| 1 | 選課系統沒辦法篩選「不衝堂的課」，加了一堆才發現都跟目前課表衝突 | 智慧篩選：僅顯示與現有課表不衝突的課程，支援視覺化時段格子點選 |
| 2 | 想比較不同修課組合，但只能在腦中排列組合 | **多方案排課**：候選課程自動排列組合，並排比較各版本（最大賣點） |
| 3 | 不清楚各身分別（雙主修/輔修/學程）學分各缺多少 | 多身分別學分追蹤 + 設定目標畢業學期自動判斷能否修完 |
| 4 | 不知道自己只差一門課就能多拿一個學程 | 相似學程推薦：自動偵測差幾門課可完成的學程 |
| 5 | 選課前不知道教學品質、歷史成績分佈 | 課程評分 + 成績分佈圖 + 結構化修課心得 + 社群動態牆 |
| 6 | 登記選課不知道自己的身分優先序能不能選到 | 登記模擬：依往年選課回報，分析身分優先序選到機率 |
| 7 | 加簽流程繁瑣，要自己查老師信箱寫信 | 加簽信模板一鍵寄出 |
| 8 | 課表無法同步行事曆、外觀無法客製化 | Google Calendar 同步 + 課表主題商店 |

**一句話願景**：一套整合「多方案排課」、「多身分畢業規劃」與「課程情報」的 Web Application，讓選課從猜測變成決策。

---

### Slide 3 — Summary：系統架構與技術選型

**為什麼選 Django？**

- OO web framework，天然支援 MVC 架構（Django 稱為 MTV）
- 內建 ORM、Admin 後台、Template 引擎，快速建構原型
- Python 生態系豐富，可串接 LLM API

**架構總覽**

| 層級 | 角色 | 對應技術 |
|------|------|---------|
| 前端（View） | 課表 UI、方案比較介面、評價頁面、主題商店、動態牆 | Django Templates + HTML/CSS/JS |
| 邏輯層（Controller） | 接收請求、驗證、呼叫商業邏輯 | Django Views |
| 資料層（Model） | 課程、課表方案、評價、畢業規則、教師資訊等物件 | Django ORM + SQLite / PostgreSQL |
| 管理後台 | 課程匯入、規則維護、心得審核 | Django Admin |
| 離線數據 | 歷史開課記錄、選課回報資料 | CSV / JSON 匯入 |
| 外部整合 | 行事曆同步、寄信 | Google Calendar API、mailto 協議 |

---

### Slide 4 — Requirements：Functional Requirements

> 系統**必須做到的事** — 每項需求對應一個 responsibility。

| # | 需求 | 說明 |
|---|------|------|
| FR-1 | 課程資料管理 | 多重時段、必選修屬性、系所權重、先修課門檻、開課教師資訊 |
| FR-2 | 智慧衝堂篩選 | 篩選時可僅顯示「與現有課表不衝堂」的課程，涵蓋單雙週與考試時間 |
| FR-3 | 多身分別學分追蹤 | 支援主修/雙主修/輔修/學程各自獨立追蹤學分完成度 |
| FR-4 | 先修課驗證 | 遞迴檢查先修課鏈是否滿足 |
| FR-5 | 多維度篩選 | 時段格子點選 + 教師 + 評分 + 成績分佈 + 學分數組合過濾（參考 NTU Rating 的時段 Grid UI） |
| FR-6 | 空堂推薦 | 偵測課表空白時段，推薦符合畢業缺額的課程 |
| FR-7 | 多方案排課 | 同一時段可加入多門候選課程，自動排列組合為不同方案，支援並排比較與 undo/redo |
| FR-8 | 歷史數據分析 | 解析歷史開課資料與選課回報，用於四年預排與登記模擬 |
| FR-9 | 登記選課模擬 | 依歷史選課回報，模擬第一階段登記選課的身分優先序選到機率 |
| FR-10 | 自然語言查詢 | 接收自然語言描述，透過 LLM 轉為篩選條件 |
| FR-11 | 目標畢業學期檢查 | 設定目標畢業學期（如大四上），自動判斷當前規劃是否能在期限前修完 |
| FR-12 | 相似學程推薦 | 抓取各學程所需課程，自動推薦「只差一兩門課就能多拿」的學程 |
| FR-13 | 課程評分 + 成績分佈 | 多維度評分（教學品質、難度、實用性、工作量）+ 歷史成績分佈圖（A+ 幾%等） |
| FR-14 | 結構化修課心得 | 固定欄位模板（授課內容/教學方式/上課教材/作業考試方式/評分佔比/短評心得）+ 按讚/留言 + 排序（最新、最高分、最多讚）+ **徵文榜**：缺乏評價的課程可發起徵文，驅動社群互助 |
| FR-15 | 加簽信模板 | 整合教師信箱，一鍵產生加簽詢問信模板，跳轉至寄信 APP 直接寄出 |
| FR-16 | Google Calendar 同步 | 將課表同步至 Google Calendar，課程異動時自動更新 |
| FR-17 | 課表主題商店 | 套用不同課表視覺主題，支援瀏覽/套用/分享主題 |
| FR-18 | 課程評價動態牆 | 跨課程的最新評價時間軸（Feed），可追蹤特定課程/教師，社群驅動的選課情報平台 |

---

### Slide 5 — Requirements：Non-Functional Requirements

> 系統的**限制條件與品質屬性** — 影響架構決策。

| # | 需求 | 說明 |
|---|------|------|
| NFR-1 | 離線優先 | 課程資料與歷史數據以 CSV/JSON 離線匯入，減少外部 API 依賴 |
| NFR-2 | 行動瀏覽器相容 | 支援 Safari / Chrome mobile browser，響應式設計 |
| NFR-3 | 效能 | 方案排列組合與衝堂篩選需在 2 秒內回應 |
| NFR-4 | 可擴展性 | 不同身分別的畢業規則、學程規則可自由擴充 |
| NFR-5 | 內容審核 | 心得分享需防止不當內容（管理員審核 + 自動過濾） |
| NFR-6 | 安全性與隱私 | 學生成績、評價等個人資料加密儲存；系統採角色權限控管，禁止未授權存取 |
| NFR-7 | 併發承載 | 選課高峰期（開學前一週）需支援至少 500 位使用者同時操作，無明顯延遲 |
| NFR-8 | 可用性 | 首次使用者 5 分鐘內能完成第一次多方案排課，UI 直覺無需額外教學文件 |
| NFR-9 | 資料一致性 | 多裝置同時編輯課表方案時，以樂觀鎖（Optimistic Locking）確保版本一致不衝突 |
| NFR-10 | 可維護性 | 模組化設計，新增功能模組不影響現有模組；單元測試覆蓋率 ≥ 80%（對應 Loose Coupling） |

> 每項 FR 都有明確的 responsibility owner，確保 high cohesion + loose coupling。
> 詳細的物件對應表與 Design Patterns 見 [Appendix A](#appendix-a-oo-設計細節技術附錄)。

---

### Slide 6 — Users & Tasks：Actors 與 Use Case 總覽

#### 四種使用者（Actors）

| Actor | 說明 | 主要任務 |
|-------|------|---------|
| **一般學生** | 大學部學生 | 搜尋課程、多方案排課、查看畢業進度、評分與心得、匯出課表 |
| **跨身分學生** | 雙主修/輔修/學程學生（繼承一般學生所有功能） | 多身分別學分追蹤、學程要求檢查、相似學程推薦 |
| **授課教師** | 開課與管理課程的教師 | 發布/更新課程資訊、發布課綱調整、查看課程評價回饋 |
| **系統管理員** | 維護系統的管理人員 | 匯入歷史數據、維護畢業/學程規則、審核不當心得 |

#### Use Case 總覽（20 個 = 5 人 × 4 個）

| 群組 | Use Cases | 數量 |
|------|-----------|------|
| A. 智慧搜尋 | UC-1 不衝堂篩選搜尋（含時段格子 UI）· UC-2 自然語言搜尋 | 2 |
| B. 多方案排課 | UC-3 建立候選清單並排列組合方案 · UC-4 並排比較方案 · UC-5 課表 Undo/Redo | 3 |
| C. 畢業規劃與學程 | UC-6 多身分別學分追蹤 · UC-7 設定目標畢業學期並檢查可行性 · UC-8 相似學程推薦 | 3 |
| D. 長期規劃 | UC-9 四年預排課表 · UC-10 空堂課程推薦 | 2 |
| E. 課程評價 | UC-11 多維度評分 · UC-12 查看歷史成績分佈 · UC-13 結構化撰寫心得與徵文 | 3 |
| F. 選課工具 | UC-14 模擬登記選課 · UC-15 一鍵產生加簽信 | 2 |
| G. 課表個人化與匯出 | UC-16 Google Calendar 同步 · UC-17 套用課表主題 | 2 |
| H. 教師功能 | UC-18 發布/更新課程資訊 · UC-19 發布課綱調整公告 · UC-20 查看課程評價統計 | 3 |
| | | **共 20 個** |

> 系統管理功能（歷史數據匯入、規則維護、心得審核）透過 Django Admin 後台實現。

---

### Slide 7 — Users & Tasks：Use Case 詳解（多方案排課 — 最大賣點）

#### UC-1 以「不衝堂」條件篩選搜尋課程

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 開啟課程搜尋 → 2. 可透過**視覺化時段格子**（週一~週五 × 15 節次 Grid）點選可用時段 → 3. 勾選「僅顯示不衝堂」→ 4. 系統比對現有課表時段，自動排除會衝突的課程 → 5. 可疊加其他條件（教師/學分/評分/系所/通識類別）→ 6. 回傳篩選結果 |
| Exception | 勾選後零結果 → 提示「目前課表已滿，建議移除某門課再搜尋」 |

#### UC-3 建立候選課程清單並排列組合為方案

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 對同一時段加入多門有興趣的候選課程 → 2. 系統自動排列組合，產生所有不衝堂的方案 → 3. 每個方案顯示總學分、空堂分佈、畢業學分影響 → 4. 學生將喜歡的方案儲存為版本 |
| Exception | 候選課程過多導致組合爆炸 → 限制每時段最多 5 門候選，提示精簡；所有組合皆衝堂 → 提示調整候選清單 |

#### UC-4 並排比較多版本課表方案

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 選擇 2–3 個已儲存方案 → 2. 系統並排顯示差異（學分數、空堂數、衝堂數、各身分別畢業缺額影響）→ 3. 結合目標畢業學期檢查（→ UC-7），標示哪些方案可能導致延畢 |
| Exception | 僅一個方案 → 提示先建立第二方案；方案已過期（課程異動）→ 標註異動項目 |

#### UC-7 設定目標畢業學期並檢查可行性

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 設定目標畢業學期（如大四上）→ 2. 系統依當前已修 + 計畫中學分 + 歷史開課時段，計算各身分別學分是否能在期限前修完 → 3. 若有風險 → 列出瓶頸課程（如「這門必修只開在下學期，你必須在大三下修」） |
| Exception | 目標過於樂觀 → 顯示「至少需延至 X 學期」並建議調整方案 |

---

### Slide 8 — Users & Tasks：Use Case 詳解（畢業規劃與長期規劃）

#### UC-6 多身分別學分完成度追蹤

| 項目 | 內容 |
|------|------|
| Actor | 跨身分學生 |
| Main Flow | 1. 設定身分別（主修 + 雙主修/輔修/學程，可多選）→ 2. 系統依各身分別規則獨立計算通識/必修/選修/自由學分完成度 → 3. 以多欄進度條分別顯示各身分別缺額 |
| Exception | 某身分別規則尚未建檔 → 標註「規則待更新」；同一門課同時算入多個身分別 → 系統自動標示重疊學分 |

#### UC-8 相似學程推薦

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 系統比對學生已修 + 計畫課程與所有學程的要求 → 2. 找出「只差 1–3 門課就能完成」的學程 → 3. 列出推薦學程及對應缺少的課程，標註這些課的開課時段 |
| Exception | 沒有接近完成的學程 → 顯示「目前尚無接近完成的學程」；缺少的課程本學期未開 → 標註預計開課學期 |

#### UC-9 四年預排課表（依歷史數據）

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 選擇未來學期 → 2. 系統根據**歷史開課數據**顯示該學期預計開設的課程 → 3. 學生將課程預排至該學期 → 4. 系統驗證先修課順序 + 連動畢業可行性（→ UC-7） |
| Exception | 歷史數據不足 → 標註「無法預測，建議詢問系辦」；先修課排序錯誤 → 警告並標紅 |

#### UC-10 空堂時段課程推薦

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 系統偵測課表空白時段 → 2. 交叉比對各身分別畢業缺額 → 3. 推薦該時段不衝堂且符合缺額的課程 → 4. 依畢業急迫度 + 課程評分排序 |
| Exception | 該時段無符合課程 → 顯示鄰近時段替代；已無缺額 → 顯示「學分已滿足」 |

---

### Slide 9 — Users & Tasks：Use Case 詳解（評價、選課工具、個人化）

#### UC-11 對已修課程多維度評分

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 進入已修課程清單 → 2. 為 4 維度（教學品質、考試難度、實用程度、工作量）打 1–5 分 → 3. 發佈後自動更新該課程綜合評分 |
| Exception | 未修過 → 阻止評分；已評過 → 顯示舊評分，允許修改 |

#### UC-12 查看課程歷史成績分佈

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 在課程詳情頁查看成績分佈圖（A+ / A / B+ / ... 各佔幾%）→ 2. 可切換不同學期查看趨勢 → 3. 成績分佈可作為篩選條件（如「只看 A+ 率 > 20% 的課」） |
| Exception | 該課無成績分佈資料 → 顯示「尚無資料，歡迎回報」 |

#### UC-13 結構化撰寫心得與徵文

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 選擇已修課程 → 2. 依**結構化模板**填寫固定欄位：📌授課內容、📌教學方式、📌上課教材、📌作業考試方式、📌評分佔比、📌短評心得（參考 NTU Rating 格式）→ 3. 發佈後進入動態牆，可被按讚/留言 → 4. 若某課程缺乏評價，可點選「**我要徵文**」發起徵文，進入**徵文榜**排行；其他同學看到徵文後可撰寫心得回應 |
| Exception | 模板欄位未填完 → 提示必填欄位；重複徵文 → 顯示「已有徵文」 |

#### UC-14 模擬登記選課結果

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 學生輸入想登記的課程清單 + 自己的身分（年級、系所）→ 2. 系統依**往年選課回報資料**，分析第一階段登記選課的身分優先序 → 3. 顯示各課程「預估選到機率」 |
| Exception | 無歷史回報資料 → 顯示「無法估算，建議參考往年修課人數」；該課為新開課 → 標註「首次開課」 |

#### UC-15 一鍵產生加簽詢問信

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 在課程詳情頁點選「申請加簽」→ 2. 系統帶入教師姓名、信箱、課程名稱，套用加簽信模板 → 3. 學生可編輯內容 → 4. 點選「寄出」→ 跳轉至寄信 APP（mailto），信件內容已自動帶入 |
| Exception | 教師信箱缺漏 → 提示「請自行查詢教師信箱」；該課不需加簽 → 隱藏加簽按鈕 |

#### UC-16 課表同步至 Google Calendar

| 項目 | 內容 |
|------|------|
| Actor | 學生 |
| Main Flow | 1. 連結 Google 帳號 → 2. 選擇要同步的課表方案 → 3. 系統將課程建立為 Google Calendar 重複事件 → 4. 課表異動時自動同步更新 |
| Exception | Google 授權失敗 → 提示重新授權；退課後 → 自動刪除對應行事曆事件 |

---

### Slide 10 — Users & Tasks：Use Case 詳解（教師功能）+ 對應總覽

#### UC-18 發布與更新課程資訊（Actor: 教師）

| 項目 | 內容 |
|------|------|
| Actor | 授課教師 |
| Main Flow | 1. 教師登入 → 2. 建立/編輯課程資訊（時段、教室、修課上限、加簽規則）→ 3. 系統自動通知已加入該課的學生 |
| Exception | 時段與其他自己開的課衝突 → 警告 |

#### UC-19 發布課綱調整公告（Actor: 教師）

| 項目 | 內容 |
|------|------|
| Actor | 授課教師 |
| Main Flow | 1. 教師選擇課程 → 2. 發布課綱調整（評分方式、教材變更等）→ 3. 系統推播通知給已選/關注該課的學生 |
| Exception | 課程尚未建立 → 引導先建立課程 |

#### UC-20 查看課程評價統計（Actor: 教師）

| 項目 | 內容 |
|------|------|
| Actor | 授課教師 |
| Main Flow | 1. 教師查看自己課程的評分統計（4 維度平均、雷達圖、趨勢）→ 2. 瀏覽學生心得（匿名）→ 3. 可查看歷年成績分佈對比 |
| Exception | 該課尚無評價 → 顯示「尚無評價資料」 |

#### 痛點 × Use Case × Requirements 對應總覽

| 痛點 | 對應 Use Case | 對應 FR |
|------|--------------|---------|
| 無法篩選不衝堂的課 | UC-1 不衝堂篩選（時段格子 UI） | FR-2, FR-5 |
| 無法比較修課組合 | UC-3 排列組合方案 · UC-4 比較方案 · UC-5 Undo/Redo | FR-7 |
| 多身分別學分混亂 | UC-6 多身分追蹤 · UC-7 畢業可行性 | FR-3, FR-11 |
| 不知差幾門能拿學程 | UC-8 相似學程推薦 | FR-12 |
| 不知教學品質與成績 | UC-11 評分 · UC-12 成績分佈 · UC-13 結構化心得與徵文 | FR-13, FR-14, FR-18 |
| 登記不知能否選到 | UC-14 登記模擬 | FR-9 |
| 加簽流程繁瑣 | UC-15 加簽信 | FR-15 |
| 課表無法同步/客製 | UC-16 Calendar 同步 · UC-17 主題商店 | FR-16, FR-17 |
| 課程資訊不即時 | UC-18 教師發布 · UC-19 課綱調整 | FR-1 |

---

## Appendix A — OO 設計細節（技術附錄）

> 以下為簡報口頭補充或 Q&A 備用材料，不放入簡報頁面中。

### A.1 FR → Responsibility 對應表

| FR | 負責物件 | 設計原則 |
|----|---------|---------|
| FR-1 | `BaseCourse` 及其子類別 | Inheritance — 必修/選修/通識各有子類別 |
| FR-2 | `ConflictDetector` + `ConflictFilter` | High Cohesion — 偵測與篩選職責分離 |
| FR-3 | `GraduationTracker` + `IdentityProfile` 子類別 | Composite（規則樹）+ Inheritance（多身分別） |
| FR-4 | `PrerequisiteChecker` | 遞迴 traversal |
| FR-5 | `FilterStrategy` 介面 + `TimeSlotGridFilter` | Strategy — 篩選條件可替換（含 `RatingFilter`, `GradeDistFilter`, `TimeSlotGridFilter`） |
| FR-6 | `SlotRecommender` | 組合 FR-2 + FR-3 |
| FR-7 | `TimetablePlanner` + `TimetableMemento` | Memento（undo/redo）+ 排列組合產生器 |
| FR-8 | `HistoryAnalyzer` | Encapsulation — 封裝歷史查詢 |
| FR-9 | `EnrollmentSimulator` | Encapsulation — 封裝身分優先序模擬 |
| FR-10 | `NLQueryCommand` | Command — 指令物件化 |
| FR-11 | `GraduationFeasibilityChecker` | 委派 `GraduationTracker` + `HistoryAnalyzer` |
| FR-12 | `ProgramRecommender` | 比對學生已修課程與學程規則 |
| FR-13 | `BaseReview` + `CourseRating` + `GradeDistribution` | Inheritance + Template Method |
| FR-14 | `StructuredReview` + `ReviewTemplate` + `WantedReviewBoard` | Template Method — 固定欄位模板；Observer — 徵文通知 |
| FR-15 | `EmailTemplateGenerator` | Encapsulation — 封裝模板產生邏輯 |
| FR-16 | `CalendarSyncAdapter` | Adapter — 封裝 Google Calendar API |
| FR-17 | `TimetableTheme` + `ThemeStore` | Strategy — 主題可替換 |
| FR-18 | `ReviewFeed` + `FeedAggregator` | Observer — 新心得自動推送至動態牆；Strategy — 排序/過濾策略可替換 |

### A.2 OO 設計原則（課程 Ch.1 概念對應）

> 傳統 functional decomposition 的問題：weak cohesion + tight coupling → ripple effects。
> OO paradigm 的核心：讓 objects 各自承擔 responsibilities，而非由一個 main program 控制一切。

| 原則 | 定義（課程內容） | 系統中的體現 |
|------|----------------|------------|
| **Abstraction** | entity 提供的 concepts，讓你完成任務（Ch.1 §3） | `BaseCourse` 定義 public interface；`BaseReview` 定義 `validate()`, `publish()` |
| **Encapsulation** | 隱藏 implementation details（Ch.1 §3） | 課程內部資料為 private；`EnrollmentSimulator` 封裝身分優先序計算邏輯 |
| **High Cohesion** | 一個 class 只做一件事（Ch.1 §4） | `ConflictDetector` 只偵測、`GraduationTracker` 只追蹤學分、`ProgramRecommender` 只推薦學程、`WantedReviewBoard` 只管理徵文 |
| **Loose Coupling** | 物件間依賴越少越好（Ch.1 §4） | 透過 abstract interface 溝通；替換 `FilterStrategy` / `ReviewSortStrategy` / `TimetableTheme` 不影響其他模組 |
| **Polymorphism** | superclass interface 操作不同 subclass（Ch.1 §9） | `IdentityProfile` 子類別各自計算學分規則；`BaseReview` 子類別各自驗證邏輯 |
| **Resilience to Change** | 設計能優雅應對需求變更（Ch.1 §2-3） | 新增身分別只需繼承 `IdentityProfile`，新增評價類型只需繼承 `BaseReview`，新增 Feed 排序方式只需實作新 Strategy |

### A.3 Class Hierarchy（UML Class Diagram）

#### Inheritance ①：Course Hierarchy

```
          ┌───────────────────┐
          │   <<abstract>>    │
          │    BaseCourse     │
          │───────────────────│
          │ - name            │
          │ - credits         │
          │ - timeslots       │
          │ - prereqs         │
          │ - teacher: Teacher│
          │───────────────────│
          │ + getCredits()    │
          │ + conflicts(other)│
          │ + getAvgRating()  │
          │ + getGradeDist()  │
          └────────┬──────────┘
        ┌──────────┼───────────┐
        ▽          ▽           ▽
  RequiredCourse  ElectiveCourse  GeneralEduCourse
```

#### Inheritance ②：Identity Profile Hierarchy（多身分別）

```
          ┌───────────────────┐
          │   <<abstract>>    │
          │  IdentityProfile  │
          │───────────────────│
          │ + checkCredits()  │
          │ + getDeficit()    │
          │ + getRules()      │
          └────────┬──────────┘
     ┌──────┬──────┼──────┬──────┐
     ▽      ▽      ▽      ▽      ▽
  Major  DoubleMajor  Minor  Program  ...
```

#### Inheritance ③：Review Hierarchy

```
          ┌────────────────────┐
          │    <<abstract>>    │
          │     BaseReview     │
          │────────────────────│
          │ + validate()       │  ← Template Method hook
          │ + publish()        │
          └────────┬───────────┘
            ┌──────┼───────┐
            ▽      ▽       ▽
       CourseRating  StructuredReview  CourseComment
                     (固定 6 欄位模板)
```

#### Composition 組合關係

```
Student ──┬── TimetablePlanner ◆──── TimetableVersion ◆──── TimeSlot ──── BaseCourse
          │                                                                    │
          ├── IdentityProfile[] (多身分別)                                  Teacher
          │       │
          │   ◆── RuleNode (Composite: RuleGroup / CreditRule)
          │
          ├── AuthoredReviews (CourseRating / StructuredReview / CourseComment)
          │
          ├── ThemePreference ──── TimetableTheme
          │
          └── FollowedFeeds ──── ReviewFeed ◆──── FeedAggregator
                                                      │
                                              WantedReviewBoard (徵文榜)
```

### A.4 Design Patterns 詳細對應

| Pattern | 應用場景 | OO 原理 |
|---------|---------|---------|
| **Composite** | 畢業規則樹（RuleGroup 包含 CreditRule） | Inheritance + Polymorphism |
| **Strategy** | 篩選器組合 / 心得排序 / 課表主題 / 動態牆排序 | Encapsulation — 演算法可替換 |
| **Template Method** | `BaseReview.publish()` 骨架；`StructuredReview` 的固定欄位驗證 | Inheritance + Polymorphism |
| **Memento** | 課表 undo/redo | Encapsulation |
| **Command** | 自然語言 → 系統操作 | Abstraction |
| **Observer** | 加課 → 學分更新；教師發布 → 學生通知；新心得 → 動態牆推送；徵文回應 → 通知徵文者 | Loose Coupling |
| **Adapter** | Google Calendar API 封裝 | Encapsulation |
| **Singleton** | `CourseDatabase` 全域唯一 | Encapsulation |

### A.5 物件間的 Message Passing

```
// 多方案排列組合流程
Student → TimetablePlanner.addCandidate(slot, course)
  → TimetablePlanner.generateCombinations()
  → ConflictDetector.filterValid(combinations)
  → GraduationTracker.evaluateEach(validCombinations)
  → return List<TimetableVersion>

// 目標畢業學期檢查
Student → GraduationFeasibilityChecker.check(targetSemester)
  → IdentityProfile[].forEach(p → p.getDeficit())
  → HistoryAnalyzer.predictOfferings(deficitCourses)
  → return FeasibilityReport (可行 / 有風險 / 不可能)

// 登記選課模擬
Student → EnrollmentSimulator.simulate(courseList, identity)
  → HistoryAnalyzer.getEnrollmentReports(course)
  → return Map<Course, Probability>

// 結構化心得撰寫與徵文
Student → StructuredReview.create(course, templateFields)
  → ReviewTemplate.validate(fields)  ← Template Method
  → StructuredReview.publish()
  → Observer: ReviewFeed.notify(newReview)  ← 推送至動態牆
  → WantedReviewBoard.fulfill(course)  ← 若該課有徵文，標記已回應

// 徵文流程
Student → WantedReviewBoard.requestReview(course)
  → Observer: 追蹤該課的學生收到徵文通知

// 加簽信產生
Student → EmailTemplateGenerator.generate(course)
  → Teacher.getEmail()
  → return mailto: URL (帶入模板信)

// Google Calendar 同步
Student → CalendarSyncAdapter.sync(timetableVersion)
  → GoogleCalendarAPI.createEvents(events)
  → Observer: 課表異動 → CalendarSyncAdapter.update()

// 時段格子搜尋
Student → TimeSlotGridFilter.selectSlots(grid)
  → FilterStrategy.apply(selectedSlots + otherFilters)
  → return List<BaseCourse>
```

### A.6 痛點 × UC × FR × OO 原則 全局對應

| 痛點 | Use Case | FR | 核心 OO 原則 / Pattern |
|------|----------|-----|----------------------|
| 不衝堂篩選 | UC-1 | FR-2, FR-5 | Strategy（ConflictFilter + TimeSlotGridFilter）|
| 多方案排課 | UC-3, UC-4, UC-5 | FR-7 | Memento + 排列組合 |
| 多身分學分 | UC-6, UC-7 | FR-3, FR-11 | Composite + Inheritance（IdentityProfile）|
| 學程推薦 | UC-8 | FR-12 | Encapsulation（ProgramRecommender）|
| 四年預排 | UC-9, UC-10 | FR-8, FR-6 | Encapsulation（HistoryAnalyzer）|
| 課程評價 | UC-11, UC-12, UC-13 | FR-13, FR-14, FR-18 | Template Method + Strategy + Observer |
| 登記模擬 | UC-14 | FR-9 | Encapsulation（EnrollmentSimulator）|
| 加簽信 | UC-15 | FR-15 | Encapsulation（EmailTemplateGenerator）|
| Calendar 同步 | UC-16 | FR-16 | Adapter（CalendarSyncAdapter）|
| 主題商店 | UC-17 | FR-17 | Strategy（TimetableTheme）|
| 教師功能 | UC-18, UC-19, UC-20 | FR-1 | Observer（教師發布 → 學生通知）|

---

## 6. Checklist

- [x] 架構符合三選一 → Web Application (MVC)
- [x] Use Case 數量充足 → 20 個（5 人團隊，每人 4 個）
- [x] 四種 Actor → 一般學生、跨身分學生、授課教師、系統管理員
- [x] 有自行設計與實作的部分 → 排列組合引擎、多身分追蹤、登記模擬等皆自行實作
- [x] 能套用 Design Patterns → Composite, Strategy, Template Method, Memento, Command, Observer, Adapter, Singleton
- [x] 簡報聚焦三大方向 → Summary / Requirements / Users & Tasks
- [x] 簡報 ≤ 10 頁（技術細節移至 Appendix）
- [x] 選課制度正確 → 第一階段登記（身分優先序）+ 第二階段即時加退選
- [x] 學分追蹤支援多身分別 → 主修/雙主修/輔修/學程
- [x] 四年預排基於歷史開課數據
- [x] 課程評價含成績分佈圖，可連結至篩選功能
- [x] 結構化心得模板（參考 NTU Rating 六大欄位格式）
- [x] 徵文榜社群驅動機制
- [x] 課程評價動態牆（跨課程 Feed）
- [x] 時段格子視覺化搜尋 UI
- [ ] 3/19 中午前上傳簡報
- [ ] 3/20 上午準時線上報告
- [ ] 團隊成員分工確認（負責人欄位待填）
