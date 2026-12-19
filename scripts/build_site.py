#!/usr/bin/env python3
"""Build the static site for heibon-data into site/ (v2 charts).

- Dataset page: interactive line charts (real counts, axis from 0;
  and indexed 2010=100) with prefecture multi-select.
- Prefecture pages: interactive indexed comparison chart with
  municipality multi-select, per-municipality mini line charts,
  and the full real-count table.
Display rules follow POLICY.md: real counts are the main display,
differences in persons (no percentages for small numbers), no rankings.
"""
import csv, os, html, shutil, json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
DATA = os.path.join(ROOT, "datasets", "births-municipality", "data.csv")
AREAS = os.path.join(ROOT, "reference", "areas.csv")
YEARS = list(range(2010, 2026))

CSS = """
:root{--ink:#22252a;--mut:#5c6470;--line:#d9dde3;--acc:#2f5d3a;--bg:#fff;--soft:#f4f6f4}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Hiragino Kaku Gothic ProN","Yu Gothic UI",sans-serif;color:var(--ink);background:var(--bg);line-height:1.7}
.wrap{max-width:1060px;margin:0 auto;padding:0 16px 64px}
header.site{border-bottom:1px solid var(--line);margin-bottom:24px}
header.site .wrap{padding-top:18px;padding-bottom:12px}
.site-name{font-size:20px;font-weight:700}
.site-name a{color:var(--ink);text-decoration:none}
.site-sub{color:var(--mut);font-size:13px}
nav.crumbs{font-size:13px;color:var(--mut);margin:8px 0 16px}
nav.crumbs a{color:var(--acc)}
h1{font-size:24px;margin:8px 0 4px}
h2{font-size:18px;margin:32px 0 8px;border-left:4px solid var(--acc);padding-left:8px}
p.lede{color:var(--mut)}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid var(--line);padding:4px 6px;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
thead th{background:var(--soft)}
.tblwrap{overflow-x:auto;margin:12px 0}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;margin:12px 0}
.card{border:1px solid var(--line);border-radius:8px;padding:8px 10px}
.card .nm{font-size:13px;font-weight:600}
.card .big{font-size:17px;font-weight:700}
.card .diff{font-size:12px;color:var(--mut)}
.note{background:var(--soft);border-radius:8px;padding:10px 14px;font-size:13px;margin:16px 0}
footer.site{border-top:1px solid var(--line);margin-top:40px;font-size:12px;color:var(--mut)}
a{color:var(--acc)}
.small{font-size:12px;color:var(--mut)}
.picker{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:10px 0;max-height:180px;overflow-y:auto;font-size:13px}
.picker label{display:inline-block;margin:2px 10px 2px 0;white-space:nowrap;cursor:pointer}
.legend{font-size:12px;margin:6px 0}
.legend span{display:inline-block;margin-right:12px}
.charttip{position:fixed;display:none;background:#22252a;color:#fff;padding:5px 9px;border-radius:4px;font-size:12px;pointer-events:none;z-index:60;max-width:78vw}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:middle}
"""

JS = """
const PALETTE=["#0072B2","#D55E00","#009E73","#E69F00","#CC79A7","#56B4E9","#332288","#88CCEE","#AA4499","#999933","#DDCC77","#44AA99"];
function makeColorFor(){const m={};return function(k){if(!(k in m)){m[k]=PALETTE[Object.keys(m).length%PALETTE.length];}return m[k];};}
function niceAxis(target){
  const steps=[1,2,2.5,5,10];
  let pow=1;
  while(true){
    for(const s of steps){const step=s*pow;const n=Math.ceil(target/step);if(n<=6&&n>=3){return {max:step*n,step:step};}}
    pow*=10;
  }
}
function showTip(e,text){
  const t=document.getElementById('charttip');if(!t)return;
  t.textContent=text;t.style.display='block';
  t.style.left=(e.clientX+12)+'px';t.style.top=(e.clientY+12)+'px';
}
function hideTip(){const t=document.getElementById('charttip');if(t)t.style.display='none';}
function drawLines(el, items, opts){
  const W=680,H=opts.h||210,padL=66,padB=24,padT=10,padR=12;
  const all=items.flatMap(it=>it.values.map((v,i)=>({v:v,y:YEARS[i]}))).filter(p=>p.v!=null);
  if(!all.length){el.innerHTML="";return;}
  let rawMax=Math.max(...all.map(p=>p.v));
  let target=opts.fixedMax?opts.fixedMax:(opts.base100?Math.max(100,rawMax):rawMax*1.02);
  const ax=niceAxis(target);
  let maxV=ax.max;
  const minV=0;
  const X=i=>padL+i*(W-padL-padR)/(YEARS.length-1);
  const Y=v=>padT+(maxV-v)/(maxV-minV)*(H-padT-padB);
  let s=`<svg width="100%" viewBox="0 0 ${W} ${H}" role="img">`;
  for(let v=0;v<=maxV+0.001;v+=ax.step){const y=Y(v);
    s+=`<line x1="${padL}" y1="${y}" x2="${W-padR}" y2="${y}" stroke="#e3e7ec"/>`;
    s+=`<text x="${padL-6}" y="${y+4}" font-size="11" fill="#5c6470" text-anchor="end">${opts.fmt?opts.fmt(v):Math.round(v).toLocaleString()}</text>`;}
  if(opts.base100){const y=Y(100);
    s+=`<line x1="${padL}" y1="${y}" x2="${W-padR}" y2="${y}" stroke="#595959" stroke-width="1.4"/>`;
    s+=`<text x="${padL-6}" y="${y+4}" font-size="11" font-weight="bold" fill="#22252a" text-anchor="end">100</text>`;}
  YEARS.forEach((yr,i)=>{s+=`<text x="${X(i)}" y="${H-6}" font-size="10" fill="#5c6470" text-anchor="middle">${yr}</text>`;});
  items.forEach((it,idx)=>{
    const col=it.color||PALETTE[idx%PALETTE.length];
    const pts=it.values.map((v,i)=>v==null?null:`${X(i).toFixed(1)},${Y(Math.min(v,maxV)).toFixed(1)}`).filter(Boolean).join(" ");
    s+=`<polyline fill="none" stroke="${col}" stroke-width="2" points="${pts}"/>`;
    it.values.forEach((v,i)=>{if(v!=null){const yy=Y(Math.min(v,maxV));if(v>maxV){s+=`<text x="${X(i)}" y="${yy-5}" font-size="11" fill="${col}" text-anchor="middle">▲</text>`;}
      let tip;
      if(it.raw&&it.raw[i]!=null){const r0=it.raw[0];const d=it.raw[i]-r0;
        tip=`${it.name} ${YEARS[i]}年: ${it.raw[i].toLocaleString()}人（2010年から${d>=0?'+':''}${d.toLocaleString()}人、指数 ${v}）`;}
      else{tip=`${it.name} ${YEARS[i]}年: ${opts.fmt?opts.fmt(v):v.toLocaleString()}${opts.base100?'':'人'}`;}
      s+=`<circle cx="${X(i)}" cy="${yy}" r="4" fill="${col}" data-tip="${tip}" onmousemove="showTip(event,this.dataset.tip)" onmouseleave="hideTip()"><title>${tip}</title></circle>`;}});
  });
  s+="</svg>";
  el.innerHTML=s;
  const lg=document.getElementById(el.id+"-legend");
  if(lg){lg.innerHTML=items.map((it,idx)=>`<span><span class="sw" style="background:${it.color||PALETTE[idx%PALETTE.length]}"></span>${it.name}</span>`).join("");}
}
function indexed(values){
  const b=values[0];
  if(b==null||b===0)return values.map(()=>null);
  return values.map(v=>v==null?null:Math.round(v/b*1000)/10);
}
"""

def esc(s): return html.escape(str(s), quote=True)

def load_rows():
    with open(DATA, encoding="utf-8") as f:
        return list(csv.DictReader(f))

def load_master():
    m = {}
    with open(AREAS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            m[r["area_code"]] = r
    return m

def mini_line(series, w=230, h=64):
    vals = [v for _, v in series if v is not None]
    if not vals:
        return '<span class="small">公表値なし</span>'
    mx = max(vals) or 1
    n = len(series)
    padL = 36
    pts = []
    for i, (y, v) in enumerate(series):
        if v is None: continue
        x = padL + i * (w - padL - 4) / (n - 1)
        yy = 12 + (mx - v) / mx * (h - 28)
        pts.append((x, yy, y, v))
    p = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">']
    p.append(f'<line x1="{padL}" y1="{h-16}" x2="{w-4}" y2="{h-16}" stroke="#e3e7ec"/>')
    p.append(f'<text x="{padL-3}" y="15" font-size="9" fill="#5c6470" text-anchor="end">{mx:,}</text>')
    p.append(f'<text x="{padL-3}" y="{h-13}" font-size="9" fill="#5c6470" text-anchor="end">0</text>')
    p.append(f'<text x="{padL}" y="{h-2}" font-size="9" fill="#5c6470">2010</text>')
    p.append(f'<text x="{w-4}" y="{h-2}" font-size="9" fill="#5c6470" text-anchor="end">2025</text>')
    p.append('<polyline fill="none" stroke="#0072B2" stroke-width="1.6" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts) + '"/>')
    for x, y, yr, v in pts:
        tip = f"{yr}年 {v:,}人"
        p.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="#0072B2" data-tip="{tip}" onmousemove="showTip(event,this.dataset.tip)" onmouseleave="hideTip()"><title>{tip}</title></circle>')
    if pts:
        fx, fy, _, fv = pts[0]
        lx, ly, _, lv = pts[-1]
        p.append(f'<text x="{fx:.0f}" y="{max(9, fy-4):.0f}" font-size="9" font-weight="bold" fill="#22252a">{fv:,}</text>')
        p.append(f'<text x="{lx:.0f}" y="{max(9, ly-4):.0f}" font-size="9" font-weight="bold" fill="#22252a" text-anchor="end">{lv:,}</text>')
    p.append("</svg>")
    return "".join(p)

def nice_axis_py(target):
    pow10 = 1
    while True:
        for s in (1, 2, 2.5, 5, 10):
            step = s * pow10
            n = -(-target // step) if step >= 1 else 0
            if 3 <= n <= 6:
                return step * n, step
        pow10 *= 10


def line_svg_simple(series, w=680, h=190, color="#0072B2"):
    vals = [v for _, v in series if v is not None]
    if not vals: return ""
    mx, step = nice_axis_py(max(vals) * 1.02)
    padL, padB, padT, padR = 64, 22, 10, 12
    n = len(series)
    def X(i): return padL + i * (w - padL - padR) / (n - 1)
    def Y(v): return padT + (mx - v) / mx * (h - padT - padB)
    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    v = 0
    while v <= mx + 0.001:
        y = Y(v)
        p.append(f'<line x1="{padL}" y1="{y:.0f}" x2="{w-padR}" y2="{y:.0f}" stroke="#e3e7ec"/>')
        p.append(f'<text x="{padL-6}" y="{y+4:.0f}" font-size="11" fill="#5c6470" text-anchor="end">{round(v):,}</text>')
        v += step
    for i, (yr, v) in enumerate(series):
        p.append(f'<text x="{X(i):.0f}" y="{h-4}" font-size="10" fill="#5c6470" text-anchor="middle">{yr}</text>')
    pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, (yr, v) in enumerate(series) if v is not None)
    p.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{pts}"/>')
    for i, (yr, v) in enumerate(series):
        if v is not None:
            tip = f"{yr}年 {v:,}人"
            p.append(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="4" fill="{color}" data-tip="{tip}" onmousemove="showTip(event,this.dataset.tip)" onmouseleave="hideTip()"><title>{tip}</title></circle>')
    p.append("</svg>")
    return "".join(p)


def diff_bars(series, w=680, h=130, color="#0072B2"):
    diffs = [(series[i][0], series[i][1] - series[i-1][1]) for i in range(1, len(series))
             if series[i][1] is not None and series[i-1][1] is not None]
    if not diffs: return ""
    mx, _step = nice_axis_py(max(abs(d) for _, d in diffs))
    padL, padR, padT, padB = 56, 12, 8, 20
    mid = padT + (h - padT - padB) / 2
    bw = (w - padL - padR) / len(diffs)
    def Y(d): return mid - d / mx * (h - padT - padB) / 2
    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    p.append(f'<text x="{padL-6}" y="{Y(mx)+4:.0f}" font-size="10" fill="#5c6470" text-anchor="end">+{round(mx):,}</text>')
    p.append(f'<text x="{padL-6}" y="{Y(-mx)+4:.0f}" font-size="10" fill="#5c6470" text-anchor="end">-{round(mx):,}</text>')
    for i, (yr, d) in enumerate(diffs):
        x = padL + i * bw + 1.5
        y0, y1 = (Y(d), mid) if d >= 0 else (mid, Y(d))
        tip = f"{yr}年 前年差 {d:+,}人"
        p.append(f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw-3:.1f}" height="{max(1.5, y1-y0):.1f}" fill="{color}" data-tip="{tip}" onmousemove="showTip(event,this.dataset.tip)" onmouseleave="hideTip()"><title>{tip}</title></rect>')
        p.append(f'<text x="{x + (bw-3)/2:.0f}" y="{h-4}" font-size="9" fill="#5c6470" text-anchor="middle">{yr}</text>')
    p.append(f'<line x1="{padL}" y1="{mid}" x2="{w-padR}" y2="{mid}" stroke="#595959" stroke-width="1.2"/>')
    p.append("</svg>")
    return "".join(p)


DIST_BINS = [(0, 0, "0人"), (1, 9, "1〜9人"), (10, 49, "10〜49人"), (50, 99, "50〜99人"),
             (100, 499, "100〜499人"), (500, 999, "500〜999人"), (1000, 4999, "1,000〜4,999人"), (5000, 10**9, "5,000人以上")]

def dist_chart(c10, c25, w=680):
    mx = max(max(c10), max(c25)) or 1
    rowh, gap = 17, 7
    h = len(DIST_BINS) * (rowh * 2 + gap) + 26
    padL, padR = 92, 52
    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    y = 4
    for bi, (a, b, lab) in enumerate(DIST_BINS):
        p.append(f'<text x="{padL-8}" y="{y+rowh+2}" font-size="11" fill="#22252a" text-anchor="end">{lab}</text>')
        for k, (cnt, col) in enumerate(((c10[bi], "#8fb8d8"), (c25[bi], "#0072B2"))):
            yy = y + k * rowh
            bw = cnt / mx * (w - padL - padR)
            tip = f"{lab}: {cnt}か所"
            p.append(f'<rect x="{padL}" y="{yy}" width="{bw:.0f}" height="{rowh-3}" fill="{col}" data-tip="{tip}" onmousemove="showTip(event,this.dataset.tip)" onmouseleave="hideTip()"><title>{tip}</title></rect>')
            p.append(f'<text x="{padL+bw+5:.0f}" y="{yy+rowh-4}" font-size="11" fill="#22252a">{cnt}</text>')
        y += rowh * 2 + gap
    p.append(f'<text x="{padL}" y="{h-4}" font-size="10" fill="#5c6470">薄い青＝2010年、青＝2025年</text>')
    p.append("</svg>")
    return "".join(p)


def scatter_svg(points, w=680, h=300):
    """points: (x=2010 value log10, y=index2025, label)."""
    import math
    xs = [p[0] for p in points]; ys = [p[1] for p in points if p[1] is not None]
    if not ys: return ""
    xlo, xhi = 0, max(xs) * 1.05
    ylo, yhi = 0, max(110, max(ys) * 1.05)
    X = lambda v: 52 + (v - xlo) / (xhi - xlo) * (w - 66)
    Y = lambda v: 10 + (yhi - v) / (yhi - ylo) * (h - 44)
    s = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    for gv in (50, 100):
        s.append(f'<line x1="52" y1="{Y(gv):.0f}" x2="{w-14}" y2="{Y(gv):.0f}" stroke="#e3e7ec"/>')
        s.append(f'<text x="46" y="{Y(gv)+4:.0f}" font-size="11" fill="#5c6470" text-anchor="end">{gv}</text>')
    for xv, lab in ((1, "10"), (2, "100"), (3, "1,000"), (4, "10,000"), (5, "100,000")):
        if xv <= xhi:
            s.append(f'<text x="{X(xv):.0f}" y="{h-8}" font-size="10" fill="#5c6470" text-anchor="middle">{lab}</text>')
    s.append(f'<line x1="52" y1="{Y(100):.0f}" x2="{w-14}" y2="{Y(100):.0f}" stroke="#b3541e" stroke-dasharray="4 3"/>')
    for x, y, lab in points:
        if y is None: continue
        s.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="3.2" fill="#2f5d3a" opacity="0.75"><title>{esc(lab)}</title></circle>')
    s.append(f'<text x="52" y="{h-22}" font-size="11" fill="#5c6470">横軸: 2010年の出生数（人、対数目盛）／縦軸: 2025年の指数（2010年=100）</text>')
    s.append("</svg>")
    return "".join(s)

def page(title, body, depth=0, script=""):
    rel = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | 平凡生活データ</title>
<link rel="stylesheet" href="{rel}style.css"></head><body>
<header class="site"><div class="wrap"><div class="site-name"><a href="{rel}index.html">平凡生活データ</a></div>
<div class="site-sub">市区町村別の公表データを、実数のまま、出典と一緒に置く場所です。</div></div></header>
<div class="wrap">{body}
<div id="charttip" class="charttip"></div>
<footer class="site"><div>データの正本は GitHub リポジトリ <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a> です（CC BY 4.0、出典明記で利用可）。このサイトはその表示用です。</div></footer>
</div>{script}</body></html>"""

def main():
    rows = load_rows()
    master = load_master()
    by, meta = {}, {}
    for r in rows:
        v = int(r["value"]) if r["value"] != "" else None
        by[(r["area_code"], int(r["year"]))] = (v, r["status"])
        meta[r["area_code"]] = (r["area_name"], r["pref_name"], r["area_type"])
    prefs = sorted([c for c, m in meta.items() if m[2] == "prefecture"])
    os.makedirs(os.path.join(SITE, "datasets", "births", "pref"), exist_ok=True)
    os.makedirs(os.path.join(SITE, "data"), exist_ok=True)
    os.makedirs(os.path.join(SITE, "about"), exist_ok=True)
    with open(os.path.join(SITE, "style.css"), "w", encoding="utf-8") as f:
        f.write(CSS)
    shutil.copy(DATA, os.path.join(SITE, "data", "births-municipality.csv"))
    shutil.copy(AREAS, os.path.join(SITE, "data", "areas.csv"))

    def series_of(code):
        return [by.get((code, y), (None, ""))[0] for y in YEARS]

    total_series = [sum(by.get((c, y), (None,))[0] or 0 for c in prefs) for y in YEARS]

    # ---------- prefecture pages ----------
    pref_table_rows = []
    for pc in prefs:
        pname = meta[pc][0]
        codes = [c for c, m in meta.items()
                 if m[1] == pname and m[2] in ("city", "town", "village", "special_ward", "designated_city")]
        codes.sort()
        mdata = {}
        for c in codes:
            mdata[c] = {"name": meta[c][0], "values": series_of(c),
                        "small": (series_of(c)[0] is not None and series_of(c)[0] < 10)}
        eligible = [c for c in codes if (series_of(c)[0] or 0) >= 50]
        ineligible = [c for c in codes if c not in eligible]
        def idx_max(c):
            s = series_of(c)
            if not s[0]: return 0
            return max((v / s[0] * 100) for v in s if v is not None)
        page_max = 110
        if eligible:
            page_max = min(300, max(110, -(-int(max(idx_max(c) for c in eligible)) // 10) * 10))
        # defaults: prefecture total + 3 largest eligible municipalities in 2025
        ranked = sorted(eligible, key=lambda c: (series_of(c)[-1] or -1), reverse=True)[:3]
        checks = "".join(
            f'<label><input type="checkbox" class="mpick" value="{c}"{" checked" if c in ranked else ""}> {esc(meta[c][0])}</label>'
            for c in eligible)
        cards, trows = [], []
        for c in codes:
            name = meta[c][0]
            series = [(y, by.get((c, y), (None, ""))[0]) for y in YEARS]
            latest, prev = series[-1][1], series[-2][1]
            diff = ""
            if latest is not None and prev is not None:
                d = latest - prev
                diff = f"前年から {'+' if d > 0 else ''}{d}人"
            hist = "" if c in master else "（当時の自治体）"
            cards.append(f'<div class="card"><div class="nm">{esc(name)}{hist}</div>{mini_line(series)}'
                         f'<div class="big">{latest if latest is not None else "―"} 人 <span class="small">（2025年）</span></div>'
                         f'<div class="diff">{esc(diff)}</div></div>')
            cells = "".join(f"<td>{by.get((c, y), (None, ''))[0] if by.get((c, y), (None, ''))[0] is not None else '―'}</td>" for y in YEARS)
            trows.append(f"<tr><td>{esc(name)}{hist}</td>{cells}</tr>")
        head = "".join(f"<th>{y}</th>" for y in YEARS)
        ptotal = {"name": pname + "（合計）", "values": series_of(pc)}
        pseries = [(y, by.get((pc, y), (None, ""))[0]) for y in YEARS]
        inelig_note = ""
        if ineligible:
            names = "、".join(meta[c][0] for c in ineligible)
            inelig_note = (f'<div class="note">次の{len(ineligible)}自治体は、2010年の出生数が50人未満のため、指数のグラフには入れていません'
                           f'（もとの数が小さいと、1〜2人の増減で指数が大きく振れてしまうためです。実数は下のカードと表でそのまま見られます）: {esc(names)}</div>')
        script = f"""<script>{JS}
const YEARS={json.dumps(YEARS)};
const MDATA={json.dumps(mdata, ensure_ascii=False)};
const PTOTAL={json.dumps(ptotal, ensure_ascii=False)};
const colorFor=makeColorFor();
function redrawPref(){{
  const sel=[...document.querySelectorAll('.mpick:checked')].map(e=>e.value);
  const items=[{{name:PTOTAL.name,values:indexed(PTOTAL.values),raw:PTOTAL.values,color:"#595959"}}];
  sel.forEach(c=>items.push({{name:MDATA[c].name,values:indexed(MDATA[c].values),raw:MDATA[c].values,color:colorFor(c)}}));
  drawLines(document.getElementById('prefchart'),items,{{base100:true,fixedMax:120,fmt:v=>Math.round(v)}});
}}
document.querySelectorAll('.mpick').forEach(e=>e.addEventListener('change',redrawPref));
redrawPref();
</script>"""
        body = f"""<nav class="crumbs"><a href="../../../index.html">トップ</a> ＞ <a href="../index.html">出生数</a> ＞ {esc(pname)}</nav>
<h1>{esc(pname)}の出生数</h1>
<p class="lede">人口動態調査（確定数）による、{esc(pname)}の市区町村ごとの出生数です。政令指定都市は市を1つとして数え、区ごとの数は含みません。小さい自治体も、実数をそのまま載せています。</p>
<h2>{esc(pname)}全体の推移（実数）</h2>
{line_svg_simple(pseries)}
<p class="small">前年との差（人）:</p>
{diff_bars(pseries)}
<h2>県内の変化を比べる（2010年を100とした指数）</h2>
<p class="small">自治体を選ぶと、2010年を100とした指数の折れ線が重なります。大きさの違う自治体どうしで「減り方の速さ」を比べるためのグラフです。縦軸は全国・全県で共通（20刻み、上限120）で、自治体を選び直しても変わりません。120を超える年は上端に▲で示します（点にカーソルを合わせると実数と指数が出ます）。実数は上のグラフと下のカード・表で見てください。</p>
<div class="picker">{checks}</div>
<div id="prefchart"></div><div class="legend" id="prefchart-legend"></div>
{inelig_note}
<h2>市区町村ごとの推移（グラフ）</h2>
<p class="small">各カードの縦軸は、その自治体の最大値に合わせています（いずれも0から始まります）。カードごとに目盛が違うので、高さではなく形と数字で読んでください。</p>
<div class="cards">{''.join(cards)}</div>
<h2>市区町村ごとの出生数（表）</h2>
<div class="tblwrap"><table><thead><tr><th>市区町村</th>{head}</tr></thead><tbody>{''.join(trows)}</tbody></table></div>
<div class="note">「―」は、その年の公表値がないことを示します（0人とは別です）。0人の場合は「0」と表示します。合併などで当時の自治体名のまま載せている行には（当時の自治体）と付けています。</div>
<p class="small">出典: 厚生労働省「人口動態調査」確定数（e-Stat経由）。データ: <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a></p>"""
        with open(os.path.join(SITE, "datasets", "births", "pref", pc + ".html"), "w", encoding="utf-8") as f:
            f.write(page(f"{pname}の出生数", body, depth=3, script=script))
        v10 = by.get((pc, 2010), (None,))[0]; v25 = by.get((pc, 2025), (None,))[0]
        d = (v25 - v10) if (v10 is not None and v25 is not None) else None
        pref_table_rows.append(f"<tr><td><a href='pref/{pc}.html'>{esc(pname)}</a></td><td>{v10:,}</td><td>{v25:,}</td><td>{('%+d' % d) if d is not None else '―'}</td></tr>")

    # ---------- dataset page ----------
    pdata = {c: {"name": meta[c][0], "values": series_of(c)} for c in prefs}
    mun_codes = [c for c, m in meta.items() if m[2] != "prefecture"]
    def dist_counts(year):
        out = []
        for a, b, _ in DIST_BINS:
            out.append(sum(1 for c in mun_codes
                           if (v := by.get((c, year), (None,))[0]) is not None and a <= v <= b))
        return out
    dc10, dc25 = dist_counts(2010), dist_counts(2025)
    total_pairs = list(zip(YEARS, total_series))
    checks = "".join(f'<label><input type="checkbox" class="ppick" value="{c}"> {esc(meta[c][0])}</label>' for c in prefs)
    script = f"""<script>{JS}
const YEARS={json.dumps(YEARS)};
const PDATA={json.dumps(pdata, ensure_ascii=False)};
const TOTAL={json.dumps(total_series)};
drawLines(document.getElementById('dschart'),[{{name:"47都道府県の合計",values:TOTAL,color:"#595959"}}],{{fmt:v=>Math.round(v).toLocaleString()}});
const colorFor=makeColorFor();
function redrawDs(){{
  const sel=[...document.querySelectorAll('.ppick:checked')].map(e=>e.value);
  const b=[{{name:"47都道府県の合計",values:indexed(TOTAL),raw:TOTAL,color:"#595959"}}];
  sel.forEach(c=>{{b.push({{name:PDATA[c].name,values:indexed(PDATA[c].values),raw:PDATA[c].values,color:colorFor(c)}});}});
  drawLines(document.getElementById('dsindex'),b,{{base100:true,fixedMax:110,fmt:v=>Math.round(v)}});
}}
document.querySelectorAll('.ppick').forEach(e=>e.addEventListener('change',redrawDs));
redrawDs();
</script>"""
    body = f"""<nav class="crumbs"><a href="../../index.html">トップ</a> ＞ 出生数</nav>
<h1>市区町村別の出生数（2010〜2025年）</h1>
<p class="lede">厚生労働省「人口動態調査」の確定数から、市区町村ごとの出生数を16年分集めたデータセットです。人口の少ない自治体も含め、公表された実数をそのまま載せています。</p>
<h2>出生数の推移（47都道府県の合計、実数）</h2>
<div id="dschart"></div><div class="legend" id="dschart-legend"></div>
<p class="small">前年との差（人）:</p>
{diff_bars(total_pairs)}
<div class="note">合計は47都道府県の値の合計です。原表の「全国」値とは年によって9〜125人の差があります（差の内訳は原典で確認できていないため、ここでは合計の方を使い、そのことを明記しています）。都道府県ごとの実数は、下の表と各都道府県のページで見てください（実数のグラフに都道府県を重ねると、人口の小さい県の線が読めなくなるため、重ね描きは指数のグラフだけにしています）。</div>
<h2>市区町村の大きさの分布</h2>
<p class="small">その年の出生数の規模ごとに、市区町村の数を数えたものです。2025年に出生数が10人未満だった市区町村は{dc25[0]+dc25[1]}か所で、2010年の{dc10[0]+dc10[1]}か所から増えています。数える単位は各年の市区町村（政令指定都市は区）で、合併や区の再編のため、自治体の総数は年によって変わります。</p>
{dist_chart(dc10, dc25)}
<h2>減り方の速さを比べる（2010年を100とした指数）</h2>
<p class="small">都道府県にチェックを入れると、47都道府県の合計（灰色）に重ねて表示します。実数の大きさではなく、変化の速さを比べるためのグラフです。実数とあわせて見てください。</p>
<div class="picker">{checks}</div>
<div id="dsindex"></div><div class="legend" id="dsindex-legend"></div>
<p class="small">縦軸は20刻みの目盛で、上限は120に固定しています（東京都が2015年に104.7まで上がるなど、一時的に100を超える都道府県があるため）。100の線を太く示しています。</p>
<h2>都道府県から見る</h2>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>2010年</th><th>2025年</th><th>増減（人）</th></tr></thead><tbody>{''.join(pref_table_rows)}</tbody></table></div>
<h2>データについて</h2>
<p>定義: このデータセットの出生数は、人口動態調査の確定数で、日本において発生した日本人の出生です（日本における外国人の出生などは含まれません）。都道府県・市区町村への割り振りは、出生した医療機関の所在地ではなく、子の住所によります。詳しい定義と注意点は、リポジトリのデータセット説明をご覧ください。</p>
<p>ダウンロード: <a href="../../data/births-municipality.csv">births-municipality.csv</a>（縦持ち形式、31,554行）／ 正本: <a href="https://github.com/bon-taira/heibon-data/tree/main/datasets/births-municipality">GitHub のデータセットフォルダ</a>（原ファイルは Release v1.0.0 に収録）</p>
<p>ライセンス: このデータセット（平凡生活による加工部分）は CC BY 4.0 です。出典として「厚生労働省 人口動態調査（確定数）を、平凡生活が整理」のように元の統計と加工の両方を明記してください。</p>
<p class="small">検証: 47都道府県×16年＝752件すべてで、市区町村の合計が原表の都道府県合計と一致することを確認済みです。</p>"""
    with open(os.path.join(SITE, "datasets", "births", "index.html"), "w", encoding="utf-8") as f:
        f.write(page("市区町村別の出生数", body, depth=2, script=script))

    # ---------- top / about (unchanged structure) ----------
    body = """<h1>市区町村別の公表データ置き場</h1>
<p class="lede">国の統計（e-Statなど）で公表されている市区町村別のデータを、1データセットずつ丁寧に集めて、実数のまま置いていく場所です。小さな自治体の小さな数字も、まとめて消したりせず、そのまま見られるようにします。</p>
<h2>データセット</h2>
<div class="cards"><div class="card"><div class="nm"><a href="datasets/births/index.html">市区町村別の出生数</a></div>
<div class="small">人口動態調査（確定数）2010〜2025年・全市区町村・31,554行</div></div>
<div class="card"><div class="nm"><a href="datasets/facilities/index.html">市区町村別の就学前・小学校</a></div>
<div class="small">保育利用者数・待機児童数（2015〜2026年度）、小学校在籍者数（2010〜2025年）・全市区町村</div></div></div>
<h2>やり方</h2>
<p>データの正本はCSVファイルで、<a href="https://github.com/bon-taira/heibon-data">GitHubリポジトリ</a>に置いています（このサイトはその表示用です）。すべての数字に出典・定義・更新情報を付け、訂正したときは履歴を残します。詳しくは<a href="about/index.html">このサイトについて・編集方針</a>をご覧ください。</p>"""
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as f:
        f.write(page("トップ", body, depth=0))

    body = """<nav class="crumbs"><a href="../index.html">トップ</a> ＞ このサイトについて</nav>
<h1>このサイトについて・編集方針</h1>
<h2>何をする場所か</h2>
<p>国の統計などの公表データを、市区町村別に整理して置く場所です。記事ではなく「データが置いてある場所」を目指し、1データセットずつ増やしていきます。</p>
<h2>編集方針</h2>
<p>・データの正本はCSVとし、GitHubリポジトリ（bon-taira/heibon-data）で公開します。APIの提供終了でデータが見られなくなる事態を避けるためです。<br>
・合併前の自治体の値は、当時の自治体のまま残します。現在の境界に合わせた合算は「参考系列」として区別します。<br>
・訂正した場合は、どの値を・何から何へ・なぜ直したかを履歴に残します。</p>
<h2>小さい数字の扱い</h2>
<p>・単年の実数を主役にします。5年合計や移動平均で実数が見えなくなる見せ方はしません。<br>
・変化は割合（％）ではなく、人数の差で示します。前年が20人未満の自治体では、割合は計算も表示もしません。<br>
・0人は「0」と明示し、公表されていない・不明・対象外とは区別します。<br>
・順位付け（ランキング）はしません。自動生成の文章で「急増」「激減」「倍増」のような言葉は使いません。</p>
<h2>ライセンスと引用</h2>
<p>このサイトのデータセット（加工部分）は CC BY 4.0 で公開します。引用の際は、元の統計名と「平凡生活が整理したもの」であることの両方を明記してください。恒久的な引用先としては、このサイトのURLではなく、GitHubリポジトリと各Releaseを使ってください。</p>
<h2>運営</h2>
<p>平凡生活（平 ぼん）が個人で運営しています。</p>"""
    with open(os.path.join(SITE, "about", "index.html"), "w", encoding="utf-8") as f:
        f.write(page("このサイトについて・編集方針", body, depth=1))
    print("built v2:", sum(len(files) for _, _, files in os.walk(SITE)), "files")

if __name__ == "__main__":
    main()
