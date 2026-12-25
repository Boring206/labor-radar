# 勞權雷達：AI 打工族勞基法健檢

上傳班表照片或薪資單，或用對話說明工作情況，勞權雷達會檢查雇主有沒有少給工資，並算出差多少。每一筆金額都附上算式，每一項結果都附上法條原文和全國法規資料庫的連結。

2026 NextWave AI 法創黑客松參賽作品（隊名：權哥）。

> **這是法律資訊，不是法律意見。**結果是用使用者提供的資料和公開的法條算出來的。資料不完整或情況特殊時可能不準。正式主張權利前，請先洽各地勞工局、1955 專線或法律扶助基金會。

## 不用安裝，先看這幾樣

- 線上試用版：<https://boring206.github.io/labor-radar/>。手機和電腦都能開，規則引擎在瀏覽器裡跑，班表和薪資不會上傳。這一版沒有 AI 助理，也不能直接上傳照片，照片請傳到下面的 LINE 官方帳號。網址後面加 `?sample=new-year` 直接看跨年範例。舊網址 `boring206-labor-radar.static.hf.space` 也更新到同一版，但用中華電信的 DNS 會打不開（2026-12-23 測過），請用上面的網址。
- LINE 官方帳號「勞權雷達」：<https://line.me/R/ti/p/@918lhmqt>。加好友後把班表照片傳過去，機器人讀出班次和時薪，回一個連結；點開就帶入線上試用版的表單，確認後按「開始健檢」。照片交給 Google Gemini 讀出內容，我們不保存照片，Google 會依 Gemini API 條款短期留存紀錄；讀到的內容只放在連結裡。薪資單通常只印總時數，這時機器人會先帶入時薪，再請你補上每次上班的日期和時間。
- 示範影片（1 分 54 秒，含 LINE 官方帳號、線上試用版和 AI 助理的實際操作畫面）：[`samples/demo_video.mp4`](samples/demo_video.mp4)。2026 年 12 月更新，和決賽簡報裡的是同一支。
- 下面這張圖：在表單模式按「載入範例」、再按「開始健檢」後的報告畫面。不需要任何金鑰。
- 完整報告，含證據清單和勞資爭議調解申請書草稿：[`samples/lin_xiaomei.output.md`](samples/lin_xiaomei.output.md)
- AI 助理用 `gemini-3.5-flash-lite` 實際跑一遍的對話紀錄（2026-12-23），每一步呼叫了哪個工具都記下來：[`samples/agent_demo.transcript.md`](samples/agent_demo.transcript.md)
- Gemini 讀班表照片：原始照片 [`samples/schedule_lin_xiaomei.jpg`](samples/schedule_lin_xiaomei.jpg)，讀出的資料 [`samples/schedule_lin_xiaomei.extracted.json`](samples/schedule_lin_xiaomei.extracted.json)

![健檢報告：找到 3 項可能違法、1 項需要專人判斷，估計雇主少給 1,856 元，金額附算式，每項附法條連結](samples/form_report.png)

## 為什麼做這個

打工族、學生、外送員和移工最常遇到的勞資問題，是時薪低於最低工資、國定假日沒有加倍、加班沒算加班費。法條都查得到，但一般人很難把自己的班表對照到條文，再算出金額。移工還多了語言障礙。

## 怎麼運作

```mermaid
flowchart LR
  A[班表照片<br>薪資單<br>對話] --> B[Gemini 轉錄<br>只抄不判斷]
  L[LINE 官方帳號<br>傳照片] --> B
  B --> C[資料表<br>使用者確認]
  C --> D[規則引擎<br>判斷與計算]
  D --> E[報告<br>法條・算式・證據<br>調解申請書草稿]
  D --> F[AI 助理解釋<br>護欄檢查數字和用語]
```

**AI 不判斷合不合法，也不計算金額。**

- **讀資料**：Gemini 視覺模型只把照片轉成文字，輸出受 JSON Schema 約束，填回資料表讓使用者確認。
- **判斷**：確定性的規則引擎依日期套用各年度的最低工資和國定假日。報告裡每條法條都附條文原文、版本日期和全國法規資料庫的連結，最低工資另附勞動部公告。
- **年份由程式決定**：照片上的日期照抄，沒寫年份時由程式判斷，跨年的班表（12 月到隔年 1 月）會分到正確的年度。
- **只問會改變結果的題目**：程式把每個可能的答案代進規則引擎各算一次，結果不同才問。不影響結果的題目也會列出來。
- **三道寫死在程式裡的關卡**：
  1. 使用者按「確認資料」前，AI 助理拿不到規則引擎的結果。
  2. AI 填的每個值都先驗證。從對話記下的值，原話必須逐字出現在使用者的訊息裡；從照片讀到的值會標「照片」，由使用者確認。
  3. 護欄檢查 AI 寫出的數字、日期和條號有沒有依據。引擎結果出來前，中文回覆不能出現「違法」「少給」這類字眼。檢查不到的寫法列在 [README_dev.md](README_dev.md) 的「已知限制」，金額一律以規則引擎的報告為準。
- **一家公司算一份**：同時做兩份工作的人，按「加一家公司」分開填；放進照片時，程式會依公司名稱和時薪判斷是哪一家，判斷錯了可以按按鈕改。每家公司各有一份結果和一份調解申請書草稿，金額不會加在一起。幾家加起來的總工時沒有檢查。
- **沒對到的會說明**：某些班沒有薪資單，或薪資單的日期不在填的期間裡，結果旁邊會寫一句說明。改了資料以後，舊的結果會先收起來，要再按一次檢查。
- **看不出結論的不下結論**：例如兼職的每週排班算不算輪班制有爭議，這種情況只列「需要專人判斷」，並說明原因。

![AI 助理畫面：上方是四個步驟，左邊的對話一次問一題會影響結果的題目，右邊是資料，每一項標出來源、可以按「改」](samples/agent_ui_clarify.png)

## 檢查的 11 項規定

| 項目 | 主要依據 |
|---|---|
| 最低工資 | 最低工資法第 5 條、第 18 條，勞動基準法第 21 條第 1 項 |
| 正常工時 | 勞動基準法第 30 條第 1 項 |
| 加班費 | 勞動基準法第 24 條第 1 項 |
| 每日工時上限 | 勞動基準法第 32 條第 2 項 |
| 每月加班上限 | 勞動基準法第 32 條第 2 項、第 36 條第 3 項 |
| 每三個月加班上限 | 勞動基準法第 32 條第 2 項、第 36 條第 3 項，勞動基準法施行細則第 22 條第 1 項 |
| 換班休息 11 小時 | 勞動基準法第 34 條第 2 項 |
| 工作中的休息 | 勞動基準法第 35 條 |
| 例假（七休一） | 勞動基準法第 36 條第 1 項、第 40 條 |
| 休息日出勤加給 | 勞動基準法第 24 條第 2 項 |
| 國定假日工資 | 勞動基準法第 37 條第 1 項、第 39 條，紀念日及節日實施條例 |

法條和行政解釋的原文收在 [`labor_radar/rules/sources.md`](labor_radar/rules/sources.md)。

## 範例結果

虛構案例「林小美」，在手搖飲店打工，時薪 185 元，兩週共 44 小時：

- 找到 3 項可能違法：時薪低於最低工資 196 元、連續工作超過 4 小時沒有休息、國慶日上班沒有加倍。
- 1 項需要專人判斷：換班間隔只有 9 小時，但每週排班算不算輪班制有爭議。
- 估計雇主少給 **1,856 元**（補足最低工資 484 元＋國定假日加倍 1,372 元）。

完整報告在 [`samples/lin_xiaomei.output.md`](samples/lin_xiaomei.output.md)，包含證據清單和勞資爭議調解申請書草稿。

跨年範例：同一位林小美在 2026-12-28 到 2027-01-10 上班，時薪 196 元。1 月 1 日起最低工資調成 205 元，開國紀念日那天上班也要加倍，估計少給 **1,678 元**（補足最低工資 243 元＋國定假日加倍 1,435 元）。報告在 [`samples/lin_xiaomei_new_year.output.md`](samples/lin_xiaomei_new_year.output.md)。

## 其他功能

- 證據清單，以及照高雄市政府勞工局表單格式產生的調解申請書草稿
- 申請書草稿後面附「爭點整理」：說明請求金額只算了確定的項目，並列出還沒確定、會影響判斷的事實（例如店家算不算輪班制），讓調解人一眼看到雙方要談什麼
- 1955 專線、22 個縣市勞工局和法律扶助基金會的轉介資訊，每個電話和網址都附官方來源
- 越南文、印尼文、泰文介面（機器翻譯草稿，畫面上會標示）
- 結果頁可以用 LINE 分享給朋友；分享出去的只有網址，不含班表
- 表單漏填或填錯時，直接說是哪一筆、哪一格，點一下就跳過去；斷線時資料留著，可以再按一次；換語言時結果跟著換
- 匿名試用統計：只記健檢次數和「看得懂嗎」的回饋選項次數，不存班表、姓名或金額

## 自己跑起來

先裝 [uv](https://docs.astral.sh/uv/)，它會自動準備 Python 3.12 以上的環境。下載這個 repo 後，在資料夾裡執行：

```bash
uv sync
uv run uvicorn labor_radar.web:app --port 8730
```

Windows 的 PowerShell、Linux 和 WSL 都用同一組指令，在 Windows 11 和 WSL 上實測過。

瀏覽器開 <http://127.0.0.1:8730>，按「載入範例（虛構的林小美）」，再按「開始健檢」。接著可以看這幾處：

1. 最上面的「估計雇主少給你 1,856 元」，以及每一項的算式。
2. 說明文字裡的條號是連結，會開到全國法規資料庫；每一項最下面的法條標籤點開，就是條文原文。
3. 往下捲是「要準備的證據」「勞資爭議調解申請書草稿」和「可以找誰幫忙」，草稿可以下載。
4. 右上角「語言」換成 Tiếng Việt，同一份報告變成越南文，畫面會標示這是機器翻譯草稿。

沒有 Gemini 金鑰時，表單模式的健檢照常可用，AI 助理和讀照片會關閉。要用的話，先設定環境變數 `GEMINI_API_KEY` 再啟動。照片和對話會傳給 Google Gemini 處理，示範時請用虛構資料。

要做成不需要伺服器的線上試用版，或部署 LINE 官方帳號機器人，步驟在 [README_dev.md](README_dev.md)。

不開網頁，直接在命令列跑範例：

```bash
uv run python -m labor_radar samples/lin_xiaomei.json
```

## 測試

```bash
uv run pytest -q
```

共 1174 個測試，輸出紀錄在 [`samples/pytest_output.txt`](samples/pytest_output.txt)。規則的預期金額是從條文手算的，不是把程式的輸出抄回來。另外有一套只照法條寫的獨立算法，拿隨機班表和規則引擎互相比對。`tests/test_docs.py` 會拿這份說明和程式對照，對不上就失敗。

## 企劃書寫的功能，在程式哪裡

| 企劃書的說法 | 程式與紀錄 |
|---|---|
| 所有輸入先驗證，才交給規則引擎 | `labor_radar/intake.py` |
| Gemini 只把照片轉成表格 | `labor_radar/extraction.py`；實際讀取結果在 `samples/schedule_lin_xiaomei.extracted.json` |
| 11 項規定，每項一個檢查函式 | `labor_radar/rules/registry.py` 的 `RULES` |
| 最低工資依日期套用 2026 年 196 元、2027 年 205 元 | `labor_radar/rules/minimum_wage.py` |
| 國定假日依紀念日及節日實施條例 | `labor_radar/rules/holidays.py` |
| 不知道 7 日週期起算日時，7 種都算，採金額最低的一種 | `labor_radar/engine.py` |
| 法條原文與函釋出處 | `labor_radar/rules/sources.md` |
| 只問會改變結果的題目 | `labor_radar/agent/questions.py` |
| 確認前拿不到規則引擎的結果、從對話記下的值要附原話 | `labor_radar/agent/tools.py`（`ALLOWED`、`set_facts`） |
| 守門員檢查數字、日期、條號和「違法」「少給」這類用語 | `labor_radar/agent/guard.py` |
| 證據清單、調解申請書草稿、轉介 | `labor_radar/report.py`、`paperwork.py`、`referrals.py` |
| 申請書草稿附爭點整理 | `labor_radar/paperwork.py` 的 `disputes` |
| 網頁 | `labor_radar/web.py`（FastAPI）、`labor_radar/static/` |

初賽後新增的功能：

| 功能 | 程式與紀錄 |
|---|---|
| 照片上的日期照抄，年份和跨年由程式判斷 | `labor_radar/draft.py` |
| 法條原文、版本日期與連結；最低工資的公告來源 | `labor_radar/rules/law.py`、`labor_radar/rules/sources.md` |
| 22 縣市勞工局，每列附官方來源 | `labor_radar/data/local_offices.json`、`labor_radar/referrals.py` |
| 不需要伺服器的線上試用版 | `tools/build_static.py`、`tools/static/` |
| LINE 官方帳號拍照健檢 | `tools/build_line_bot.py`、`tools/line/line_bot.template.gs` |
| 匿名試用統計 | `labor_radar/stats.py`、`tools/static/stats.gs` |
| 說明裡的條號連到法規資料庫、法條標籤點開看原文 | `labor_radar/static/app.js`、`labor_radar/rules/law.py` |
| 表單漏填、填錯和斷線的提醒 | `labor_radar/static/app.js` |
| 同時做兩份工作時，每家公司分開算 | `labor_radar/static/jobs.js`、`labor_radar/agent/tools.py` |
| 用第二套獨立算法核對金額 | `tools/oracle.py`、`tools/oracle_diff.py` |
| 對建好的網站做瀏覽器檢查 | `tools/check_*.py`，各自檢查什麼見 [README_dev.md](README_dev.md) |
| 說明文件和程式對照 | `tests/test_docs.py` |

各模組的細節、每年要更新的資料、新增規則的步驟，見 [README_dev.md](README_dev.md)。
