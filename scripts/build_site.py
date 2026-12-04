#!/usr/bin/env python3
"""Build the static site for heibon-data into site/.

Reads datasets/births-municipality/data.csv and reference/areas.csv.
No external dependencies. Charts are inline SVG generated here.
Display rules follow POLICY.md: real counts are the main display,
differences in persons (no percentages), no rankings.
"""
import csv, os, html, shutil, collections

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
footer.site .wrap{padding-top:14px}
a{color:var(--acc)}
.small{font-size:12px;color:var(--mut)}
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

def bars_svg(series, w=230, h=46):
    """series: list of (year, value or None). Simple bar chart, axis from 0."""
    vals = [v for _, v in series if v is not None]
    if not vals:
        return '<span class="small">公表値なし</span>'
    mx = max(vals) or 1
    n = len(series)
    bw = w / n
    parts = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">']
    for i, (y, v) in enumerate(series):
        if v is None: continue
        bh = max(1.0, (v / mx) * (h - 4))
        parts.append(f'<rect x="{i*bw+0.5:.1f}" y="{h-bh:.1f}" width="{bw-1:.1f}" height="{bh:.1f}" fill="#2f5d3a" opacity="0.85"><title>{y}年 {v}人</title></rect>')
    parts.append("</svg>")
    return "".join(parts)

def line_svg(series, w=680, h=190):
    vals = [v for _, v in series if v is not None]
    mx, mn = max(vals), min(vals)
    pad = (mx - mn) * 0.15 or 1
    hi, lo = mx + pad, max(0, mn - pad)
    n = len(series)
    pts = []
    for i, (y, v) in enumerate(series):
        x = 34 + i * (w - 48) / (n - 1)
        yy = 8 + (hi - v) / (hi - lo) * (h - 34)
        pts.append((x, yy, y, v))
    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    p.append(f'<line x1="34" y1="{h-26}" x2="{w-14}" y2="{h-26}" stroke="#d9dde3"/>')
    p.append(f'<text x="2" y="{8+ (hi-mx)/(hi-lo)*(h-34) +4:.0f}" font-size="11" fill="#5c6470">{mx:,}</text>')
    p.append(f'<text x="2" y="{8+ (hi-mn)/(hi-lo)*(h-34) +4:.0f}" font-size="11" fill="#5c6470">{mn:,}</text>')
    p.append('<polyline fill="none" stroke="#2f5d3a" stroke-width="2" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts) + '"/>')
    for x, y, yr, v in pts:
        p.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#2f5d3a"><title>{yr}年 {v:,}人</title></circle>')
        p.append(f'<text x="{x:.1f}" y="{h-8}" font-size="10" fill="#5c6470" text-anchor="middle">{yr}</text>')
    p.append("</svg>")
    return "".join(p)

def page(title, body, depth=0):
    rel = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | 平凡生活データ</title>
<link rel="stylesheet" href="{rel}style.css"></head><body>
<header class="site"><div class="wrap"><div class="site-name"><a href="{rel}index.html">平凡生活データ</a></div>
<div class="site-sub">市区町村別の公表データを、実数のまま、出典と一緒に置く場所です。</div></div></header>
<div class="wrap">{body}
<footer class="site"><div>データの正本は GitHub リポジトリ <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a> です（CC BY 4.0、出典明記で利用可）。このサイトはその表示用です。</div></footer>
</div></body></html>"""

def main():
    rows = load_rows()
    master = load_master()
    # by[(code, year)] = (value, status); names[(code)] = (name, pref, type)
    by = {}
    meta = {}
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

    # ---- prefecture pages ----
    pref_links = []
    pref_table_rows = []
    national_series = []
    for y in YEARS:
        s = sum(by.get((c, y), (None,))[0] or 0 for c in prefs)
        national_series.append((y, s))
    for pc in prefs:
        pname = meta[pc][0]
        codes = [c for c, m in meta.items()
                 if m[1] == pname and m[2] in ("city", "town", "village", "special_ward", "designated_city")]
        codes.sort()
        cards, trows = [], []
        for c in codes:
            name = meta[c][0]
            series = [(y, by.get((c, y), (None, ""))[0]) for y in YEARS]
            latest = series[-1][1]
            prev = series[-2][1]
            diff = ""
            if latest is not None and prev is not None:
                d = latest - prev
                diff = f"前年から {'+' if d>0 else ''}{d}人"
            hist = "" if c in master else "（当時の自治体）"
            cards.append(f'<div class="card"><div class="nm">{esc(name)}{hist}</div>{bars_svg(series)}'
                         f'<div class="big">{latest if latest is not None else "―"} 人 <span class="small">（2025年）</span></div>'
                         f'<div class="diff">{esc(diff)}</div></div>')
            cells = "".join(f"<td>{by.get((c,y),(None,''))[0] if by.get((c,y),(None,''))[0] is not None else '―'}</td>" for y in YEARS)
            trows.append(f"<tr><td>{esc(name)}{hist}</td>{cells}</tr>")
        head = "".join(f"<th>{y}</th>" for y in YEARS)
        body = f"""<nav class="crumbs"><a href="../../../index.html">トップ</a> ＞ <a href="../index.html">出生数</a> ＞ {esc(pname)}</nav>
<h1>{esc(pname)}の出生数</h1>
<p class="lede">人口動態調査（確定数）による、{esc(pname)}の市区町村ごとの出生数です。政令指定都市は市を1つとして数え、区ごとの数は含みません。小さい自治体も、実数をそのまま載せています。</p>
<h2>市区町村ごとの推移（グラフ）</h2>
<div class="cards">{''.join(cards)}</div>
<h2>市区町村ごとの出生数（表）</h2>
<div class="tblwrap"><table><thead><tr><th>市区町村</th>{head}</tr></thead><tbody>{''.join(trows)}</tbody></table></div>
<div class="note">「―」は、その年の公表値がないことを示します（0人とは別です）。0人の場合は「0」と表示します。合併などで当時の自治体名のまま載せている行には（当時の自治体）と付けています。</div>
<p class="small">出典: 厚生労働省「人口動態調査」確定数（e-Stat経由）。データ: <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a></p>"""
        with open(os.path.join(SITE, "datasets", "births", "pref", pc + ".html"), "w", encoding="utf-8") as f:
            f.write(page(f"{pname}の出生数", body, depth=3))
        v10 = by.get((pc, 2010), (None,))[0]; v25 = by.get((pc, 2025), (None,))[0]
        d = (v25 - v10) if (v10 is not None and v25 is not None) else None
        pref_links.append(f'<li><a href="pref/{pc}.html">{esc(pname)}</a></li>')
        pref_table_rows.append(f"<tr><td><a href='pref/{pc}.html'>{esc(pname)}</a></td><td>{v10:,}</td><td>{v25:,}</td><td>{('%+d' % d) if d is not None else '―'}</td></tr>")

    # ---- dataset page ----
    body = f"""<nav class="crumbs"><a href="../../index.html">トップ</a> ＞ 出生数</nav>
<h1>市区町村別の出生数（2010〜2025年）</h1>
<p class="lede">厚生労働省「人口動態調査」の確定数から、市区町村ごとの出生数を16年分集めたデータセットです。人口の少ない自治体も含め、公表された実数をそのまま載せています。</p>
<h2>全国の推移（47都道府県の合計）</h2>
{line_svg(national_series)}
<div class="note">このグラフは47都道府県の値の合計です。原表の「全国」値とは、住所が不詳などの分があるため、年によって9〜125人の差があります（差の内訳は原典で確認できていないため、ここでは合計の方を使い、そのことを明記しています）。</div>
<h2>都道府県から見る</h2>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>2010年</th><th>2025年</th><th>増減（人）</th></tr></thead><tbody>{''.join(pref_table_rows)}</tbody></table></div>
<ul>{''.join(pref_links)}</ul>
<h2>データについて</h2>
<p>定義: 出生数は、人口動態調査（確定数）の「出生数、出生地・母の住所地別」に基づきます。詳しい定義と注意点（住民基本台帳ベースの公表値とは母集団が異なることなど）は、リポジトリのデータセット説明をご覧ください。</p>
<p>ダウンロード: <a href="../../data/births-municipality.csv">births-municipality.csv</a>（縦持ち形式、31,554行）／ 正本: <a href="https://github.com/bon-taira/heibon-data/tree/main/datasets/births-municipality">GitHub のデータセットフォルダ</a>（原ファイルは Release v1.0.0 に収録）</p>
<p>ライセンス: このデータセット（平凡生活による加工部分）は CC BY 4.0 です。出典として「厚生労働省 人口動態調査（確定数）を、平凡生活が整理」のように元の統計と加工の両方を明記してください。</p>
<p class="small">検証: 47都道府県×16年＝752件すべてで、市区町村の合計が原表の都道府県合計と一致することを確認済みです。</p>"""
    with open(os.path.join(SITE, "datasets", "births", "index.html"), "w", encoding="utf-8") as f:
        f.write(page("市区町村別の出生数", body, depth=2))

    # ---- top page ----
    body = f"""<h1>市区町村別の公表データ置き場</h1>
<p class="lede">国の統計（e-Statなど）で公表されている市区町村別のデータを、1データセットずつ丁寧に集めて、実数のまま置いていく場所です。小さな自治体の小さな数字も、まとめて消したりせず、そのまま見られるようにします。</p>
<h2>データセット</h2>
<div class="cards"><div class="card"><div class="nm"><a href="datasets/births/index.html">市区町村別の出生数</a></div>
<div class="small">人口動態調査（確定数）2010〜2025年・全市区町村・31,554行</div></div></div>
<h2>やり方</h2>
<p>データの正本はCSVファイルで、<a href="https://github.com/bon-taira/heibon-data">GitHubリポジトリ</a>に置いています（このサイトはその表示用です）。すべての数字に出典・定義・更新情報を付け、訂正したときは履歴を残します。詳しくは<a href="about/index.html">このサイトについて・編集方針</a>をご覧ください。</p>"""
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as f:
        f.write(page("トップ", body, depth=0))

    # ---- about page ----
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
    print("built:", sum(len(files) for _, _, files in os.walk(SITE)), "files")

if __name__ == "__main__":
    main()
