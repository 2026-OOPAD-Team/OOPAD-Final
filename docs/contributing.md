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

- 在 view (`apps/<group>/views.py`) 寫商業邏輯。商業邏輯放 `domain/`，view 只做 ORM↔domain 轉換。
- `from domain.planner.timetable_planner import TimetablePlanner` 在 `domain/graduation/`。跨群只能 import `domain.core` 或 abstract。
- swallow exception。永遠讓錯誤可見。
