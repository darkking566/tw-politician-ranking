#!/usr/bin/env bash
# 重新抓取所有資料並重算指標與網頁資料。
# 用法：LYAPI_TOKEN=你的金鑰 scripts/refresh_all.sh [屆別]
# 已下載且已有議事錄的會議會沿用快取；公報新刊登的會議會自動補抓。
set -euo pipefail
cd "$(dirname "$0")/.."
TERM_NO="${1:-11}"
python3 scripts/fetch_ly.py --term "$TERM_NO"
python3 scripts/fetch_lyapi.py --term "$TERM_NO"
python3 scripts/build_metrics.py --term "$TERM_NO"
python3 scripts/build_site_data.py --term "$TERM_NO"
python3 -m unittest discover -s tests
echo "完成。請檢查 data/metrics/term${TERM_NO}.json 的 summary.attendance_coverage 後再提交。"
