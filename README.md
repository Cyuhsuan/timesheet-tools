# timesheet-tools

報工時工具包（Claude Code plugin）：把自己的 git commits 轉成經過審核的工時紀錄，送到工時平台；時數依 Claude 工作階段的紀錄實測。
目前支援的平台：Redmine。

| Skill | 用途 |
| --- | --- |
| `timesheet` | 報工時：收集檢查範圍（Scope）內各 repo 的 git commits 與 Claude 工作階段 → 對應平台上的票 → 每天補滿 8 h → 草稿審核（含每張票的預計與已報工時）→ 確認後送出，並把還沒開始的票轉成開發中 |
| `redmine` | Redmine 平台附帶工具：查單、列出指派給我的單、留言、改狀態、單筆記工時、把單轉成規格草稿 |

## 安裝

```
/plugin marketplace add <this repo URL or local path>
/plugin install timesheet-tools@timesheet-tools
```

從舊版 `redmine-tools` 升級：先 `/plugin uninstall redmine-tools@redmine-tools`，再依上方重新安裝。

## 需求

- `curl`、`python3`、`git`
- Redmine 平台：`REDMINE_URL`、`REDMINE_API_KEY` 環境變數 — 設定方式見
  `skills/redmine/references/setup.md`。API key 是個人憑證，各自設定，不要放進 repo。

## 第一次使用

直接說「報工時」。沒有設定時會先跑 Setup：

1. 選平台（目前只有 Redmine）並驗證連線
2. 從站台的活動列表挑選「開發／Code Review／討論」各用哪個活動
3. 設定每日目標（預設 8 h）
4. 從站台的狀態列表挑選狀態變更用的兩個狀態：「還沒開始」與「開發中」（也可以選不轉狀態）
5. 建立檢查範圍：在 Herdr 內可「從 Herdr 匯入」目前 workspace 開著的 repo，或「把這個 repo 加入報工時檢查範圍」

之後可隨時說「設定報工時」重跑、「每日目標改 7.5」、「狀態變更設定」、「從 Herdr 匯入」、「移除 <repo>」。
匯入是一次性快照，之後 Herdr 的變化不會影響檢查範圍。

設定檔在 `$XDG_CONFIG_HOME/timesheet-tools/config.json`（預設 `~/.config/...`），只存平台、活動、
每日目標、狀態變更與檢查範圍，不存網址或 API key，也不進版控。

時數來自各 repo 內 Claude 工作階段的訊息時間（`~/.claude/projects`）：間隔超過 2 小時視為離開、不計入，
同時開多個工作階段只算一次；commit 只用來對應票與依改動行數拆分。當天有 commit 但找不到工作階段時
（不是用 Claude 做的，或紀錄已被清除）退回用 commit 間隔估算；有工作階段但沒有 commit 的日子列為未對應。
Claude Code 預設只保留約 30 天的工作階段紀錄，補報更早的日期會退回 commit 估算。

補分配依改動行數的 √ 比例分配，不是實測時間；工時表格式由腳本固定產出。

有預計工時的票，最多只分配到「預計 − 已報」：超出的時數（包含實測的部分）改分給同一天還有餘額的票，
都沒有餘額時當天就不補滿，並標 ⚠ 由你決定。沒填預計工時的票不設上限；你自己指定時數的列照你的數字，超過只標 ⚠。

工時表另有一張「票的工時與狀態」表，每張票一列：預計工時、平台上已報的工時、這次要報的、送出後的累計
（超過預計工時會標 ⚠）與狀態。票還在「還沒開始」的狀態、指派給自己、而且這次有報工時，狀態欄會顯示
「New → 開發處理中」，確認送出且該票的工時寫入成功後才轉；審核時說「#票號 不轉」可排除。指派給別人的票不會轉。

## 測試

```
python3 -m unittest discover -s tests
```
