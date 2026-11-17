"""Build a self-contained dashboard from the verified experiment results."""

import argparse
import json
from pathlib import Path

from review_results import aggregate, review

HTML = r"""<!doctype html>
<html lang="zh-Hant">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>購物網站測試策略結果</title>
<style>
:root{font:16px system-ui;color:#142730;background:#f7f8f5}body{margin:0}
main{max-width:1060px;margin:auto;padding:32px 24px}h1{font-size:2.2rem;margin:.25em 0}
p{max-width:75ch;line-height:1.6}section{margin-block:30px}label{display:block;margin-bottom:8px}
select{font:inherit;padding:8px;border:1px solid #71867d;background:white}
.scroll{overflow:auto;border:1px solid #c7d6cf}table{border-collapse:collapse;width:100%;background:white;min-width:600px}
th,td{text-align:left;padding:12px;border-bottom:1px solid #d8e2dc}th{background:#e9f3ec}
th:not(:first-child),td:not(:first-child){font-variant-numeric:tabular-nums}
a{color:#16543d}.muted{color:#425954}pre{white-space:pre-wrap;max-height:420px;overflow:auto;padding:16px;background:#ecf1ee}
</style>
<main>
<h1>購物網站測試策略結果</h1>
<p>每輪對九個版本各探索 50 個案例。Codex LLM 為一輪探索性比較，其餘策略各五輪。</p>
<section><h2>策略比較</h2>
<label for="sort">排序指標</label>
<select id="sort"><option value="detection">缺陷偵測率</option><option value="coverage">分支覆蓋率</option><option value="time">探索時間</option></select>
<div class="scroll"><table>
<thead><tr><th>策略</th><th>輪數</th><th>平均偵測率</th><th>平均分支覆蓋率</th><th>平均探索時間</th></tr></thead>
<tbody id="ranks"></tbody>
</table></div></section>
<section><h2>缺陷命中次數</h2><div class="scroll"><table>
<thead><tr><th>策略</th><th>M1</th><th>M2</th><th>M3</th><th>M4</th><th>M5</th><th>M6</th><th>M7</th><th>M8</th></tr></thead>
<tbody id="matrix"></tbody>
</table></div></section>
<section><h2>原始案例</h2><label for="round">選擇輪次</label><select id="round"></select>
<p id="round-summary"></p><label for="defect">確認的缺陷</label><select id="defect"></select>
<p><a id="raw">開啟此輪完整 JSON</a></p><pre id="witness"></pre>
</section>
</main>
<script id="experiment" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById("experiment").textContent);
const $ = id => document.getElementById(id);
function addRow(tbody, values) {
  const row = tbody.insertRow();
  for (const value of values) row.insertCell().textContent = value;
}
function redraw() {
  const sort = $("sort").value;
  const key = strategy => sort === "time" ? -strategy.seconds.explore_seconds : strategy[sort];
  const rows = [...data.aggregate].sort((a,b) => key(b)-key(a));
  $("ranks").replaceChildren();
  for (const row of rows) addRow($("ranks"), [row.method,row.n,
    row.detection.toFixed(1)+"%",row.coverage.toFixed(1)+"%",row.seconds.explore_seconds.toFixed(2)+" s"]);
}
function showWitness() {
  const round = data.rounds[Number($("round").value)];
  const match = round.witnesses[$("defect").value];
  $("witness").textContent = match ? JSON.stringify({
    "原始案例": match.original, "縮減後案例": match.minimized,
    "缺陷版的第一處差異": match.variant_replay
  },null,2) : "此輪無確認案例";
}
function showRound() {
  const round = data.rounds[Number($("round").value)];
  $("round-summary").textContent = "確認 "+round.confirmed.length+"/8 個缺陷，覆蓋 "+
    round.coverage.covered+"/"+round.coverage.total+" 個分支。";
  $("raw").href = round.raw;
  $("defect").replaceChildren(...round.confirmed.map(id => new Option(id,id)));
  showWitness();
}
for (const row of data.aggregate) addRow($("matrix"),
  [row.method,...Object.values(row.hit_counts).map(value=>value+"/"+row.n)]);
for (const [i,row] of data.rounds.entries()) $("round").add(new Option(row.method+" 第 "+row.round+" 輪",i));
$("sort").addEventListener("change",redraw);
$("round").addEventListener("change",showRound);
$("defect").addEventListener("change",showWitness);
redraw();
showRound();
</script>
"""


def build(directory):
    summary = review(directory)
    rounds = []
    for row in summary["rounds"]:
        raw = json.loads((directory / row["raw"]).read_text(encoding="utf-8"))
        rounds.append({**row, "witnesses": raw["witnesses"]})
    encoded = json.dumps({"aggregate": aggregate(summary), "rounds": rounds}, ensure_ascii=False)
    html = HTML.replace("__DATA__", encoded.replace("<", "\\u003c"))
    out = directory / "leaderboard.html"
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    print(build(cli.parse_args().directory))
