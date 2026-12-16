# 購物網站測試策略比較

Group 9 的期末專題（Category 4: Testing Framework or Tool Development）。使用 Playwright 重跑購物車案例，以獨立判定器比較 BVA／ECP、Random、Hypothesis PBT 與模型生成案例。另以凍結案例檢查六個保留缺陷，並在開源套件 cart-localstorage 與 simpleCart(js) 上驗證逐步比對方法。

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

## 重跑外部驗證（cart-localstorage）

使用共用 Playwright 與 `oracle.py` 逐步比對函式，針對公開 npm 發行版 `cart-localstorage` 1.1.3（缺陷版）與 1.1.4（修正版，上游修正 `1141482`）執行八個回歸案例。每次執行請指定新的輸出檔名。

```sh
python cart_localstorage_replay.py . cart-comparison.json
python cart_localstorage_replay.py . cart-old.json --release 1.1.3
python cart_localstorage_replay.py . cart-fixed.json --release 1.1.4
python cart_localstorage_discover.py . cart-discovery-replay.json
```

單獨查核 1.1.3 會回傳結束碼 `1`（通過 4/8），1.1.4 回傳結束碼 `0`（通過 8/8）。自動探索（5 組種子各 50 例）在 1.1.3 五輪都重現已知歷史缺陷（59/250 例失敗，反例可縮減為 2 步），在 1.1.4 為 0/250 例失敗。已保存結果見 [定向回歸](artifacts/external/cart_localstorage_results.json)與[自動探索](artifacts/external/cart_localstorage_discovery.json)。

## 重跑保留缺陷盲測

```sh
python blind_holdout.py artifacts/holdout-replay
```

案例、順序及操作上限先於保留缺陷凍結，見[凍結提交](https://github.com/leo062644/group9-shopping-testing/commit/57a7d702da6fb523aeb1a96a051055653042dac5)與[凍結輸入](artifacts/holdout/frozen_inputs.json)。22 批沿用既有案例或原生成器。原順序重跑全部 50 案並另計每版本至多 50 個操作的案例前綴。診斷使用正常版與缺陷版重跑。六項缺陷的資格檢查、逐例差異、重跑反例及操作預算結果見[保留缺陷結果](artifacts/holdout/results.json)。盲測以凍結案例為準，保留缺陷由同一專題團隊建立。

## 重跑第二個外部驗證（simpleCart(js)）

```sh
python simplecart_replay.py artifacts/simplecart-replay.json
```

目標是 [simpleCart(js) 3.0.5 的固定提交](https://github.com/wojodesign/simplecart-js/tree/51a9a38d71ecf4c3f778467b4754c3e25a5c3d4d)。程式核對套件和 jQuery 檔案的 SHA-256，在本機瀏覽器測試合併加購、移除與減量、清空後重新載入，以及購物車件數和小計。預期金額使用整數分計算。六個定向案例、五組種子各 50 個生成案例及每步輸出保存於[外部驗證結果](artifacts/external/simplecart_results.json)。若已準備兩個符合雜湊的公開 JavaScript 檔案，可用 `--assets <目錄>` 從本機讀取。

## 重跑模型獨立批次驗證、狀態消融與案例順序分析

針對 1,000 次案例順序重排試算、五個獨立 Codex 工作階段以 GPT-6.2 Sol（`reasoning_effort="low"`）依 `SPEC.md` 生成的 5×50 案例批次，以及同五組種子的黑箱規格狀態導向生成器消融實驗進行重跑。

```sh
python evaluation_replay.py . artifacts/evaluation/evaluation_inputs.json evaluation-replay
python evaluation_replay.py . artifacts/evaluation/evaluation_inputs.json evaluation-caps --model-action-caps
python stateful_ablation.py . artifacts/stateful-replay
```

若要使用已登入的 Codex CLI 依同條件重新生成五批新案例：

```sh
python generate_batches.py SPEC.md new-generation --model gpt-6.2-sol
```

已保存的輸入、完整批次結果與操作預算結果見 [`artifacts/evaluation/`](artifacts/evaluation/)。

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
| [`cart_localstorage_replay.py`](cart_localstorage_replay.py)、[`cart_localstorage_discover.py`](cart_localstorage_discover.py) | `cart-localstorage` 1.1.3／1.1.4 定向回歸與自動探索程式 |
| [`artifacts/external/`](artifacts/external/) | 外部驗證定向結果、5 種子自動探索與反例縮減紀錄 |
| [`blind_holdout.py`](blind_holdout.py)、[`holdout_variants.py`](holdout_variants.py)、[`blind_freeze.py`](blind_freeze.py) | 凍結案例、保留缺陷與重跑程式 |
| [`simplecart_replay.py`](simplecart_replay.py) | 第二個外部套件的本機差異驗證程式 |
| [`evaluation_replay.py`](evaluation_replay.py)、[`stateful_ablation.py`](stateful_ablation.py)、[`generate_batches.py`](generate_batches.py) | 順序敏感度分析、黑箱狀態導向消融與五批獨立模型案例生成／重跑程式 |
| [`artifacts/evaluation/`](artifacts/evaluation/) | 五批模型原始輸入、操作預算結果與黑箱狀態導向消融結果 |

正式基準實驗為 BVA／ECP、Random、PBT 各五輪，Codex 為單批探索；另有五批獨立 GPT-6.2 Sol 驗證批次（各 50 案例，完整批次平均偵測率 100%，限 50 操作時為 75%）。每輪對九個版本各執行 50 個案例。命中率以八個預植缺陷為分母，分支覆蓋從正常版的 `shop.py` 量測。

## 重播 M8 庫存案例

用 `python server.py` 啟動網站，開啟 `http://127.0.0.1:8000`，在重播表單貼上以下序列。

```json
[["set","case",3],["checkout",true],["set","case",3]]
```

結帳後剩 2 件。選 `base` 執行時，第三步因庫存不足而拒絕。選 `M8` 執行時，第三步仍接受 3 件。可在排行榜查閱各策略的命中與重播資料。
