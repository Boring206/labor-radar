# 勞權雷達：開發與執行

以下指令在這個資料夾執行，Linux、macOS 或 WSL 都可以，需要先裝好 [uv](https://docs.astral.sh/uv/)。

## 執行

```bash
uv sync
wslport 8730 -n          # 選用：在 WSL 上先確認 port 是空的（結束碼 1 代表空）
uv run uvicorn labor_radar.web:app --port 8730
```

瀏覽器開 <http://127.0.0.1:8730>，按「載入範例（虛構的林小美）」再按「開始健檢」。

這樣啟動沒有 Gemini 金鑰，「讀取照片」按鈕會停用，其他功能都能用。要讀照片時，先在本機設定 `GEMINI_API_KEY` 環境變數再啟動。程式只從這個環境變數讀金鑰，不會印出來，也不會寫進檔案；金鑰不要放進這個資料夾，更不要提交到 Git：

```bash
export GEMINI_API_KEY=<你的金鑰>
uv run uvicorn labor_radar.web:app --port 8730
```

照片會傳到 Google 的 Gemini API。依 Gemini API 條款，免費額度送出的內容可能被拿去改進產品、由人工審閱，所以只用虛構照片示範；處理真實勞工的照片前，要改用付費額度（出處見 `labor_radar/rules/sources.md`「Gemini API 的資料使用」）。

設定 `LABOR_RADAR_LINE_OA=<LINE 官方帳號網址>` 時，頁面會顯示加入官方帳號的按鈕；沒設定就不顯示。

示範照片是 `samples/schedule_lin_xiaomei.jpg`。要換模型，加上 `GEMINI_MODEL=<模型名稱>`，預設是 `gemini-3.5-flash-lite`（2026-12-01 起 Google 把 `gemini-2.5-flash` 自動導向這個模型，所以直接寫實際回答的模型）。

## 匿名試用統計

伺服器版會記錄健檢次數和結果頁「看得懂嗎」的回饋選項次數，頁尾顯示累計次數。只存計數，不存班表、姓名、金額、自由文字、IP 或單筆事件的時間。要在重啟後保留，設定 `LABOR_RADAR_STATS_FILE=<檔案路徑>`；沒設定只放在記憶體。`GET /api/stats` 讀目前的數字。

## 線上試用版（靜態網站）

```bash
uv run python tools/build_static.py <輸出資料夾> [--base <檔案所在的網址>] [--stats-url <Apps Script 網址>] [--line-oa <LINE 官方帳號網址>]
```

產生不需要伺服器的網站：規則引擎在瀏覽器的 Web Worker 裡用 Pyodide 執行，班表和薪資不會離開使用者的裝置。照片讀取和 AI 助理在這個版本關閉；匿名試用統計預設關閉，傳入 `--stats-url` 時開啟（只送事件計數，班表和薪資仍不離開裝置）。`--line-oa` 會將 LINE 官方帳號網址寫入 `meta.json`（沒傳則為 `null`），上傳照片的區塊也會改成教使用者把照片傳到官方帳號。`--base` 只改 `index.html` 裡樣式和程式的位址：不傳時從網站根目錄載入，放在子路徑（例如 GitHub Pages）時傳 `.`，檔案放在 CDN 時傳那個網址。建置前，腳本會在不能載入 fastapi 和 httpx 的乾淨直譯器裡，用打包後的引擎跑兩個範例，答案和伺服器不同就停止。輸出資料夾會先整個清空，所以不要直接指到有其他檔案的地方。

目前的線上試用版在 GitHub Pages：<https://boring206.github.io/labor-radar/>，內容就是這個 repo 的 `gh-pages` 分支，`BUILD.txt` 記著它是從哪個提交建的。更新步驟：

1. 用 `--base .` 建到別的資料夾，`--stats-url` 和 `--line-oa` 沿用 `gh-pages` 分支 `api/meta.json` 裡的值。
2. 複製進 `gh-pages` 分支，保留 `.nojekyll`，把來源提交寫進 `BUILD.txt`，提交後推送。約一分鐘後生效。
3. 用下面第 7 步的檢查程式對線上網址跑一次。

舊網址 <https://boring206-labor-radar.static.hf.space/> 還留著，給已經拿到舊連結的人用，2026-12-23 更新到和上面同一版。用中華電信的 DNS 打不開（2026-12-23 測過），所以 LINE 機器人的回覆和圖文選單都改連到 GitHub Pages。建好的檔案放在 `site` 分支，由 jsDelivr 提供；Hugging Face 靜態 Space `Boring206/labor-radar` 只放一個 `index.html`。`site` 分支的 `BUILD.txt` 記著它是從哪個提交建的。更新步驟：

1. 建到別的資料夾，複製進 `site` 分支後提交、推送。
2. 加上 `--base https://cdn.jsdelivr.net/gh/Boring206/labor-radar@<site 分支的提交>` 再建一次，只把 `index.html` 上傳到 Space。
3. 用下面第 7 步的檢查程式對線上網址跑一次。

**合併到 `main` 不會更新線上試用版和 LINE 機器人**，兩個網址和機器人都要另外部署。

部署匿名試用統計的 Google Apps Script：
1. 到 `script.google.com` 建立新專案，貼上 `tools/static/stats.gs` 的內容。
2. 選擇 Deploy > New deployment > Web app（部署 → 新增部署作業 → 網頁應用程式），Execute as: Me（執行身分：我），Who has access: Anyone（存取權：所有人）。
3. 複製產生的 `/exec` 網址，建置時透過 `--stats-url` 傳入。`stats.gs` 不會被複製到靜態網站輸出資料夾中。

## LINE 官方帳號機器人

讓勞工在 LINE 官方帳號直接拍班表、打卡紀錄或薪資單，由 Google Apps Script 轉交 Gemini 辨識後回覆連結，點開就會把辨識結果帶入線上試用版表單（`#line=` 片段）。在同一個分頁再開一個連結，表單上原有的公司都還在。辨識是 Apps Script 把照片交給 Gemini 完成，解析與計算在瀏覽器進行。本工具不保存照片和讀到的內容，讀到的內容只在回覆的連結裡；Google 會依 Gemini API 條款短期留存紀錄。

| 收到 | 機器人回覆 |
|---|---|
| 照片，讀到班次 | 班次筆數、時薪，和帶入表單的連結 |
| 照片，沒有每天的時間（多半是薪資單） | 先帶入時薪，請勞工補上每次上班的日期和時間 |
| 照片，讀不出來 | 請重拍，附網頁連結 |
| Gemini 出錯，或 40 秒內沒有回來 | 說是服務忙線、不是照片的問題，請過幾分鐘再傳。LINE 的回覆代碼約一分鐘就失效，所以不等到底 |
| 照片，班次多到連結放不下 | 請分成一週或半個月再拍 |
| 文字，有「隱私」 | 照片交給誰、讀出哪些資料、保存多久 |
| 其他文字 | 用法說明 |
| 貼圖、語音、影片、檔案、位置 | 一對一時說明只看得懂照片；群組裡不回 |


1. 產生部署用腳本（會自動填入與照片上傳相同的 `PROMPT`、`RESPONSE_SCHEMA`、`DEFAULT_MODEL` 與試用版網址）：
   ```bash
   uv run --no-sync python tools/build_line_bot.py <輸出檔案.gs> --site <線上試用版網址>
   ```
2. 到 `script.google.com` 建立新專案，貼上產生出來的 `.gs` 內容。
3. 到「專案設定 → 指令碼屬性」新增以下屬性（不要把任何真實金鑰或 Token 寫進程式碼或提交到 Git）：
   - `LINE_TOKEN`：LINE Messaging API 的 Channel access token。
   - `GEMINI_API_KEY`：Google Gemini API 金鑰。
   - `WEBHOOK_KEY`：自訂的隨機密鑰字串（用於驗證 Webhook 來源）。
   - `GEMINI_MODEL`（選填）：覆寫預設模型。
4. 選擇 Deploy > New deployment > Web app（部署 → 新增部署作業 → 網頁應用程式），Execute as: Me（執行身分：我），Who has access: Anyone（存取權：所有人），複製產生的 `/exec` 網址。
5. 到 LINE Developers Console 的 Messaging API 設定，將 Webhook URL 設為 `<exec 網址>?k=<WEBHOOK_KEY>`，並開啟「Use webhook」。按 Verify 會顯示 302 錯誤：Apps Script 處理完請求後會轉址，`doPost` 照常執行，可以在專案的「執行項目」看到這次呼叫。
6. 到 LINE Official Account Manager（官方帳號管理後台）的「回應設定」，關閉「自動回應訊息」（Auto-reply）和「聊天」。「聊天」開著時，勞工傳來的照片會留在後台，團隊成員都看得到，和機器人說的「不會保存照片」不符。
7. 線上試用版更新後，用同一支檢查程式確認 LINE 連結能帶入表單（會擋掉使用統計，不算進健檢次數）：
   ```bash
   uv run --with playwright python tools/check_line_link.py --chrome <chromium 路徑> --url <線上試用版網址>
   ```
8. 機器人改版後，重新產生 `.gs`、貼上存檔，再到「部署 → 管理部署作業 → 編輯」選「建立新版本」，網址不會變。部署後傳一張 `samples/schedule_lin_xiaomei.jpg` 給官方帳號，確認回覆的連結打得開、班次有帶入表單。
9. 加入好友的歡迎訊息和圖文選單設在 LINE Official Account Manager，不在這個 repo。隱私說法改了，要一起改歡迎訊息；試用版網址改了，要一起改圖文選單的「線上健檢」和「跨年範例」（`?sample=new-year`）兩格。

## 測試與範例

```bash
uv run pytest -q
uv run python -m labor_radar samples/lin_xiaomei.json          # Markdown 報告
uv run python -m labor_radar samples/lin_xiaomei.json --json   # 完整 JSON
uv run python -m labor_radar samples/lin_xiaomei.json --lang vi
uv run python -m labor_radar samples/lin_xiaomei_new_year.json # 跨年範例
```

已錄好的輸出在 `samples/lin_xiaomei.output.md`、`samples/lin_xiaomei.output.json`、`samples/lin_xiaomei_new_year.output.md`，測試紀錄在 `samples/pytest_output.txt`（`uv run pytest -v --no-header -p no:cacheprovider` 產生）。Gemini 讀示範照片的實際結果在 `samples/schedule_lin_xiaomei.extracted.json`。

## 程式結構

| 檔案 | 負責 |
|---|---|
| `labor_radar/__main__.py` | 命令列入口：讀一個 JSON 檔，印出報告 |
| `labor_radar/model.py` | 一位勞工的資料：班次、工作條件、薪資單 |
| `labor_radar/intake.py` | 唯一的輸入邊界。表單、JSON 檔或 AI 讀出的資料都在這裡驗證，轉成 `WorkRecord` |
| `labor_radar/draft.py` | Gemini 轉錄提示詞、JSON Schema 與草稿解析器（不含 HTTP 相依，供伺服器與線上試用版共用） |
| `labor_radar/extraction.py` | Gemini 視覺模型。只轉錄，輸出受 JSON Schema 約束，結果填回表單讓使用者確認 |
| `labor_radar/rules/law.py` | 法條引用：全國法規資料庫連結、條文原文、版本日期；最低工資的公告來源 |
| `labor_radar/rules/minimum_wage.py` | 最低工資年度表，含 `pending_approval` 狀態 |
| `labor_radar/rules/holidays.py` | 國定假日表（紀念日及節日實施條例，實際日期） |
| `labor_radar/rules/ledger.py` | 日帳：前後相接的兩筆班次併成一個班、班次歸日、7 日週期（起算日由 engine 指定）、休息日推定、平日每小時工資額 |
| `labor_radar/rules/core.py` | 規則、結果、適用性閘門的資料形狀 |
| `labor_radar/rules/registry.py` | 規則表：每條規則一個檢查函式和一筆 `Rule` |
| `labor_radar/rules/sources.md` | 法條原文與行政解釋引文，由 `tools/fetch_sources.py` 產生，不要直接改 |
| `labor_radar/engine.py` | 跑全部規則、套閘門、和薪資單結算。勞工不知道 7 日週期起算日時，7 種起算日各跑一次，採用金額最低的一種。薪資單付得比應領多時，先抵掉多出的部分，才算「可能短少」 |
| `labor_radar/fmt.py` | 金額、日期、時數的寫法 |
| `labor_radar/report.py`、`paperwork.py`、`referrals.py` | 輸出：說明、算式、證據清單、調解申請書草稿、轉介 |
| `labor_radar/i18n/*.json` | 介面字串。`zh-TW` 是基準，`vi`、`id`、`th` 是機器翻譯草稿 |
| `labor_radar/web.py`、`static/` | FastAPI 與前端 |
| `static/jobs.js` | 同時在幾家公司上班時，每家公司各存一筆表單內容，並決定照片要放進哪一家。有一邊沒寫公司名時，兩邊都有班次、約定薪資又不同，或同一天有別的時間的班，就另開一家。「加一家公司」帶過來的日期只是猜的：還沒填班次和實領薪資就放照片時，改用照片上的日期；後來填的班不在裡面時，改用那些班的日期；工人自己改過日期就照他的檢查。剛按「加一家公司」時，同名但約定薪資或時間對不上的照片放進新開的那一家；沒按時先放進同名那一家，並給「這是另一家公司」的按鈕。同名的有好幾家時，先放進約定薪資和時間都對得上的那一家，都對不上才照前面的規則。有好幾家、照片又沒印公司名時，先放在畫面上那一家，工人按一下就能改放到別家；照片上的班次有一家全都有了，就當作同一張照片。按「載入範例」時，空白的或從範例改出來的公司直接換掉；工人自己填的留著，範例另開一家。同一家日期不重疊的薪資單會加起來，只共用交界那一天（例如都印 15 日）時也一樣；日期不完整、看不出是不是同一個月時，請工人自己確認。領時薪時，日期裡沒有任何班次的薪資單不送去檢查，補上班次就會算進去；領月薪時，不送的是日期完全不在表單期間裡的那幾張。兩張共用的交界那一天，算給還有別天有班（領月薪時是還有別天在表單期間裡）的那一張，另一張不送；兩張都只有那一天時，兩張都送。沒送的都在金額旁邊寫出是哪一張。有班、但沒有薪資單的日期，先當作還沒付，並在金額旁邊寫出是哪一段，領月薪時也一樣。薪水涵蓋的日期裡有連續 7 天以上沒填班時，也寫出是哪一段，因為那段時間的錢會被當成其他班的。工人把表單的期間改到和每一張薪資單都不重疊時（例如年份讀錯），應發金額就當成表單上這段期間的錢，並寫出薪資單上原本的日期。引擎的一筆紀錄只有一個雇主，所以在輸入這一側分開 |
| `labor_radar/agent/`、`static/agent.js` | AI 助理（代理人），見下方「AI 助理」 |
| `labor_radar/stats.py` | 匿名試用統計，見上方「匿名試用統計」 |
| `labor_radar/data/local_offices.json` | 22 縣市勞工局的電話與網址，每列附官方來源 |
| `tools/build_static.py` | 線上試用版的建置腳本 |
| `tools/static/` | 線上試用版專用：`browser-api.js` 在瀏覽器裡回答 `/api/*`，`engine-worker.js` 在 Web Worker 裡載入 Pyodide，`engine_entry.py` 呼叫引擎，`stats.gs` 是統計用 Apps Script |
| `tools/build_line_bot.py`、`tools/line/line_bot.template.gs` | 產生 LINE 官方帳號機器人的 Apps Script |
| `tools/fetch_sources.py`、`tools/sources_extra.md` | 產生 `sources.md`：法條從全國法規資料庫抓，行政解釋、表單出處和引擎的計算慣例寫在 `sources_extra.md` |
| `tools/oracle.py`、`tools/oracle_diff.py` | 第二套獨立算法和比對，見「用第二套算法核對」 |
| `tools/agent_smoke.py`、`tools/agent_ui_shot.py` | 用真的 Gemini 跑 AI 助理，產生對話紀錄和截圖 |
| `tools/form_report_shot.py` | 重拍 README 的報告截圖，不用金鑰 |
| `tools/make_demo_schedule.py` | 畫示範用的虛構班表照片，字型用 `DEMO_FONT` 指定 |

瀏覽器檢查。都要加 `--chrome <chromium 路徑>`，用 `uv run --with playwright python tools/<檔名>` 執行：

| 檔案 | 檢查什麼 | 要先啟動網頁嗎 |
|---|---|---|
| `check_form_flow.py` | 表單填錯、漏填、連按和斷線，資料改了之後舊金額要收掉，以及兩家公司分開算。`--only two` 只跑兩家公司，對靜態版也能用 | 要，預設連 8742 |
| `check_layout.py` | 頁首、公告列、分頁和內容左右對齊，含 AI 助理分頁，所以啟動時要有金鑰 | 要，預設連 8741 |
| `check_readable.py` | 工人看得到的字：不管手機是哪一種語言，金額的千位都用逗號，最大的那個金額沒有被切到，印在紙上也看得到；日期可以連打 8 個數字 | 要，預設連 8741 |
| `check_law_links.py` | 說明裡每個條號都有連結，法條標籤點開有原文 | 不用 |
| `check_share.py` | LINE 分享鈕、官方帳號按鈕、`?sample=` 連結 | 不用 |
| `check_line_link.py` | LINE 機器人的連結能帶入表單，同一個分頁連開幾個連結時每家公司都還在；加 `--url` 可檢查線上版 | 不用 |
| `check_static_stats.py` | 線上試用版只送計數，不送其他東西 | 不用 |
| `check_static_load.py` | 線上試用版下載到一半斷線，或開頁時漏掉一個檔案：要自動再抓或說出來，再按一次會重新下載 | 不用，但要連網，Python 從 CDN 下載 |

## 每年要更新的資料

1. 最低工資：勞動部公告新數額後，在 `minimum_wage.py` 的 `TABLE` 加一列。只有提案、還沒公告的，狀態填 `PENDING_APPROVAL`，結果只會顯示「如果核定」的差額，不算進短少金額。
2. 國定假日：依人事行政總處的辦公日曆表確認農曆節日的國曆日期，加進 `holidays.py`，並延長 `COVERED`。只用實際日期，公務員的補假和調整放假不適用勞工。
3. 法條：執行 `uv run python tools/fetch_sources.py` 重新抓取原文，用 `git diff` 檢查條文有沒有變。

## 新增一條規則

1. 在 `rules/law.py` 加上引用。執行 `uv run python tools/fetch_sources.py`，讓原文進到 `sources.md`。條文沒寫明、由程式決定的算法，寫進 `tools/sources_extra.md` 的「引擎的計算慣例」。
2. 在 `rules/registry.py` 寫檢查函式，回傳 `Finding`；有金額的寫成 `Calc`，算式會原樣顯示給使用者。
3. 在 `RULES` 加一筆 `Rule`：引用、生效日、適用性閘門、證據項目、是否涉及金額。
4. 在 `i18n/zh-TW.json` 加 `rule.<id>.title` 和每個 `rule.<id>.<variant>` 說明，其他三種語言一起補；沒補的會顯示中文。
5. 在 `paperwork.py` 的 `STORY` 加上寫進調解申請書的句子。
6. 在 `tests/test_rules.py` 寫行為測試，預期金額要從條文手算，不能從程式跑出來再抄。
7. 在 `tools/oracle.py` 照條文另外寫一次，跑 `tools/oracle_diff.py`。
8. 更新 README 的「檢查的 11 項規定」表。

`tests/test_engine.py` 會檢查每條規則都有標題、每個引用的法條都在 `sources.md` 裡有原文。

## 改功能時，文件一起改

程式和文件放在同一個 PR。`tests/test_docs.py` 會檢查左邊標「測試會擋」的項目；其他的要自己看。

| 改了什麼 | 要一起更新 | 誰檢查 |
|---|---|---|
| 規則、引用的條文 | README 的規定表、`tools/sources_extra.md`、`sources.md` | 規定表：測試會擋 |
| 金額或報告文字 | `samples/*.output.*` 重新產生；README 的範例金額 | 測試會擋 |
| 測試數 | README 的測試數、`samples/pytest_output.txt` | 測試會擋 |
| 新增或刪除程式檔、環境變數、建置參數 | 這份文件的「程式結構」和對應段落 | 測試會擋 |
| AI 助理的工具、階段、禁用語、模型 | 這份文件的「AI 助理」 | 表格、禁用語、模型名稱：測試會擋 |
| 報告畫面 | `tools/form_report_shot.py` 重拍 | 自己看 |
| AI 助理的畫面或對話 | `tools/agent_ui_shot.py`、`tools/agent_smoke.py` 重跑 | 自己看 |
| LINE 機器人的回覆 | 這份文件的回覆表、LINE 後台的歡迎訊息 | 自己看 |
| 線上試用版 | 重新部署；README 的網址和功能說明 | 自己看 |

## 憑證問題

全國法規資料庫的憑證缺少 Subject Key Identifier，Python 3.13 起的嚴格驗證會拒絕。`tools/fetch_sources.py` 只關掉 `VERIFY_X509_STRICT`，憑證鏈和主機名稱仍照常驗證。

## AI 助理

網頁有兩種模式。「表單」模式要使用者自己填法律問題。「AI 助理」模式讓使用者用對話和照片交代工作情況，由助理整理成資料表。

金鑰只從環境變數 `GEMINI_API_KEY` 讀取，模型由 `GEMINI_MODEL` 指定，預設 `gemini-3.5-flash-lite`。沒有金鑰時 `/api/meta` 的 `agent` 為 `false`，`/api/agent/turn` 回 503，AI 助理分頁無法使用，表單模式不受影響。

實機驗證用兩支腳本，都需要金鑰，合計大約 20 次 Gemini 呼叫：

```bash
uv run python tools/agent_smoke.py   # 腳本化工人對話，輸出 samples/agent_demo.transcript.md
uv run --with playwright python tools/agent_ui_shot.py --chrome <chrome 路徑>   # 需先啟動網頁，輸出截圖
```

### 設計原則

AI 不判斷合法與否，也不計算金額。規則引擎判斷，護欄檢查 AI 寫出的數字、日期和條號，擋不到的寫法見「已知限制」。`extraction.py` 只轉錄照片，`intake.parse_record` 是資料進入引擎的唯一入口，代理人沿用這兩條界線。

### 代理人模組（`labor_radar/agent/`）

| 模組 | 負責 |
| --- | --- |
| `case.py` | `Case`：草稿、每個欄位的來源與原話、已回答題目、是否確認、是否已產生報告（`reported`）、對話紀錄。`Provenance.employer` 是那份資料寫的公司名，`Provenance.slips` 是應發金額由哪幾張薪資單加起來的，`Turn.left_out` 標記沒存進來、已經問過工人的訊息。欄位登錄表 `FIELDS` 同時管驗證、預設值、假設標記和自由文字標記。`materialize` 補預設值產出完整 RecordIn，`gaps` 列出缺少的必要資料或 intake 拒絕的原因。 |
| `questions.py` | `QUESTIONS` 登錄表與敏感度分析。`phase(case)` 由資料推導階段，不存放。`Tap` 是工人點選的題目與選項。 |
| `tools.py` | `TOOLS` 登錄表、`ALLOWED` 階段政策、`call` 分派。模型只能經由這裡改變案件。`apply_tap` 存工人點選的答案，`report_for` 由目前的事實算出模型可以引用的報告。 |
| `guard.py` | 檢查模型回覆的數字與用語。 |
| `llm.py` | `LLM` 協定、`GeminiLLM`（REST）、`ScriptedLLM`（測試用）。 |
| `loop.py` | `run_turn`：依階段給工具、執行工具呼叫、記錄軌跡、交給護欄。 |

網頁介面在 `labor_radar/static/agent.js`，報告畫面與表單模式共用 `app.js` 的 `renderResult`。

### 階段與工具政策

階段由案件推導：必要資料不齊（時薪或月薪、計薪方式、至少一筆班次）或 intake 拒絕草稿為 `gather`；還有會改變結果且未回答的題目為 `clarify`；其餘未確認為 `confirm`；`confirmed` 為真為 `report`。`confirmed` 只由 `POST /api/agent/confirm` 設定，而且只在 `confirm` 階段接受。任何工具改變了事實，`confirmed` 與 `reported` 一併清除。

`report` 階段只代表工人確認了資料，不代表已經有報告。`run_check` 把 `reported` 設為真。報告本身不放在案件裡，也不從客戶端收：每次需要時，`tools.report_for` 用目前的事實重跑引擎，只在 `report` 階段而且 `reported` 為真時回傳。系統提示、護欄、`draft_mediation` 與介面的報告畫面都用這份重算的報告。

| 工具 | gather | clarify | confirm | report |
| --- | --- | --- | --- | --- |
| `read_document`（僅限本則訊息附檔時） | 可 | 可 | 可 | 可 |
| `set_facts` | 可 | 可 | 可 | 可 |
| `next_questions` | 可 | 可 | 可 | 不可 |
| `run_check` | 不可 | 不可 | 不可 | 可 |
| `explain_rule` | 不可 | 不可 | 不可 | 可 |
| `draft_mediation`（需先有找到項目的 `run_check`） | 不可 | 不可 | 不可 | 可 |
| `find_help` | 不可 | 不可 | 不可 | 可 |

每一步送給模型的工具清單依階段過濾，`call` 對清單以外的呼叫也回 error。附檔時，程式在問模型之前先執行 `read_document`，把結果附在工人的訊息後面（實測強制 Gemini 呼叫指定的單一工具，常會等很久沒有回應）。每個回合的第一步都強制呼叫某個工具（Gemini `mode: ANY`），因為 AUTO 模式下實測會出現只說「已記下」卻沒呼叫 `set_facts` 的回覆。

`set_facts` 的規則：路徑須在登錄表內，列舉值須是模型 enum 的值（Gemini 曾送出 `"weekly shifts"`，會被拒並列出允許的值）。每筆事實的 `quote` 須逐字出現在工人這一則打的字裡（忽略空白與全形差異）；更早的訊息和點選產生的那一行都不算。工資、每月工時、應發金額這類數字，引文裡必須有那個數字（`2萬8`、`兩萬八`、`28.000` 都算 28000）。班次依 intake 的語意處理，下班時間早於上班時間表示跨夜。工人說不知道時值設為 `unknown`，題目仍算已回答，不再追問。

上限：一個案件最多 200 筆班次（`MAX_SHIFTS`），`Case` 驗證、`set_facts` 與 `read_document` 都檢查加入後的總數，超過就整批不存並說明原因。一個薪資期間最多一個月左右，200 筆已經夠放好幾期；`phase()` 對每個未答題目的每個選項重跑引擎，200 筆時未命中快取約 1 秒。日期只接受 2000-01-01 到 2100-12-31（`intake.EARLIEST`、`LATEST`），表單也一樣。

照片（`read_document`）：一起出現的值成組處理，計薪方式和工資一組，應發金額和它的薪資期間一組。每個值先過登錄表驗證，有一個不合法就整組不存，列在結果的 `rejected`。工人說過其中任何一個而照片不同時，整組保留工人的值，照片的值列在 `conflicts`。日期不合理的單筆班次列在 `rejected`，其餘照存。

一個對話只算一家公司，因為案件只有一份工資（時薪或月薪），每一筆班次都用它算。程式比的是已存的班次和薪資單從哪一份資料來：`Provenance.employer` 記著那張照片或那則訊息寫的公司名，沒寫就是空的。紀錄上的公司名不拿來比，它可能是工人先說的、和班次無關，也可能剛被改掉。

這一回合的資料和回合開始時的案件（`Ctx.start`）比，分幾次呼叫、順序怎麼排都一樣。下面兩種情形整回合退回原樣：

- 公司名和已存的班次、薪資單明顯是另一家。兩樣都還沒有時，工資算是紀錄上那家公司的。
- 案件已經有班次，而且三項裡有兩項：不確定是同一家（例如只有一邊寫公司名）、多了班次或薪資單、工資不同。

退回時，`ask_worker` 請模型問工人是不是同一家，`run_turn` 在回覆最後加一句固定文字（`agent.left_out.photo`、`agent.left_out.typed`），寫出沒有存進來和接下來怎麼做。固定文字不寫店名，因為店名裡的數字會被護欄擋下。

照樣存的情形：

- 照片寫的是已存過的公司名：存。工資不同時，再問哪個工資對。
- 打字只說工資，或只說薪資單金額，沒說店名：當成這一家的更正。訊息自己說是另一份工作（`ANOTHER_JOB` 的說法，或模型標了 `another_job`），或「是不是同一家」還沒回答時，不存、先問。
- 一次 `set_facts` 給了兩個店名或兩種時薪：整次退回，請模型只送第一份。
- 更正之後：已經有班次時，回覆最後寫出原有幾個班次改用多少錢算（`agent.wage_changed`）。
- 兩張照片都沒寫公司名，工資也沒有不同：存，再問是不是同一家。
- 案件只有公司名，或只有沒說是哪一家的工資、薪資單金額，這時傳來的照片：存，再問照片是不是那一份工作的。

工人說「是同一家」，要在回覆問過之後才算，所以第一次提到另一份工作的那句話不能拿來當依據。回答不只一次時看最後一次，「不，是同一家」算同一家。沒存進來的那則訊息記著 `Turn.left_out`，之後兩則訊息都可以回答，因為有人先回答，下一則才重附照片。整則就是 `agent.same_employer` 那句時，程式直接認；其他說法由模型放進 `same_employer_quote`，程式確認是工人打的字，並擋下「不是同一家」這類否定，意思由模型判斷。介面代工人送出的「已附上：檔名」和「我確認資料沒問題了」不能摘引文。

比對公司名時只留文字和數字，「臺」當成「台」。一個名稱包含另一個（小明商行、小明商行信義店）可能是同一家，但要和每一個來源都說得通：存過信義店和小明商行之後，大安店還是另一家。

應發金額：薪資單每張都記住，日期不重疊，或只有交界那一天重複（例如 1–15 日和 15–31 日），就加總，其他重疊用新的那張；看不出是不是不同月份時不加，問工人並請他打總額。領時薪時，日期裡沒有任何班次的薪資單不算進已付，工具結果的 `payslips_not_counted` 會寫是哪一張（日期和金額），讓助理告訴工人並問那段時間的班表；補上班次就會算進去。兩張共用的交界那一天有班時，算給還有別天有班的那一張；兩張都只有那一天有班時，兩張都算。沒有 `gross_pay` 的薪資單不送進引擎。`self_reported` 沒有明說時，金額來自工人的對話就算自己記錄，來自照片就算薪資單。

`tools.call` 會攔住工具處理過程拋出的任何例外，回給模型一個錯誤，回合照常進行。

### 點選的答案

題目卡上的選項送出 `{"tap": {"question": <題目 id>, "option": <選項值>}}`，不送文字，也不帶已選的檔案。伺服器先驗證題目與選項，再直接存成工人的答案（來源 `user`，原話是選項文字），不經過模型。對話紀錄記下「題目 → 選項」並標 `tapped`，模型看得到，但不能從那一行摘引文。

### 選題

對每個尚未回答、值為 `unknown` 的題目，把每個選項代進草稿，重跑規則引擎。若各選項的發現集合（規則、判定、變體）或估計金額（短少金額、可能再加的金額）不同，這題就是決定性的。排序依金額差，再依判定改變的規則數。最多回傳 3 題，畫面一次只問第一題，並說明答案不同會改變哪些規則。「金額最多差多少」只顯示在題目卡上，不送給模型。不影響結果的題目列在 `not_asked`，介面顯示為「不影響結果、所以沒問的題目」。

關係、特別工時、責任制三題各自會讓規則只能回 `needs_human`，單獨代入會互相遮住。所以每題另在「其他未回答的三題都取使其適用的答案」的背景下再測一次。家庭看護或幫傭不列為問題：預設為否，在資料表標示為「假設」，工人的描述指向看護或幫傭時由助理用 `set_facts` 更正。

### 護欄

`guard.check(text, case, report, extra, lang)` 回傳問題清單。`report` 是 `report_for` 的結果，沒有報告時為 `None`。`lang` 是回覆的語言，決定 `7/10` 能不能讀成 10 月 7 日。

- 數字：全形數字轉半形，去千分位。數字後面接 萬、千、百、k、nghìn、ngàn、triệu、ribu、juta、พัน、หมื่น 等單位時，照實際數值比對：`2萬5千` 是 25000，`1.9萬` 是 19000，中文單位後緊接的一位數算下一個單位（`2萬5` 是 25000）。中文數字在這些情況會讀：一百以上、後面接 元 或 塊、`第…條`；`一個`、`兩題`、`十分` 這類詞不讀。`1.856` 讀成 1856 或 1.856。日期（`10/07`、`2026-10-07`、`10月7日`、`7 tháng 10`、`7 Oktober`、`7 ต.ค.`）比對月日，只講月或日（`10 月`、`17 日`）時比對資料裡有沒有那個月或那一天。時間比對 `HH:MM`，`11 點` 可以是 11:00 或 23:00，`晚上 11 點` 只能是 23:00，`17 giờ`、`17.00` 也讀成時間。一個寫法有兩種讀法時，其中一種在依據裡就通過。條項號比對條項號，寫法包括 `第 24 條`、`第二十四條`、`第 84 條之 1`（同 `第 84-1 條`）、`第 1 項`、沒有「第」的 `勞基法 24 條`，以及 `Điều 32`、`Pasal 32`、`มาตรา 32`、`khoản 2`、`ayat (2)`、`วรรค 2`；條號不會變成一般數字的依據。其餘比對數值。
- 依據：案件資料（姓名、地址、電話、城市這些自由文字除外，照片讀到的名字可能含任何數字）、工人打過的字、報告，以及本回合工具產生的文字（題目資料、法條原文、調解草稿、轉介資料）。法條用中文數字寫，所以 `explain_rule` 另外提供一份換成阿拉伯數字的條文當依據（`三分之一` 是 1/3）。由事實推導的工具文字（題目資料、調解草稿）記著它依據的事實，同一回合裡事實一改就不再算。`next_questions` 的「金額最多差多少」只給介面的題目卡用，不算依據。助理自己先前的回覆不算依據。
- 免檢的只有行首的清單編號 1 至 5（`1.`、`1)`、`1、`、`(1)`），後面緊接數字時是小數，不算編號。
- 沒有報告時，回覆裡的金額（數字前後有 元、塊、NT$、NTD、TWD 等）只能來自案件資料或工人打過的字。
- 沒有報告時，禁用判斷合法性的用語。比對前先做 NFKC、拿掉所有空白與零寬字元、把幾個簡體字轉成繁體，所以 `違　法`、`违法` 也會被攔。清單是 `LEGALITY_TERMS` 這張表，依結論種類分組：判定（違法、非法、不合法、違反、違規、違背、犯法、觸法、不合規、不符合規定、不符規定）、欠款（少給、少付、少拿、短少、積欠、欠你、欠了你、被欠、欠薪、欠款）、請求（應補、可以請求、可請求、有權請求、有權要求、討回、追討、拿回、要回）、法定義務（依法應、沒有依法、未依法）。「要回」後面接答、覆、應、去、家、頭時不算。確認了資料但還沒跑 `run_check` 時一樣禁用。
- 不通過時，把問題送回模型請它重寫一次（此時禁止呼叫工具）。給模型的說明會指出是哪個數字或字眼。重寫仍不通過就改用固定文字：`gather` 與 `confirm` 用 i18n 的固定句，`clarify` 用排名第一的題目與選項，`report` 先跑 `run_check`（若還沒跑），再用報告摘要加免責聲明。模型呼叫失敗或步驟數達上限也走固定文字；這一輪在那之前存好的事實會留著，不用重說。

給模型看的報告每條規則最多列 3 筆、每筆最多 10 個日期，其餘只在 `not_listed` 記筆數，因為引擎每天一筆，長的紀錄會塞滿每一步的系統提示。介面的完整報告不受影響。

### 軌跡

`TurnResult.trace` 記錄每個工具呼叫（工具、參數摘要、成功或失敗、被拒絕的值與原因）、護欄事件、模型錯誤與步驟上限。軌跡不含照片內容與金鑰。介面在「代理人做了什麼」顯示。

工人看得到軌跡，所以護欄事件對外只有 `kind`、`action`（`rewritten` 或 `fallback`）和問題種類 `problems`（`number`、`amount`、`term`、`empty`），介面用 `agent.trace.problem.*` 的固定說明顯示，不含被攔下的原文、數字或字眼。完整內容放在事件的 `detail`，只有 `run_turn(..., debug=True)` 會保留；網頁從不打開，`tools/agent_smoke.py` 打開它來寫開發用的對話紀錄。

### 已知限制

- 用語檢查只認繁體中文。非中文的回覆只做數字檢查，不做用語檢查。一百以下、又不是金額或條號的中文數字（「三十分鐘」）不檢查，泰文數字詞（「สามหมื่น」）也不讀。
- 數字檢查比對的是「有沒有出現過」，不比對單位或上下文。小的數字（1、2）容易剛好出現在別處。
- 判斷用語是一張清單，不是理解語意。換個說法（例如「老闆該再付你」）仍可能通過。表裡的詞也可能誤攔無害的句子，代價是多一次重寫。
- 護欄管不到「已記下」這類動作宣稱。模型仍可能說記下了某件事而沒有存。資料表會顯示實際存了什麼，確認前由工人核對。
- 模型可能把工人的話對應到錯的選項。`set_facts` 的說明逐項寫出選項原文，結果回傳 `stored_as` 讓模型核對，資料表同時顯示來源與原話，但最後仍由工人確認。
- 選題是一次改一題的敏感度分析，加上上述的乾淨背景。不窮舉所有答案組合，所以「不影響結果」是針對這兩種背景的結論。
- `Case` 由客戶端持有並送回，沒有簽章。伺服器只驗證格式，不能防止使用者竄改自己的案件，確認閘門防的是模型，不是使用者。使用者也能自己把 `reported` 設為真，但模型能引用的報告仍由伺服器從事實重算。
- 兩份工作都用打字、都沒說店名、沒說是另一份工作、工資也一樣時，程式分不出來，班次會加在一起。
- 工人只打另一份工作的工資，沒說店名，也沒說是另一份工作，模型又沒標 `another_job` 時，程式會當成更正。回覆最後會寫原有的班次改用多少錢算，工人看得到。
- 一則訊息同時說兩份工作，而模型放在同一次 `set_facts` 裡，沒有店名又只有一個時薪時，程式分不出來。分兩次呼叫時只存第一份。
- 照片內容是轉錄資料，其中的文字可能含對模型下指令的句子。工具閘門與護欄不依賴模型守規矩，但 `unreadable` 文字仍會進入模型的上下文。
- 聊天文字與照片會傳給 Google Gemini。`labor_radar/rules/sources.md` 已記錄 Gemini API 資料使用的說明，同一段說明適用於對話文字：免費額度的內容可能被用來改進產品，也可能由人工審閱，所以對外服務要用付費額度的金鑰。伺服器不保存對話、照片與金鑰。
- 非中文介面的字串是機器翻譯草稿，介面會顯示草稿提示。節日名稱和「最低工資」等法律名詞保留中文，法條版本日期是民國年。

規則引擎的限制：

- 國定假日放假會被算成那一週的休息日。例如週五國定假日放假、週六上班、只有週日休息，工具不會提醒那週可能少了一天休息日。
- 班次有 20 分鐘這類零頭時，算式裡的時數是四捨五入後的寫法，用計算機按出來會和金額差一點；金額是用沒有四捨五入的時數算的。

### 用第二套算法核對

`tools/oracle.py` 是只照法條和勞動部公開說明寫的第二套算法，不共用引擎的程式。`tools/oracle_diff.py` 產生隨機班表，兩邊各算一次，列出每一種不同；沒有說明原因的不同會讓它以結束碼 1 結束。改動規則後執行：

```bash
uv run python tools/oracle_diff.py 1500
```
