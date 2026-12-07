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
- [ ] 立法院開放資料抓取（出席、提案、質詢）
- [ ] 質詢內容評分準則
- [ ] 可調權重的網頁

## 提交事件

1. 閱讀[收錄標準](docs/event-criteria.md)，確認事件達到收錄門檻
2. 參考 [examples/events/](examples/events/) 的格式（範例為虛構資料），新增檔案到 `data/events/<politician_id>/`
3. 執行驗證：

   ```bash
   pip install -r requirements.txt
   python3 scripts/validate_events.py
   ```

4. 送出 Pull Request，需經兩位審核者核准

發現錯誤請使用 Issue 的「更正申請」範本。
