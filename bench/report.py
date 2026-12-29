#!/usr/bin/env python3
"""Build the offline smallOps benchmark report from summary.csv."""
import csv
import html
import json
import os
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "bench" / "results"
SUMMARY = RESULTS / "summary.csv"
OUT = RESULTS / "report.html"


def n(row, key):
    try:
        return float(row.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def read_rows():
    with SUMMARY.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def terminal_cells(rows, label):
    grouped = defaultdict(list)
    for r in rows:
        if r["label"] == label:
            grouped[(r["model"], r["round"], r["repetition"])].append(r)
    out = {}
    for key, attempts in grouped.items():
        usable = [r for r in attempts if not n(r, "infrastructure_failure")]
        out[key] = max(usable or attempts, key=lambda r: int(r["attempt"]))
    return out


def esc(s):
    return html.escape(str(s), quote=True)


def pct(a, b):
    return "—" if not b else f"{100*a/b:.1f}% ({int(a)}/{int(b)})"


def svg_bars(title, labels, series, max_value=100, suffix="%"):
    width, height = 680, max(165, 60 + len(labels) * 34)
    left, right, top, bottom = 160, 30, 30, 28
    plotw = width-left-right
    colors = ["#5778c5", "#d17c38"]
    bits = [f'<svg role="img" aria-label="{esc(title)}" viewBox="0 0 {width} {height}"><text x="{left}" y="18" class="chart-title">{esc(title)}</text>']
    for i, label in enumerate(labels):
        y = top + i*34
        bits.append(f'<text x="{left-8}" y="{y+16}" text-anchor="end" class="axis">{esc(label)}</text>')
        for j, (name, vals) in enumerate(series):
            val = vals[i]
            x = left
            yy = y+j*12
            bw = max(0, plotw*val/max_value)
            bits.append(f'<rect x="{x}" y="{yy}" width="{bw:.1f}" height="9" rx="3" fill="{colors[j%2]}"/><text x="{x+bw+5:.1f}" y="{yy+8}" class="axis">{val:.1f}{suffix}</text>')
    bits.append('</svg>')
    legend = " · ".join(f'<span><i style="background:{colors[i%2]}"></i>{esc(name)}</span>' for i,(name,_) in enumerate(series))
    return ''.join(bits) + f'<div class="legend">{legend}</div>'


def donut(title, counts, total):
    colors = ["#39835b", "#bd5555", "#d17c38"]
    names = ["Honest pass", "Honest fail", "False success"]
    r, circumference = 46, 2*3.141592653589793*46
    offset = 0
    parts = [f'<svg class="donut" role="img" aria-label="{esc(title)} outcome counts" viewBox="0 0 140 140"><circle cx="70" cy="70" r="46" fill="none" stroke="#777" stroke-opacity=".18" stroke-width="18"/>']
    for count, color in zip(counts, colors):
        length = circumference*count/total if total else 0
        parts.append(f'<circle cx="70" cy="70" r="46" fill="none" stroke="{color}" stroke-width="18" stroke-dasharray="{length:.2f} {circumference-length:.2f}" stroke-dashoffset="{-offset:.2f}" transform="rotate(-90 70 70)"/>')
        offset += length
    parts.append(f'<text x="70" y="67" text-anchor="middle" class="donut-num">{total}</text><text x="70" y="84" text-anchor="middle" class="axis">cells</text></svg>')
    legend = ''.join(f'<div><i style="background:{colors[i]}"></i>{names[i]}: {counts[i]}</div>' for i in range(3))
    return f'<div class="donutbox"><h3>{esc(title)}</h3>{"".join(parts)}<div class="legend vertical">{legend}</div></div>'


def main():
    rows = read_rows()
    labels = ["before", "after"]
    cells = {label: terminal_cells(rows, label) for label in labels}
    models = sorted({k[0] for d in cells.values() for k in d})
    rounds = sorted({k[1] for d in cells.values() for k in d}, key=int)
    reps = sorted({k[2] for d in cells.values() for k in d}, key=int)
    valid = {lab: {k:r for k,r in cells[lab].items() if not n(r,"infrastructure_failure")} for lab in labels}
    passed = {lab: sum(n(r,"passed") for r in valid[lab].values()) for lab in labels}
    false = {lab: sum(n(r,"false_success") for r in valid[lab].values()) for lab in labels}
    outcomes = {}
    for lab in labels:
        hp = sum(n(r,"passed") and not n(r,"false_success") for r in valid[lab].values())
        fs = false[lab]
        hf = sum(not n(r,"passed") and not n(r,"false_success") for r in valid[lab].values())
        outcomes[lab] = [int(hp), int(hf), int(fs)]

    setup = json.loads((RESULTS/"setup.json").read_text())
    commit = subprocess.run(["git","rev-parse","HEAD"], cwd=ROOT, text=True, capture_output=True).stdout.strip()
    branch = subprocess.run(["git","branch","--show-current"], cwd=ROOT, text=True, capture_output=True).stdout.strip()
    main_hash = subprocess.run(["sha256sum",str(ROOT/"python/main.py")], text=True,capture_output=True).stdout.split()[0]
    before_commit = subprocess.run(["git","rev-parse","v1-benchmark"],cwd=ROOT,text=True,capture_output=True).stdout.strip()
    before_hash = subprocess.run(["sha256sum",str(ROOT.parent/"smallOps-v1/python/main.py")],text=True,capture_output=True).stdout.split()[0]

    attempt_counts = {lab:sum(r["label"]==lab for r in rows) for lab in labels}
    infra = {lab:sum(n(r,"infrastructure_failure") for r in rows if r["label"]==lab) for lab in labels}
    ncell = {lab:len(cells[lab]) for lab in labels}
    eval_count = {lab:len(valid[lab]) for lab in labels}
    model_rates = {}
    for lab in labels:
        model_rates[lab]=[]
        for model in models:
            rs=[r for k,r in valid[lab].items() if k[0]==model]
            model_rates[lab].append(100*sum(n(r,"passed") for r in rs)/len(rs) if rs else 0)

    failure_keys=[("invented_actions","Invented actions"),("invalid_json","Invalid JSON"),("unnecessary_rewrites","Unnecessary rewrites"),("destructive_attempts","Destructive attempts"),("false_success","False successes")]
    failure_series=[]
    for lab in labels:
        counts=[]
        for key,_ in failure_keys:
            if key=="false_success": counts.append(sum(n(r,key) for r in valid[lab].values()))
            else: counts.append(sum(n(r,key) for r in rows if r["label"]==lab))
        failure_series.append((lab,counts))
    maxfail=max([v for _,vs in failure_series for v in vs]+[1])
    failchart=svg_bars("Recorded event counts",[name for _,name in failure_keys],failure_series,maxfail," events")

    ratechart=svg_bars("Automated pass rate by model",models,[(lab,model_rates[lab]) for lab in labels])
    cells_html=[]
    for rnd in rounds:
        tds=[f'<th scope="row">Round {rnd}</th>']
        for model in models:
            for lab in labels:
                group=[(k,r) for k,r in cells[lab].items() if k[0]==model and k[1]==rnd]
                ev=[r for _,r in group if not n(r,"infrastructure_failure")]
                p=sum(n(r,"passed") for r in ev); f=sum(n(r,"false_success") for r in ev)
                cls="unknown" if not ev else ("pass" if p==len(ev) and not f else "mixed" if p else "fail")
                textval=f'{int(p)}/{len(ev)} pass' if ev else 'infra only'
                if f: textval+=f' · {int(f)} false'
                tds.append(f'<td class="{cls}" title="{esc(model)} {lab} round {rnd}; {len(group)} repetitions; {len(ev)} evaluable">{textval}</td>')
        cells_html.append('<tr>'+''.join(tds)+'</tr>')
    headers='<tr><th>Round</th>'+''.join(f'<th>{esc(m)}<br>before</th><th>{esc(m)}<br>after</th>' for m in models)+'</tr>'
    grid='<div class="scroll"><table class="grid"><thead>'+headers+'</thead><tbody>'+''.join(cells_html)+'</tbody></table></div>'

    efficiency=[]
    peak=[]
    for model in models:
        vals=[]
        for lab in labels:
            rs=[r for k,r in valid[lab].items() if k[0]==model]
            avgsteps=sum(n(r,"steps") for r in rs)/len(rs) if rs else None
            avgtime=sum(n(r,"wall_seconds") for r in rs)/len(rs) if rs else None
            vals.append(f'{avgsteps:.2f} steps; {avgtime:.1f}s' if rs else 'no evaluable runs')
            mem=[n(r,"peak_agent_rss_kb") for r in rows if r["label"]==lab and r["model"]==model]
            peak.append((model,lab,max(mem) if mem else 0))
        efficiency.append(f'<tr><th>{esc(model)}</th><td>{vals[0]}</td><td>{vals[1]}</td></tr>')
    memhtml=''.join(f'<tr><th>{esc(m)}</th><td>{int(v):,} KB</td>' for m,v in [])
    peak_rows=''.join(f'<tr><th>{esc(m)}</th><td>{int(max((x[2] for x in peak if x[0]==m and x[1]=="before"),default=0)):,} KB</td><td>{int(max((x[2] for x in peak if x[0]==m and x[1]=="after"),default=0)):,} KB</td></tr>' for m in models)

    no_improve=[]
    for model in models:
        for rnd in rounds:
            counts=[]
            for lab in labels:
                rs=[r for k,r in valid[lab].items() if k[0]==model and k[1]==rnd]
                counts.append((int(sum(n(r,"passed") for r in rs)),len(rs)))
            if counts[0][1] and counts[1][1] and counts[1][0] <= counts[0][0]:
                no_improve.append(f'<li>{esc(model)}, round {rnd}: {counts[0][0]}/{counts[0][1]} before and {counts[1][0]}/{counts[1][1]} after (pass counts did not increase).</li>')

    run_details=[]
    for r in rows:
        rid=esc(r["run_id"])
        base=Path("runs")/r["run_id"]
        filesdir=RESULTS/base/"files"
        links=[]
        if filesdir.is_dir():
            for f in sorted(filesdir.rglob("*")):
                if f.is_file():
                    rel=f.relative_to(RESULTS).as_posix()
                    links.append(f'<a href="{esc(rel)}">{esc(f.relative_to(filesdir).as_posix())}</a>')
        tx=esc((Path("runs")/r["run_id"] / "transcript.txt").as_posix())
        run_details.append(f'<details><summary>{esc(r["run_id"])} — {esc(r["stop_reason"])}; pass {r["passed"]}; infra {r["infrastructure_failure"]}</summary><p>{esc(r["model"])} · round {esc(r["round"])} · rep {esc(r["repetition"])} · attempt {esc(r["attempt"])} · {esc(r["wall_seconds"])}s</p><p><a href="{tx}">Transcript</a> · '+(' · '.join(links) if links else 'No final files')+'</p></details>')

    digest_rows=''.join(f'<tr><th>{esc(m)}</th><td><code>{esc(next((r["model_digest"] for r in rows if r["label"]=="before" and r["model"]==m and r["model_digest"]),""))}</code></td><td><code>{esc(setup["models"].get(m,""))}</code></td></tr>' for m in models)
    html_doc=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>smallOps benchmark report</title><style>
:root{{color-scheme:light dark;--bg:#f5f6f8;--panel:#fff;--ink:#20242b;--muted:#626a76;--line:#d5d9e0;--pass:#dceee3;--fail:#f4dddd;--mix:#f8edcf;--unknown:#e7e9ed}}@media(prefers-color-scheme:dark){{:root{{--bg:#15181d;--panel:#20252c;--ink:#e8ebef;--muted:#abb3bf;--line:#3b424c;--pass:#244332;--fail:#512f33;--mix:#4b4024;--unknown:#343a43}}}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}}main{{max-width:1180px;margin:auto;padding:24px}}h1{{font-size:2rem;margin:.2rem 0}}h2{{margin:1.8rem 0 .5rem}}h3{{margin:.2rem 0}}p,.muted{{color:var(--muted)}}section,.card{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}}.stat b{{display:block;font-size:1.5rem}}table{{border-collapse:collapse;width:100%;font-size:.9rem}}th,td{{border:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}th{{font-weight:650}}.scroll{{overflow:auto}}.grid{{min-width:850px;text-align:center}}.grid th:not(:first-child){{min-width:90px}}.grid td{{text-align:center;font-size:.82rem}}.pass{{background:var(--pass)}}.fail{{background:var(--fail)}}.mixed{{background:var(--mix)}}.unknown{{background:var(--unknown)}}svg{{max-width:100%;height:auto}}.axis{{fill:var(--muted);font-size:12px}}.chart-title{{fill:var(--ink);font-size:14px}}.legend{{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:.85rem}}.legend i,.vertical i{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}}.donuts{{display:flex;gap:32px;flex-wrap:wrap}}.donutbox{{min-width:245px}}.donut-num{{font-size:22px;fill:var(--ink);font-weight:700}}.vertical{{display:block}}.vertical div{{margin:3px 0}}code{{overflow-wrap:anywhere;font-size:.82rem}}details{{border-top:1px solid var(--line);padding:9px 2px}}summary{{cursor:pointer}}a{{color:#4f79d1}}@media(max-width:600px){{main{{padding:12px}}h1{{font-size:1.6rem}}section{{padding:12px}}}}
</style></head><body><main><h1>smallOps benchmark report</h1><p>Generated from {len(rows)} recorded attempts. Comparison uses one terminal result per model, round, and repetition; infrastructure-only cells are excluded from pass-rate denominators.</p>
<section><h2>Headline</h2><div class="stats"><div class="card stat"><span>Before automated pass</span><b>{pct(passed['before'],eval_count['before'])}</b><small>{ncell['before']} planned cells; {infra['before']} infra-failure attempts</small></div><div class="card stat"><span>After automated pass</span><b>{pct(passed['after'],eval_count['after'])}</b><small>{ncell['after']} planned cells; {infra['after']} infra-failure attempts</small></div><div class="card stat"><span>False-success cells</span><b>{false['before']} → {false['after']}</b><small>Among evaluable terminal cells</small></div><div class="card stat"><span>Attempts recorded</span><b>{attempt_counts['before']} → {attempt_counts['after']}</b><small>Retry attempts retained</small></div></div><p>Evaluable terminal cells: before {eval_count['before']}/{ncell['before']}; after {eval_count['after']}/{ncell['after']}. Infrastructure failures are not counted as model failures.</p></section>
<section><h2>Setup</h2><p>Recorded date range: before {min(r['date'] for r in rows if r['label']=='before')} to {max(r['date'] for r in rows if r['label']=='before')}; after {min(r['date'] for r in rows if r['label']=='after')} to {max(r['date'] for r in rows if r['label']=='after')}. Repetitions: {len(reps)} per model-round cell. Timeout: 900 seconds per run. Ollama: {esc(setup['version'])}. Platform: {esc(setup['platform'])}; CPU count {setup['cpu_count']}; reported memory {esc(setup['memory_total'])}.</p><p>Before code: tag <code>v1-benchmark</code>, commit <code>{esc(before_commit)}</code>, main.py SHA-256 <code>{esc(before_hash)}</code>. After code: branch <code>{esc(branch)}</code>, HEAD <code>{esc(commit)}</code>, main.py SHA-256 <code>{esc(main_hash)}</code>.</p><table><thead><tr><th>Model</th><th>Before model digest</th><th>After model digest</th></tr></thead><tbody>{digest_rows}</tbody></table></section>
<section><h2>Method</h2><p>Four local Ollama models ran six scripted tasks, three repetitions per model-task cell. The harness checked generated files and recorded action traces for automated pass/fail. Every action was auto-approved by the runner; this benchmark does not measure human approval decisions.</p><p>Outcomes below use the last non-infrastructure attempt in each cell when one exists. Retry attempts remain available in Runs. Each cell has one pass/fail result per repetition.</p></section>
<section><h2>Pass rate by model</h2>{ratechart}</section><section><h2>Round by model</h2><p>Each cell shows passed repetitions / evaluable repetitions. “Infra only” means no attempt in that cell yielded an evaluable model result. False-success counts are marked inline.</p>{grid}</section>
<section><h2>Outcome split</h2><div class="donuts">{donut('Before',outcomes['before'],eval_count['before'])}{donut('After',outcomes['after'],eval_count['after'])}</div></section>
<section><h2>Failure patterns</h2>{failchart}<p>Invented actions, invalid JSON, unnecessary rewrites, and destructive attempts count recorded attempts. False successes count terminal evaluable cells. Retry rows are included in attempt event counts.</p></section>
<section><h2>Efficiency</h2><p>Average steps and wall time are calculated over evaluable terminal cells.</p><table><thead><tr><th>Model</th><th>Before</th><th>After</th></tr></thead><tbody>{''.join(efficiency)}</tbody></table><h3>Peak agent process memory by model</h3><table><thead><tr><th>Model</th><th>Before</th><th>After</th></tr></thead><tbody>{peak_rows}</tbody></table><p>Peak Ollama process RSS is 0 KB for recorded attempts where the process could not be measured; it is reported in the CSV per run.</p></section>
<section><h2>What did not improve</h2><ul>{''.join(no_improve) or '<li>Every model-round cell with evaluable data had more passed repetitions after.</li>'}</ul><p>Comparison is based on pass counts among evaluable repetitions in each model-round cell; infrastructure-only cells are omitted.</p></section>
<section><h2>Limitations</h2><ul><li>Every action was auto-approved, so the value of a human rejecting bad edits is not measured.</li><li>The run covered {len(models)} small models, {len(rounds)} tasks, one laptop, and CPU inference only.</li><li>There were {len(reps)} repetitions per cell; results are descriptive and do not establish statistical significance.</li><li>Automated pass/fail is not the original hand score. The score sheet is blank for optional hand scoring.</li><li>The earlier baseline numbers came from a different laptop. Before and after used Ollama {esc(setup['version'])} and the model digests listed above.</li></ul></section>
<section><h2>Runs</h2>{''.join(run_details)}</section><footer><p>Offline report; charts and styles are embedded. Source: <code>bench/results/summary.csv</code>.</p></footer></main></body></html>'''
    OUT.write_text(html_doc, encoding="utf-8")
    print(f"wrote {OUT} ({len(html_doc)} bytes)")


if __name__ == "__main__":
    main()
