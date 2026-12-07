# tw-politician-ranking

以公開、可驗證的資料呈現台灣政治人物的問政表現。

本專案不替政治人物下結論，只做三件事：
1. 收集有一手來源的事實
2. 公開所有收錄與評分規則
3. 讓使用者自行決定各項指標的權重

## 目前進度

- [x] 事件收錄標準草案：[docs/event-criteria.md](docs/event-criteria.md)
- [x] 事件資料格式：[schema/event.schema.json](schema/event.schema.json)
- [x] 資料驗證腳本：`scripts/validate_events.py`
- [x] 立法院開放資料抓取：提案、連署、三讀、跨黨連署、書面質詢答復（[資料來源與指標定義](docs/data-sources.md)）
- [x] 出席率與質詢：院會、委員會出席率，列席、口頭與書面質詢（資料來自立法院 API v2）
- [x] 第 10、11 屆資料（網頁可切換屆別）
- [~] 質詢內容評分準則：[v0.1 試評](docs/interpellation-rubric.md)，尚待人工第二評分者，**未計入排名**
- [x] 事件時間軸：網頁只顯示通過驗證的事件，不計分；目前沒有收錄任何事件
- [x] 可調權重的網頁：`web/`

## 產生立委指標

```bash
pip install -r requirements.txt
python3 scripts/fetch_ly.py --term 11
LYAPI_TOKEN=你的金鑰 python3 scripts/fetch_lyapi.py --term 11   # 金鑰：https://data.openfun.tw/user（需手機認證）
python3 scripts/build_metrics.py --term 11
```

結果在 `data/metrics/term11.json`。使用前請先讀[各指標的限制](docs/data-sources.md#2-指標定義)。

## 更新資料

```bash
LYAPI_TOKEN=你的金鑰 scripts/refresh_all.sh 11
```

依序抓取官方開放資料與立法院 API、重算指標與網頁資料，最後執行測試。

## 測試

```bash
python3 -m unittest discover -s tests
```

測試使用一份小型假資料，涵蓋姓名格式不一致、重複議案、併案去重、黨團分攤、中途離職等情況。推送到 GitHub 時也會自動執行。

## 網頁

```bash
python3 scripts/build_site_data.py --term 11   # 產生 web/data/term11.json
cd web && python3 -m http.server 8000          # 開啟 http://localhost:8000
```

網頁把每項指標換算成百分位，再依使用者設定的權重加權平均。計算方式與已知偏差寫在網頁下方。

## 提交事件

1. 閱讀[收錄標準](docs/event-criteria.md)，確認事件達到收錄門檻
2. 產生草稿，再依[範例](examples/events/)（虛構資料）填寫，存到 `data/events/<politician_id>/`：

   ```bash
   python3 scripts/new_event.py 委員姓名 2025-04-15 false_statement --term 11 > 草稿.json
   ```

   請當事人回應、兩位審核者核准之前，驗證不會通過，網頁也不會顯示。
3. 執行驗證：

   ```bash
   pip install -r requirements.txt
   python3 scripts/validate_events.py
   ```

4. 送出 Pull Request，需經兩位審核者核准
5. 合併後執行 `scripts/build_site_data.py`，事件才會出現在網頁的委員明細中

發現錯誤請使用 Issue 的「更正申請」範本。
