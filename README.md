# 購物網站測試策略比較

Group 9 的期末專題。使用 Playwright 重播購物車案例，以同一套判定器比較 BVA／ECP、Random、Hypothesis PBT 與一批由 Codex 產生的案例。

## 安裝與測試

需要 Python 3.12。先在儲存庫根目錄建立並啟用虛擬環境。

```sh
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest -q
python review_results.py artifacts/formal
```

Windows 也可使用已安裝的 Microsoft Edge。執行測試或重跑前，在 PowerShell 設定 `$env:GROUP9_BROWSER_CHANNEL = 'msedge'`。

## 重跑正式實驗

```sh
python experiment.py --pilot --out artifacts/pilot-replay
python experiment.py --out artifacts/formal-replay
python review_results.py artifacts/formal-replay
python dashboard.py artifacts/formal-replay
```

每次重跑需指定新的輸出目錄。用瀏覽器開啟 `artifacts/formal-replay/leaderboard.html` 可查看結果。

## 重跑補充實驗

完成安裝後，在儲存庫根目錄執行下列指令。程式直接讀取本儲存庫保存的 `artifacts/formal/`，包含原始案例與用來確認各缺陷可重現的資格案例。輸出請指定新的目錄。

```sh
python sensitivity.py . artifacts/sensitivity-replay
```

補充實驗在原本的九個版本比較三種條件：排除與資格案例完全相同的序列、將每批每版本限制在 50 個操作內，以及同時套用兩個條件。操作上限按原案例順序取完整序列，下一個案例會超出上限時即停止。

已保存的補跑包含 36 批、9,711 次探索與 302 次確認執行。可用新版輸出目錄的 `summary.csv` 對照[已保存的結果](artifacts/sensitivity/summary.csv)，檢查各批的案例數、操作數、命中缺陷及正常版分支覆蓋。

## 實驗資料

| 位置 | 內容 |
| --- | --- |
| `SPEC.md` | 購物車規格與初始資料 |
| `cases/codex_batch.json` | Codex 探索批次的生成條件與固定案例 |
| `artifacts/pytest.xml` | 本機 pytest 結果 |
| `artifacts/pilot/` | 先導實驗原始數據 |
| [`artifacts/formal/summary.csv`](artifacts/formal/summary.csv) | 逐輪命中、分支覆蓋與時間 |
| `artifacts/formal/qualification.json`、`round-*.json` | 缺陷資格、逐輪比較與重播證據 |
| `artifacts/formal/coverage-*.json` | 正常版分支覆蓋資料 |
| `artifacts/formal/leaderboard.html` | 可用瀏覽器開啟的互動排行榜 |
| [`sensitivity.py`](sensitivity.py) | 補充實驗重跑程式 |
| [`artifacts/sensitivity/`](artifacts/sensitivity/) | 補充實驗的逐批 CSV、JSON、分支覆蓋與重現證據 |

BVA／ECP、Random、PBT 各五輪，Codex 為單批探索。每輪對九個版本各執行 50 個案例。命中率以八個預植缺陷為分母，分支覆蓋從正常版的 `shop.py` 量測。

## 重播 M8 庫存案例

用 `python server.py` 啟動網站，開啟 `http://127.0.0.1:8000`，在重播表單貼上以下序列。

```json
[["set","case",3],["checkout",true],["set","case",3]]
```

結帳後剩 2 件。選 `base` 執行時，第三步因庫存不足而拒絕。選 `M8` 執行時，第三步仍接受 3 件。可在排行榜查閱各策略的命中與重播資料。
