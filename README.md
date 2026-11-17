# 購物網站測試策略比較

Group 9 的期末專題。使用 Playwright 重播購物車案例，以同一套判定器比較 BVA／ECP、Random、Hypothesis PBT 與一批由 Codex 產生的案例。

## 安裝與測試

需 Python 3.12。從 repository 根目錄執行。

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest -q
python review_results.py artifacts/formal
```

## 重跑實驗

```sh
python experiment.py --pilot --out artifacts/pilot-replay
python experiment.py --out artifacts/formal-replay
python review_results.py artifacts/formal-replay
python dashboard.py artifacts/formal-replay
```

每次重跑需指定新的輸出目錄。Windows 若使用現有 Microsoft Edge，可先在 PowerShell 設定 `$env:GROUP9_BROWSER_CHANNEL = 'msedge'`。

## 實驗資料

| 位置 | 內容 |
| --- | --- |
| `SPEC.md` | 購物車規格與初始資料 |
| `cases/codex_batch.json` | Codex 探索批次的生成條件與固定案例 |
| `artifacts/pytest.xml` | 本機 pytest 結果 |
| `artifacts/pilot/` | 先導實驗原始數據 |
| `artifacts/formal/summary.csv` | 逐輪命中、分支覆蓋與時間 |
| `artifacts/formal/qualification.json`、`round-*.json` | 缺陷資格、逐輪比較與重播證據 |
| `artifacts/formal/coverage-*.json` | 正常版分支覆蓋資料 |
| `artifacts/formal/leaderboard.html` | 可用瀏覽器開啟的互動排行榜 |

BVA／ECP、Random、PBT 各五輪，Codex 為單批探索。每輪對九個版本各執行 50 個案例。命中率以八個預植缺陷為分母，分支覆蓋從正常版的 `shop.py` 量測。

## 重播 M8 庫存案例

用 `python server.py` 啟動網站，開啟 `http://127.0.0.1:8000`，在重播表單貼上以下序列。

```json
[["set","case",3],["checkout",true],["set","case",3]]
```

結帳後剩 2 件。選 `base` 執行時，第三步因庫存不足而拒絕。選 `M8` 執行時，第三步仍接受 3 件。可在排行榜查閱各策略的命中與重播資料。
