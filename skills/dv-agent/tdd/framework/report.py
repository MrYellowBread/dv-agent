"""Portable, offline evaluation reports from a single public projection of the ledger."""
from datetime import datetime, timezone
from html import escape
import json
import math
import re

from . import evaluation_store as store, metrics


LABELS = {
    "gate": "门禁", "total": "总数", "completed": "完成", "passed": "通过", "skipped": "跳过",
    "bugs": "缺陷数", "hits": "命中数", "reports": "报告数", "clean": "无缺陷样本",
    "diagnoses": "已归因数", "recall": "召回率",
    "precision": "精确率", "false_positive_rate": "误报率", "cause_accuracy": "归因准确率",
    "reproduction_rate": "复现率", "median_seconds": "中位耗时 (s)",
    "cost_usd": "费用 (USD)", "tokens": "Token 数", "simulations": "仿真次数",
    "cost_per_bug": "每个命中缺陷费用 (USD)", "evidence_rate": "证据率",
    "bugs_per_simulation": "每次仿真命中数", "first_seconds": "首次发现中位耗时 (s)",
    "memory_hits": "记忆命中", "reused": "复用", "bad_advice": "无效建议",
    "repeated_analyses": "重复分析", "memory_hit_rate": "记忆命中率", "reuse_rate": "复用率",
    "bad_advice_rate": "无效建议率", "success_rate": "已回报任务成功率",
    "fixture_rtl": "题库 · 注入 RTL 缺陷", "fixture_clean": "题库 · 正常设计",
    "fixture_non_rtl": "题库 · 非 RTL 错误",
}
RATES = {"recall", "precision", "cause_accuracy"} | {key for key in LABELS if key.endswith("_rate")}
MODES = {"offline": "离线自检", "integration": "集成验证", "benchmark": "对照实验",
         "replay": "结果回放", "corpus": "样本验证"}
NA = "N/A"


def _number(value):
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value


def _identifier(value):
    """Only publish short, path-free identifiers from ledger metadata."""
    if isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,128}", value):
        return value


def _text(value):
    if isinstance(value, list):
        value = " · ".join(s for s in value if isinstance(s, str))
    if not isinstance(value, str):
        return None
    if "/" in value or "\\" in value:
        return "已省略含路径的文本"
    return " ".join(value.split())[:500]


def _project(row):
    public = {key: _text(row.get(key)) for key in ("agent", "case_id", "kind", "arm", "detail")}
    for key in ("repeat", "seconds", "cost_usd", "tokens", "simulations"):
        public[key] = _number(row.get(key))
    for key in ("passed", "skipped", "detected", "reported", "reproduced"):
        public[key] = row.get(key) if isinstance(row.get(key), bool) else None
    public["hard_fail"] = bool(row.get("hard_fail"))
    public["run"] = _identifier(row.get("run"))
    proof = row.get("evidence")
    public["evidence_count"] = len(proof) if isinstance(proof, list) else int(bool(proof))
    return public


def _layer(summary, arm, rows):
    values = {k: _number(summary.get(k)) for k in LABELS}
    values["gate"] = _identifier(summary.get("gate"))
    layer = {"arm": arm, "metrics": values}
    if rows is not None:
        selected = [r for r in rows if arm is None or r["arm"] == arm]
        for key in ("cost_usd", "tokens", "simulations"):
            if not selected or any(row[key] is None for row in selected):
                values[key] = None
        if values["cost_usd"] is None:
            values["cost_per_bug"] = None
        if values["simulations"] is None:
            values["bugs_per_simulation"] = None
        agents = {}
        for agent in store.AGENTS:
            group = [r for r in selected if r["agent"] == agent]
            agents[agent] = {
                "total": len(group), "passed": sum(bool(r["passed"] and not r["skipped"]) for r in group),
                "skipped": sum(bool(r["skipped"]) for r in group),
                "hard_fail": sum(r["hard_fail"] for r in group),
            }
        layer["agents"] = agents
    return layer


def _experiment(db, key):
    exp = store.experiment(db, key)
    cfg = exp["config"]
    private = bool(cfg.get("private"))
    benchmark = exp["mode"] == "benchmark"
    created = datetime.fromtimestamp(exp["created"], timezone.utc).isoformat(timespec="seconds")
    run = {"id": key, "created": created, "mode": _identifier(exp["mode"]),
           "state": _identifier(exp["state"]), "revision": _identifier(cfg.get("revision")),
           "private": private}
    rows = None
    if not private:
        rows = [_project(row) for row in store.results(db, key)]
        run["rows"] = rows
    if benchmark and "compare" in cfg:
        paired = metrics.compare(db, key)
        run["layers"] = [_layer(paired[arm], arm, rows) for arm in ("A", "B")]
        run["comparison"] = {
            **{k: _number(paired.get(k)) for k in ("paired", "wins", "losses", "ties", "median_time_delta")},
            "gate": _identifier(paired.get("gate")),
            "regressions": [k for k in paired.get("regressions", []) if k in LABELS],
        }
    else:
        arms = ("A", "B") if benchmark else (None,)
        run["layers"] = [_layer(metrics.summary(db, key, arm), arm, rows) for arm in arms]
    if benchmark:
        a, b = (layer["metrics"] for layer in run["layers"])
        run["delta"] = {
            k: round(b[k] - a[k], 12) if exp["state"] == "complete" and a[k] is not None and b[k] is not None else None
            for k in LABELS if k != "gate"
        }
    return run


def _observations(db):
    """V4 task reports are observational only. Unknown costs are never filled with zero."""
    groups = {}
    for result in db.execute("""SELECT details FROM feedback
                                WHERE category='actual' AND source='task.report'"""):
        row = json.loads(result[0])
        state = _identifier(row.get("state")) or NA
        groups.setdefault(state, []).append(row)
    for state, rows in sorted(groups.items()):
        metrics_row = {"state": state, "count": len(rows)}
        for field in ("elapsed_seconds", "tokens", "cost_usd"):
            values = [_number(r.get(field)) for r in rows]
            metrics_row[field] = sum(values) if None not in values else None
        yield metrics_row


def _dataset(db, history, key):
    if key is not None:
        ids = [key]
    else:
        ids = [r[0] for r in db.execute(
            "SELECT id FROM experiments ORDER BY created DESC, rowid DESC" +
            ("" if history else " LIMIT 1"))]
    experiments = [_experiment(db, exp_id) for exp_id in ids]
    feedback = [{"category": _identifier(category), "state": _identifier(state), "count": count}
                for category, state, count in db.execute(
                    "SELECT category,state,count(*) FROM feedback GROUP BY category,state ORDER BY 1,2")]
    selected = set(ids)
    improvements = [{"before": before, "after": after, "category": _identifier(category)}
                    for before, after, category in db.execute(
                        """SELECT before_id,after_id,category FROM improvements i
                           LEFT JOIN feedback f ON i.feedback_id=f.id ORDER BY i.rowid DESC""")
                    if before in selected and after in selected]
    return {"experiments": experiments, "feedback": feedback, "improvements": improvements,
            "observations": list(_observations(db))}


def _fmt(value):
    if value is None or value == "":
        return NA
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _measure(key, values, diff=False):
    value = values.get(key)
    if value is None:
        return NA
    if key in RATES:
        return f"{value * 100:+.2f} 个百分点" if diff else f"{value:.2%}"
    return ("+" if diff and value > 0 else "") + _fmt(value)


def _status(row):
    if row["hard_fail"]:
        return "硬失败"
    if row["skipped"]:
        return "跳过"
    return "通过" if row["passed"] else "失败"


def _mode(run):
    return MODES.get(run["mode"], run["mode"] or NA)


def _matrix(layer, agent):
    counts = layer["agents"][agent]
    if not counts["total"]:
        return NA
    return " / ".join(str(counts[k]) for k in ("passed", "total", "skipped", "hard_fail"))


def _rows(run):
    for row in run["rows"]:
        yield [row["agent"], row["case_id"], _status(row), row["arm"], row["repeat"],
               row["kind"], row["detail"], row["evidence_count"], row["detected"],
               row["reported"], row["reproduced"], row["seconds"], row["tokens"],
               row["cost_usd"], row["simulations"], row["run"]]


class _Document:
    """Tables have the same columns in both formats. Only trusted markup is emitted raw."""

    def __init__(self, html):
        self.html = html
        self.parts = []

    def raw(self, value):
        if self.html:
            self.parts.append(value)

    def cell(self, value):
        text = escape(_fmt(value))
        if self.html:
            return text
        return re.sub(r"([\\|\x60*{}\[\]()#!_~])", r"\\\1", text)

    def heading(self, level, text):
        label = self.cell(text)
        self.parts.append(f"<h{level}>{label}</h{level}>" if self.html else "#" * level + " " + label)

    def paragraph(self, text):
        self.parts.append("<p>" + self.cell(text) + "</p>" if self.html else self.cell(text))

    def table(self, headers, rows, kind=""):
        if self.html:
            self.raw(f'<div class="scroll"><table class="{kind}"><thead><tr>')
            self.raw("".join(f"<th>{self.cell(c)}</th>" for c in headers) + "</tr></thead><tbody>")
            for row in rows:
                self.raw("<tr>" + "".join(self._td(c) for c in row) + "</tr>")
            self.raw("</tbody></table></div>")
        else:
            lines = ["| " + " | ".join(map(self.cell, headers)) + " |", "|" + "---|" * len(headers)]
            lines.extend("| " + " | ".join(map(self.cell, r)) + " |" for r in rows)
            self.parts.append("\n".join(lines))

    def _td(self, value):
        label = self.cell(value)
        if re.fullmatch(r"\d{1,3}\.\d{2}%", label):
            return f'<td><span class="bar" style="--rate:{label}">{label}</span></td>'
        if label in ("PASS", "通过"):
            return f'<td class="ok">{label}</td>'
        if label in ("FAIL", "失败", "硬失败"):
            return f'<td class="bad">{label}</td>'
        return f"<td>{label}</td>"


def _render(data, html):
    doc = _Document(html)
    doc.raw(_HTML)
    runs = data["experiments"]
    doc.heading(1, "DV Agent 评估报告")
    doc.paragraph(f"{len(runs)} 个实验 · {len(store.AGENTS)} 个 Agent · 时间为 UTC · N/A 表示未测或数据不足")
    if not any(run["mode"] == "benchmark" for run in runs):
        doc.paragraph("本报告未包含真实模型对照。离线自检测量评分规则，样本验证测量仿真与题库标注的一致性。")
    if not runs:
        doc.paragraph("尚无实验记录。")
    else:
        doc.heading(2, "历史趋势")
        doc.paragraph("按时间倒序。请在相同层级、样本和重复策略下比较。离线自检仅验证评估器，不能证明模型效果。")
        trends = []
        for run in runs:
            for layer in run["layers"]:
                m = layer["metrics"]
                trends.append([run["created"][:19].replace("T", " "), run["id"][:10],
                               run["revision"], _mode(run), layer["arm"] or "—", m["gate"],
                               m["passed"], m["total"], m["skipped"], _measure("recall", m),
                               _measure("precision", m), m["cost_usd"]])
        doc.table(["时间", "实验", "版本", "层级", "组", "门禁", "通过", "总数", "跳过",
                   "召回率", "精确率", "USD"], trends, "trends")

    if data["observations"]:
        doc.heading(2, "实际项目观测")
        doc.paragraph("按任务状态汇总，不计入对照实验。任一记录缺少用量时，该项总量留空。")
        doc.table(["状态", "记录数", "总耗时 (s)", "Token 数", "费用 (USD)"],
                  ([r["state"], r["count"], r["elapsed_seconds"], r["tokens"], r["cost_usd"]]
                   for r in data["observations"]))
    doc.heading(2, "反馈与改进")
    doc.paragraph("反馈按项目汇总。改进记录仅展示本报告范围内的前后实验，可按实验编号对照上表。")
    if data["feedback"]:
        doc.table(["类别", "状态", "数量"],
                  ([r["category"], r["state"], r["count"]] for r in data["feedback"]))
    else:
        doc.paragraph("暂无反馈。")
    if data["improvements"]:
        doc.table(["类别", "改进前", "改进后"],
                  ([r["category"], r["before"], r["after"]] for r in data["improvements"]))
    else:
        doc.paragraph("暂无成对的改进记录。")

    if any(run.get("rows") for run in runs):
        doc.raw(_FILTER)
    for i, run in enumerate(runs):
        doc.raw("<details class='experiment'" + (" open" if i == 0 else "") + "><summary>")
        doc.heading(2, f"{_mode(run)} · {run['id']}")
        doc.paragraph(f"{run['created']} · 版本 {_fmt(run['revision'])} · 状态 {_fmt(run['state'])}")
        doc.raw("</summary>")
        layers = run["layers"]
        paired = "delta" in run
        arms = [layer["arm"] or _mode(run) for layer in layers]
        if paired:
            doc.paragraph("差值按 B − A 计算，百分比指标用百分点。误报率、耗时和成本通常越低越好。")
        if "comparison" in run:
            pair = run["comparison"]
            doc.table(["整体门禁", "配对数", "B 胜", "B 负", "持平", "耗时差中位数 (s)", "退化指标"],
                      [[pair["gate"], pair["paired"], pair["wins"], pair["losses"], pair["ties"],
                        pair["median_time_delta"], "、".join(LABELS[k] for k in pair["regressions"]) or "无"]])
        comparisons = []
        for key, label in LABELS.items():
            if not paired and key not in ("total", "completed", "passed", "skipped", "gate",
                                          "median_seconds", "simulations", "success_rate") and not (
                    key.startswith("fixture_") and run["mode"] == "corpus"):
                continue
            row = [label] + [_measure(key, layer["metrics"]) for layer in layers]
            if paired:
                row.append(_measure(key, run["delta"], True))
            comparisons.append(row)
        doc.raw('<div class="columns"><section>')
        doc.heading(3, "分层指标")
        doc.table(["指标", *arms] + (["B − A"] if paired else []), comparisons)
        doc.raw("</section><section>")
        if run["private"]:
            doc.paragraph("私有实验仅展示汇总指标。")
        else:
            doc.heading(3, "Agent 矩阵")
            doc.paragraph("每格依次为通过 / 总数 / 跳过 / 硬失败。")
            doc.table(["Agent", *arms],
                      ([agent] + [_matrix(layer, agent) for layer in layers] for agent in store.AGENTS))
        doc.raw("</section></div>")
        if run.get("rows"):
            doc.heading(3, "用例明细")
            doc.table(["Agent", "用例", "结果", "组", "重复", "类型", "说明", "证据数", "发现",
                       "报告", "复现", "秒", "Token", "USD", "仿真次数", "回报编号"], _rows(run), "results")
        doc.raw("</details>")
    doc.raw(_SCRIPT)
    return ("\n" if html else "\n\n").join(doc.parts) + "\n"


_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>DV Agent 评估报告</title><style>
*{box-sizing:border-box}
body{margin:0 auto;max-width:1380px;padding:2rem clamp(1rem,4vw,4rem);
font:15px/1.55 system-ui,sans-serif;color:#15334a;background:#f3f6f8}
h1{font-size:clamp(24px,4vw,36px);margin:0;border-top:5px solid #00786d;padding-top:1rem}
h2{margin:2rem 0 .3rem;font-size:20px;overflow-wrap:anywhere}h3{margin:.9rem 0 .4rem}
p{color:#496376;margin:.4rem 0 .9rem}
.scroll{overflow:auto;max-height:36rem;border-radius:8px;border:1px solid #dce4e8;margin:.5rem 0}
table{width:100%;border-collapse:collapse;font-size:14px;background:white;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:.5rem .75rem;white-space:nowrap}
th{background:#193c52;color:white;font-weight:500;position:sticky;top:0}
tr:nth-child(even){background:#f1f7fa}tbody tr:hover{background:#def5ed}
td.ok{color:#006654;font-weight:bold}td.bad{color:#ac302c;font-weight:bold}
.bar{display:block;min-width:5rem;border-bottom:3px solid transparent;
background:linear-gradient(to right,#00927f var(--rate),#cad9e1 0) bottom/100% 3px no-repeat border-box}
.results td:nth-child(7){white-space:normal;min-width:18rem;overflow-wrap:anywhere}
details,nav{border:1px solid #d8e2e9;border-radius:12px;margin-top:1rem;background:white;padding:1rem}
summary{cursor:pointer}summary h2{display:inline;font-size:17px}summary p{margin:.25rem 0}
.columns{display:grid;gap:1.25rem;grid-template-columns:repeat(auto-fit,minmax(min(25rem,100%),1fr))}
section{min-width:0}
nav{display:flex;flex-wrap:wrap;gap:.7rem;align-items:center;position:sticky;top:0;z-index:1;background:#e3f1ef}
input,select,button{font:inherit;border:1px solid #99b4bf;border-radius:6px;padding:.35rem .6rem;background:white}
button{background:#00665c;color:white;cursor:pointer}input{max-width:100%}
@media(max-width:720px){nav{position:static}}
@media print{nav{display:none}.scroll{overflow:visible;max-height:none}body{padding:0}}
</style></head><body>"""

_FILTER = """<nav aria-label="筛选公开用例">
<strong>筛选明细</strong><select aria-label="Agent" id="agent"><option value="">全部 Agent</option></select>
<select aria-label="结果" id="status"><option value="">全部结果</option>
<option>失败</option><option>硬失败</option><option>跳过</option><option>通过</option></select>
<input id="query" type="search" aria-label="搜索用例" placeholder="搜索用例或说明">
<button type="button" id="clear">重置</button><output aria-live="polite"></output></nav>"""

_SCRIPT = """<script>
const nav=document.querySelector('nav');
if(nav){
  const rows=Array.from(document.querySelectorAll('.results tbody tr'));
  const agent=nav.querySelector('#agent'), statusFilter=nav.querySelector('#status'), q=nav.querySelector('#query');
  const text=(r,i)=>r.cells[i].textContent;
  for(const name of new Set(rows.map(r=>text(r,0)))) agent.add(new Option(name,name));
  function apply(){
    const query=q.value.toLowerCase().trim();
    let visible=0;
    for(const row of rows){
      row.hidden=(agent.value && text(row,0)!==agent.value) ||
        (statusFilter.value && text(row,2)!==statusFilter.value) ||
        ![text(row,1),text(row,6)].join(' ').toLowerCase().includes(query);
      if(!row.hidden) visible++;
    }
    if(query || agent.value || statusFilter.value){
      for(const d of document.querySelectorAll('details'))
        d.open=!!d.querySelector('.results tbody tr:not([hidden])');
    }
    nav.querySelector('output').textContent='匹配 '+visible+' / '+rows.length;
  }
  nav.addEventListener('input',apply);
  nav.querySelector('#clear').onclick=()=>{agent.value=statusFilter.value=q.value='';apply()};
  apply();
}
</script></body></html>"""


def write(db, root, history=True, key=None):
    """Emit an immutable report set. An explicit experiment takes priority over history."""
    data = _dataset(db, history, key)
    directory = store.location(root) / "reports"
    store.check(directory.resolve() == directory, "unsafe reports directory")
    directory.mkdir(exist_ok=True)
    base = directory / ("evaluation-" + store.uid())
    outputs = {"json": json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
               "md": _render(data, False), "html": _render(data, True)}
    paths = {}
    for kind, content in outputs.items():
        path = base.with_suffix("." + kind)
        with path.open("x", encoding="utf8") as f:
            f.write(content)
        paths[kind] = str(path)
    return paths
