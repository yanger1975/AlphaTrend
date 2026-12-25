# GitHub Actions 外部精準排程觸發指南（AlphaTrend）

> **適用倉庫**：`yanger1975/AlphaTrend`
> **適用工作流**：[`.github/workflows/daily_alphatrend_signals.yml`](../.github/workflows/daily_alphatrend_signals.yml)
> **建議排程**：台灣時間每日早上 **07:00**（`Asia/Taipei`，美股夏令 04:00 / 冬令 05:00 收盤後）

---

## 1. 為何採用外部排程觸發？

GitHub Actions 內建的 `schedule`（Cron）屬於 Best-effort 排程，尖峰時段常延遲 30 分鐘至數小時。本專案工作流已刻意**停用 `schedule`**，僅開放 `workflow_dispatch`，統一由 [cron-job.org](https://cron-job.org/) 呼叫 GitHub REST API 準時觸發，數秒內即可啟動 Runner。

---

## 2. GitHub 倉庫前置設定（Secrets 與 Pages）

### A. 設定 Repository Secrets
於 GitHub 倉庫頁面進入 **Settings ➔ Secrets and variables ➔ Actions ➔ New repository secret**，新增以下項目：

| Secret 名稱 | 必填 | 說明 |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | 必填 | Telegram BotFather 核發之 Bot Token |
| `TELEGRAM_CHAT_ID` | 必填 | 接收日報之個人或群組 Chat ID |
| `PAGES_URL` | 選填 | GitHub Pages 儀表板網址（例如 `https://yanger1975.github.io/AlphaTrend/`），有設定時會附於 Telegram 日報底部 |

### B. 啟用 GitHub Pages
1. 進入倉庫 **Settings ➔ Pages**。
2. **Build and deployment ➔ Source** 選擇 **GitHub Actions**。

---

## 3. 申請 GitHub Fine-grained Personal Access Token (PAT)

1. 登入 GitHub，點擊右上角頭像 ➔ **Settings ➔ Developer settings**。
2. 選擇 **Personal access tokens ➔ Fine-grained tokens ➔ Generate new token**。
3. 填寫設定：
   - **Token name**：`cronjob-alphatrend-scheduler`
   - **Repository access**：選擇 **Only select repositories** ➔ 勾選 `yanger1975/AlphaTrend`
   - **Permissions ➔ Repository permissions**：**Actions** 設為 **Read and write**
4. 點擊 **Generate token** 並妥善保管（以下代稱 `<YOUR_GITHUB_PAT>`）。

---

## 4. cron-job.org 設定步驟

1. 登入 [cron-job.org](https://cron-job.org/) 控制台，點擊 **CREATE CRONJOB**。
2. **Common Settings**：
   - **Title**：`AlphaTrend Daily Signal Scanner (07:00)`
   - **URL**：
     ```text
     https://api.github.com/repos/yanger1975/AlphaTrend/actions/workflows/daily_alphatrend_signals.yml/dispatches
     ```
   - **Execution schedule**：選擇 **User-defined**
     - **Timezone**：`Asia/Taipei (GMT+08:00)`
     - **Days of month**：Every day
     - **Days of week**：Monday ~ Friday（或全選每日執行；遇美股休市日若最新收盤日距今超過 5 日，日報會自動標註「資料可能過舊」）
     - **Hours**：`07`
     - **Minutes**：`00`
3. **Advanced Settings**：
   - **Request method**：`POST`
   - **Request headers**：
     | Key | Value |
     | :--- | :--- |
     | `Accept` | `application/vnd.github+json` |
     | `Authorization` | `Bearer <YOUR_GITHUB_PAT>` |
     | `X-GitHub-Api-Version` | `2022-11-28` |
     | `User-Agent` | `AlphaTrend-Cron-Scheduler` |
   - **Request body**：
     ```json
     {"ref": "main"}
     ```
     > 若僅想測試預覽（不推播 Telegram 也不部署 Pages），可改送：`{"ref": "main", "inputs": {"dry_run": true}}`。
4. 建議勾選 **Failure notifications**，點擊 **CREATE** 後可按 **Run now** 立即驗證。

---

## 5. 本機一鍵測試觸發指令

### PowerShell
```powershell
$token = "<YOUR_GITHUB_PAT>"
$headers = @{
    "Accept"               = "application/vnd.github+json"
    "Authorization"        = "Bearer $token"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"           = "AlphaTrend-Cron-Scheduler"
}
$body = '{"ref":"main"}'

Invoke-RestMethod -Uri "https://api.github.com/repos/yanger1975/AlphaTrend/actions/workflows/daily_alphatrend_signals.yml/dispatches" `
    -Method Post `
    -Headers $headers `
    -Body $body `
    -ContentType "application/json"
```

### Bash / Linux / macOS
```bash
curl -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer <YOUR_GITHUB_PAT>" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  -H "User-Agent: AlphaTrend-Cron-Scheduler" \
  https://api.github.com/repos/yanger1975/AlphaTrend/actions/workflows/daily_alphatrend_signals.yml/dispatches \
  -d '{"ref":"main"}'
```

> **預期結果**：回傳 HTTP `204 No Content`，即可於倉庫 **Actions** 頁面看到 `Daily AlphaTrend Signal Scanner & Pages` 立即開始執行。
> 若於美股開盤交易時段手動觸發，`yfinance` 可能回傳當日尚未收盤之即時報價，建議於美股收盤後（台灣時間 `06:00` 後）觸發；若遇長假休市導致最新收盤基準日距今超過 5 個日曆日，Telegram 日報與儀表板皆會醒目標註「資料可能過舊」。
