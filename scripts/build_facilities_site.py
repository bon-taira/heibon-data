#!/usr/bin/env python3
"""Build facility pages into site/ and per-prefecture JSON into
site/data/facilities/.

Design (2026-12-19 adjudication):
- Main axis is people: preschool = childcare users (residence basis,
  4月1日, sum of the four torimatome groups), elementary = enrollment
  (location basis, 5月1日). School counts (elementary + compulsory-
  education, incl. suspended/branch) are a small step chart plus
  event text; waiting children are shown as a row of numbers.
- No division/rates, no rankings; change is shown as a difference in
  persons, only within the same definition segment.
- Breaks come from reference/breaks.csv (data, not hard-coded prose):
  lines are cut at breaks and at missing values; 0 and missing /
  not-applicable are distinguished.
- Vertical axis starts at 0 and is independent per card; small series
  (max < 10) are shown as numbers instead of a chart.
- Reference dates and age widths are labelled on every card.
"""
import csv
import html
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from facilities_common import ROOT, iter_joined_rows

SITE = os.path.join(ROOT, "site")
MUNI_TYPES = {"city", "town", "village", "special_ward", "designated_city"}

USER_SERIES = [
    "nursery_authorized-users-total",
    "kodomoen_yoho_renkei-users-total",
    "kodomoen_yochien_gata_etc-users-total",
    "regional_childcare-users-total",
]
WAITING_SERIES = {
    "childcare_all-waiting_children-total-old_2015_2016": "old",
    "childcare_all-waiting_children-total-transition_2017": "transition",
    "childcare_all-waiting_children-total-new_2018plus": "new",
}
PRESCHOOL_YEARS = list(range(2015, 2027))   # 2015..2026年度 (2021欠測)
SCHOOL_YEARS = list(range(2010, 2026))      # 2010..2025年

STATUS_LABEL = {
    "": "", "dash": "原表「－」", "not_available": "欠測（公表値なし）",
    "not_applicable": "制度上なし", "derived": "区合算",
}


def esc(s):
    return html.escape(str(s), quote=True)


def load_breaks():
    path = os.path.join(ROOT, "reference", "breaks.csv")
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def collect():
    """Return (municipalities, prefecture_totals).

    municipalities: area_code -> {name, pref_name, area_type, data}
      data[series_key][year] = [value or None, status]
    Series keys: users (derived sum of 4 groups), applicants, waiting,
    enrollment_elem, enrollment_comp, schools_elem, schools_comp,
    pop_0_4, pop_5_9.
    """
    munis = {}
    pref_totals = defaultdict(dict)  # (pref_name, key) -> {year: value}
    user_parts = defaultdict(dict)   # (area_code, year) -> {series_id: (value,status)}
    pref_user_parts = defaultdict(dict)

    def ensure(row):
        m = munis.get(row["area_code"])
        if m is None:
            m = munis[row["area_code"]] = {
                "area_code": row["area_code"], "name": row["area_name"],
                "pref_name": row["pref_name"], "area_type": row["area_type"],
                "data": defaultdict(dict),
            }
        # Prefer the latest name seen.
        if row["area_name"]:
            m["name"] = row["area_name"]
        return m

    def put(row, key):
        year = int(row["year"])
        value = int(row["value"]) if row["value"] != "" else None
        if row["area_type"] in MUNI_TYPES:
            ensure(row)["data"][key][year] = [value, row["status"]]
        elif row["area_type"] == "prefecture" and value is not None:
            pref_totals[(row["pref_name"], key)][year] = value

    for row in iter_joined_rows("preschool-municipality"):
        sid = row["series_id"]
        year = int(row["year"])
        value = int(row["value"]) if row["value"] != "" else None
        if sid in USER_SERIES:
            if row["area_type"] in MUNI_TYPES:
                ensure(row)
                user_parts[(row["area_code"], year)][sid] = (value, row["status"])
            elif row["area_type"] == "prefecture":
                pref_user_parts[(row["pref_name"], year)][sid] = value
        elif sid == "childcare_all-applicants-total":
            put(row, "applicants")
        elif sid in WAITING_SERIES:
            if row["area_type"] in MUNI_TYPES:
                ensure(row)["data"]["waiting"][year] = [value, row["status"],
                                                       WAITING_SERIES[sid]]
            elif row["area_type"] == "prefecture" and value is not None:
                pref_totals[(row["pref_name"], "waiting")][year] = value

    # Users = sum of the four groups within the same source/basis.
    # If any group is missing, the total is missing (not estimated).
    for (code, year), parts in user_parts.items():
        vals = [parts.get(sid, (None, "not_available")) for sid in USER_SERIES]
        if all(v is not None for v, _ in vals):
            status = "derived" if any(st == "derived" for _, st in vals) else ""
            munis[code]["data"]["users"][year] = [sum(v for v, _ in vals), status]
        else:
            munis[code]["data"]["users"][year] = [None, "not_available"]
    for (pref, year), parts in pref_user_parts.items():
        vals = [parts.get(sid) for sid in USER_SERIES]
        if all(v is not None for v in vals):
            pref_totals[(pref, "users")][year] = sum(vals)

    school_keys = {
        "elementary_school-enrollment-total": "enrollment_elem",
        "compulsory_education_school-enrollment-total": "enrollment_comp",
        "elementary_school-facility_count-total": "schools_elem",
        "compulsory_education_school-facility_count-total": "schools_comp",
    }
    for row in iter_joined_rows("schools-municipality"):
        key = school_keys.get(row["series_id"])
        if key:
            put(row, key)

    for row in iter_joined_rows("population-age-municipality"):
        if row["series_id"].startswith("pop_age_0_4-"):
            put(row, "pop_0_4")
        elif row["series_id"].startswith("pop_age_5_9-"):
            put(row, "pop_5_9")

    for m in munis.values():
        m["data"] = {k: dict(sorted(v.items())) for k, v in m["data"].items()}
    return munis, pref_totals


# ---------- chart helpers ----------

def nice_axis(target):
    if target <= 6:
        return 6, 1
    if target <= 12:
        return 12, 2
    pow10 = 1
    while True:
        for s in (1, 2, 2.5, 5, 10):
            step = s * pow10
            n = int(-(-target // step))
            if 3 <= n <= 6:
                return step * n, step
        pow10 *= 10


def line_chart(years, lines, breaks_before=(), w=300, h=110, unit="人", step=False,
               legend=True, sparse=False, svg_class=""):
    """lines: [{label, color, values:{year:[value,status]}, dash}].

    Axis from 0, independent per card. Line segments are cut at missing
    values and before break years. Returns SVG string.
    """
    all_vals = [v[0] for ln in lines for v in ln["values"].values() if v[0] is not None]
    if not all_vals:
        return '<span class="small">公表値なし</span>'
    mx, step = nice_axis(max(max(all_vals) * 1.05, 1))
    padL, padR, padT, padB = (22, 3, 6, 10) if sparse else (40, 6, 12, 18)
    n = len(years)

    def X(i):
        return padL + i * (w - padL - padR) / (n - 1)

    def Y(v):
        return padT + (mx - v) / mx * (h - padT - padB)

    # Lightweight static SVG (2026-12-19 adjudication): integer
    # coordinates, one path for all gridlines, styling via CSS classes
    # (see EXTRA_CSS), points grouped per line with a short <title>
    # (native tooltip; the series label is in the legend below).
    cls_attr = f' class="{svg_class}"' if svg_class else ""
    p = [f'<svg{cls_attr} width="100%" viewBox="0 0 {w} {h}" role="img">']
    ticks = []
    v = 0
    while v <= mx + 0.001:
        ticks.append(v)
        v += step
    grid = "".join(f"M{padL} {Y(t):.0f}H{w-padR}" for t in ticks)
    p.append(f'<path class="gl" d="{grid}"/>')
    shown_ticks = [ticks[0], ticks[len(ticks) // 2], ticks[-1]] if sparse else ticks
    for t in shown_ticks:
        p.append(f'<text class="gt" x="{padL-2 if sparse else padL-4}" y="{Y(t)+(2 if sparse else 3):.0f}">{round(t):,}</text>')
    for i, yr in enumerate(years):
        if yr in breaks_before:
            p.append(f'<path class="bk" d="M{X(i):.0f} {padT}V{h-padB}"/>')
        if (i in (0, n // 2, n - 1)) if sparse else (i % 3 == 0 or i == n - 1):
            p.append(f'<text class="gy" x="{X(i):.0f}" y="{h-2 if sparse else h-4}">{yr}</text>')
    for ln in lines:
        seg = []
        segments = []
        for i, yr in enumerate(years):
            val, status = ln["values"].get(yr, [None, "not_available"])[:2]
            if val is None or yr in breaks_before:
                if seg:
                    segments.append(seg)
                    seg = []
                if val is None:
                    continue
            seg.append((i, yr, val, status))
        if seg:
            segments.append(seg)
        cls = "ln dash" if ln.get("dash") else "ln"
        for seg in segments:
            if len(seg) >= 2:
                if step:
                    # Staircase: hold each year's value until the next
                    # year; unchanged years need no extra coordinate.
                    coords = [f"{X(seg[0][0]):.0f},{Y(seg[0][2]):.0f}"]
                    for j in range(1, len(seg)):
                        i, _, val, _ = seg[j]
                        if val != seg[j - 1][2]:
                            coords.append(f"{X(i):.0f},{Y(seg[j-1][2]):.0f}")
                            coords.append(f"{X(i):.0f},{Y(val):.0f}")
                    coords.append(f"{X(seg[-1][0]):.0f},{Y(seg[-1][2]):.0f}")
                    pts = " ".join(coords)
                else:
                    pts = " ".join(f"{X(i):.0f},{Y(val):.0f}" for i, _, val, _ in seg)
                p.append(f'<polyline class="{cls}" stroke="{ln["color"]}" points="{pts}"/>')
        circles = []
        for seg in segments:
            for i, yr, val, status in seg:
                tip = f'{yr}年 {val:,}{unit}'
                if status:
                    tip += f'（{STATUS_LABEL.get(status, status)}）'
                circles.append(f'<circle cx="{X(i):.0f}" cy="{Y(val):.0f}">'
                               f'<title>{esc(tip)}</title></circle>')
        if circles:
            p.append(f'<g class="pt" fill="{ln["color"]}">{"".join(circles)}</g>')
    p.append("</svg>")
    if not legend:
        return "".join(p)
    legend_html = "　".join(
        f'<span><span class="sw" style="background:{ln["color"]}"></span>{esc(ln["label"])}</span>'
        for ln in lines)
    return "".join(p) + f'<div class="legend">{legend_html}</div>'


def numbers_row(years, values, unit="人"):
    cells = []
    for yr in years:
        val, status = values.get(yr, [None, "not_available"])[:2]
        if val is None:
            label = "制度上なし" if status == "not_applicable" else "―"
            cells.append(f'<span class="numcell"><span class="numyear">{yr}</span>{label}</span>')
        else:
            cells.append(f'<span class="numcell"><span class="numyear">{yr}</span>{val:,}{unit}</span>')
    return '<div class="numrow">' + "".join(cells) + "</div>"


def diff_text(values, years_desc, unit="人"):
    """Latest value and difference from the previous year (same segment
    only; caller ensures adjacency within one definition segment)."""
    for yr in years_desc:
        val, status = values.get(yr, [None, ""])[:2]
        if val is None:
            continue
        prev, _ = values.get(yr - 1, [None, ""])[:2]
        base = f"{val:,}{unit}（{yr}年）"
        if prev is not None:
            d = val - prev
            base += f"、前年から {'+' if d > 0 else ''}{d:,}{unit}"
        return base
    return "公表値なし"


def school_events(m):
    events = []
    for key, label in (("schools_elem", "小学校"), ("schools_comp", "義務教育学校")):
        vals = m["data"].get(key, {})
        for yr in SCHOOL_YEARS[1:]:
            cur, _ = vals.get(yr, [None, ""])[:2]
            prev, _ = vals.get(yr - 1, [None, ""])[:2]
            if cur is not None and prev is not None and cur != prev:
                d = cur - prev
                events.append(f"{yr}年 {label} {'+' if d > 0 else ''}{d}校（{prev}→{cur}校）")
    return events


def waiting_html(m):
    vals = m["data"].get("waiting", {})
    cells = []
    for yr in PRESCHOOL_YEARS:
        entry = vals.get(yr)
        if entry is None:
            cells.append(f'<span class="numcell"><span class="numyear">{yr}</span>―</span>')
            continue
        val, status, regime = entry
        mark = {"old": "旧", "transition": "移行年", "new": ""}[regime]
        shown = "―" if val is None else f"{val:,}人"
        suffix = f'<span class="numyear">{mark}</span>' if mark else ""
        cells.append(f'<span class="numcell"><span class="numyear">{yr}</span>{shown}{suffix}</span>')
        if yr in (2016, 2017):
            cells.append('<span class="numbreak" title="調査要領の境目">｜</span>')
    # Difference only within the new-guideline segment (2018 onward).
    diff = ""
    new_years = [y for y in PRESCHOOL_YEARS if y >= 2018]
    for yr in reversed(new_years):
        val = vals.get(yr, [None])[0]
        prev = vals.get(yr - 1, [None])[0] if yr - 1 >= 2018 else None
        if val is not None:
            diff = f"最新 {val:,}人（{yr}年度・新要領）"
            if prev is not None:
                d = val - prev
                diff += f"、前年から {'+' if d > 0 else ''}{d:,}人"
            break
    return ('<div class="numrow">' + "".join(cells) + "</div>"
            f'<div class="diff">{esc(diff)}。定義の境目（｜）をまたぐ増減は計算していません。'
            "待機児童0人は、需要が満たされた意味ではありません。</div>")


def card_html(m):
    d = m["data"]
    users = d.get("users", {})
    pop04 = {y: v for y, v in d.get("pop_0_4", {}).items() if y in PRESCHOOL_YEARS}
    enroll = d.get("enrollment_elem", {})
    enroll_comp = d.get("enrollment_comp", {})
    pop59 = d.get("pop_5_9", {})

    def small(values):
        vals = [v[0] for v in values.values() if v[0] is not None]
        return bool(vals) and max(vals) < 10

    if small(users):
        preschool_chart = numbers_row(PRESCHOOL_YEARS, users)
    else:
        preschool_chart = line_chart(PRESCHOOL_YEARS, [
            {"label": "保育利用者数（4月1日・居住地）", "color": "#0072B2", "values": users},
            {"label": "0〜4歳人口（1月1日・住基）", "color": "#999999", "values": pop04, "dash": True},
        ])
    if small(enroll) and small(enroll_comp):
        school_chart = numbers_row(SCHOOL_YEARS, enroll)
    else:
        school_chart = line_chart(SCHOOL_YEARS, [
            {"label": "小学校在籍者数（5月1日・所在地）", "color": "#009E73", "values": enroll},
            {"label": "義務教育学校在籍者数", "color": "#E69F00", "values": enroll_comp},
            {"label": "5〜9歳人口（住基）", "color": "#999999", "values": pop59, "dash": True},
        ], breaks_before={2013, 2014})
    # School-count trend: elementary + compulsory-education schools
    # (including suspended/branch schools), same series as the
    # school_events text below. Compulsory-education schools did not
    # exist before 2016 (not_applicable), so they add 0 in those years.
    schools_total = {}
    for yr in SCHOOL_YEARS:
        ev, es = d.get("schools_elem", {}).get(yr, [None, "not_available"])[:2]
        cv, cs = d.get("schools_comp", {}).get(yr, [None, "not_available"])[:2]
        if ev is None and cv is None:
            schools_total[yr] = [None, es if es == "not_applicable" else "not_available"]
        else:
            status = "derived" if "derived" in (es, cs) else ""
            schools_total[yr] = [(ev or 0) + (cv or 0), status]
    schools_chart = line_chart(SCHOOL_YEARS, [
        {"label": "小学校＋義務教育学校の数（休校・分校を含む）",
         "color": "#D55E00", "values": schools_total},
    ], w=160, h=44, unit="校", step=True, legend=False, sparse=True,
        svg_class="sm")
    events = school_events(m)
    events_html = ""
    if events:
        events_html = ('<div class="diff">学校数の変化（休校・分校を含む）: '
                       + esc("、".join(events)) + "</div>")
    applicants = diff_text(d.get("applicants", {}), reversed(PRESCHOOL_YEARS))
    return f"""<div class="card fac-card">
<div class="nm">{esc(m['name'])} <span class="small">{esc(m['area_code'])}</span></div>
<div class="fac-sec">就学前（保育利用者数）</div>
{preschool_chart}
<div class="big">{esc(diff_text(users, reversed(PRESCHOOL_YEARS)))}</div>
<div class="diff">申込者数 {esc(applicants)}。利用者数は0〜5歳クラス相当、0〜4歳人口とは年齢幅が違います（割り算はしていません）。</div>
<div class="fac-sec">待機児童数（4月1日・居住地）</div>
{waiting_html(m)}
<div class="fac-sec">小学校（在籍者数）</div>
{school_chart}
<div class="big">{esc(diff_text(enroll, reversed(SCHOOL_YEARS)))}</div>
<div class="fac-sec">学校数の推移（小学校＋義務教育学校、休校・分校を含む）</div>
{schools_chart}
{events_html}
<div class="diff">在籍者数は学校の所在地で数えます（組合立・越境通学を含む）。5〜9歳人口とは年齢幅も計上基準も違います。縦の破線は住基人口の定義・基準日の境目（2013・2014年）です。</div>
</div>"""


EXTRA_CSS = """
.fac-card{content-visibility:auto;contain-intrinsic-size:auto 620px}
@media print{.fac-card{content-visibility:visible}}
.gl{stroke:#e3e7ec;fill:none}
.gt{font-size:9px;fill:#5c6470;text-anchor:end}
.gy{font-size:8px;fill:#5c6470;text-anchor:middle}
.bk{stroke:#b3541e;stroke-dasharray:3 3;fill:none}
.ln{fill:none;stroke-width:1.8}
.ln.dash{stroke-dasharray:4 3}
.pt circle{r:2.6px}
.sm .gt{font-size:5px}.sm .gy{font-size:4.5px}.sm .ln{stroke-width:1}.sm .pt circle{r:1.4px}
.fac-card .fac-sec{font-size:12px;font-weight:700;color:var(--acc);margin:10px 0 2px}
.numrow{display:flex;flex-wrap:wrap;gap:4px 8px;font-size:12px;margin:4px 0}
.numcell{white-space:nowrap}
.numyear{display:block;font-size:9px;color:var(--mut)}
.numbreak{color:#b3541e;font-weight:700;align-self:center}
"""


def page(title, body, depth):
    rel = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | 平凡生活データ</title>
<link rel="stylesheet" href="{rel}style.css"><style>{EXTRA_CSS}</style></head><body>
<header class="site"><div class="wrap"><div class="site-name"><a href="{rel}index.html">平凡生活データ</a></div>
<div class="site-sub">市区町村別の公表データを、実数のまま、出典と一緒に置く場所です。</div></div></header>
<div class="wrap">{body}
<div id="charttip" class="charttip"></div>
<footer class="site"><div>データの正本は GitHub リポジトリ <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a> です（CC BY 4.0、出典明記で利用可）。このサイトはその表示用です。</div></footer>
</div><script>
function showTip(e,text){{const t=document.getElementById('charttip');if(!t)return;
t.textContent=text;t.style.display='block';t.style.left=(e.clientX+12)+'px';t.style.top=(e.clientY+12)+'px';}}
function hideTip(){{const t=document.getElementById('charttip');if(t)t.style.display='none';}}
</script></body></html>"""


def main():
    breaks = load_breaks()
    munis, pref_totals = collect()
    # Prefecture order/codes from areas.csv
    prefs = []
    with open(os.path.join(ROOT, "reference", "areas.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["area_type"] == "prefecture":
                prefs.append((r["area_code"], r["area_name"]))
    by_pref = defaultdict(list)
    for m in munis.values():
        by_pref[m["pref_name"]].append(m)
    for lst in by_pref.values():
        lst.sort(key=lambda m: m["area_code"])

    json_dir = os.path.join(SITE, "data", "facilities")
    pref_dir = os.path.join(SITE, "datasets", "facilities", "pref")
    os.makedirs(json_dir, exist_ok=True)
    os.makedirs(pref_dir, exist_ok=True)

    pref_rows = []
    for code, pname in prefs:
        lst = by_pref.get(pname, [])
        payload = {
            "prefecture": pname, "prefecture_code": code,
            "preschool_years": PRESCHOOL_YEARS, "school_years": SCHOOL_YEARS,
            "breaks": [b for b in breaks],
            "municipalities": [
                {"area_code": m["area_code"], "name": m["name"],
                 "area_type": m["area_type"],
                 "data": {k: {str(y): v for y, v in vals.items()}
                          for k, vals in m["data"].items()}}
                for m in lst],
        }
        with open(os.path.join(json_dir, code + ".json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        cards = "".join(card_html(m) for m in lst)
        body = f"""<nav class="crumbs"><a href="../../../index.html">トップ</a> ＞ <a href="../index.html">就学前・小学校</a> ＞ {esc(pname)}</nav>
<h1>{esc(pname)}の就学前・小学校</h1>
<p class="lede">市区町村ごとの保育利用者数・待機児童数・小学校在籍者数・学校数（小学校＋義務教育学校、休校・分校を含む）の推移を、実数のまま並べたカードです。政令指定都市は市全体で1件とし、区ごとの数は含みません。割り算による率は出さず、変化は人数の差で示します。順位付けはしません。</p>
<div class="note">読み方: 保育利用者数は4月1日・居住地基準（0〜5歳クラス相当）、住基の0〜4歳人口は1月1日で年齢幅が違います。小学校在籍者数は5月1日・学校の所在地基準で、住基の5〜9歳人口とは年齢幅も計上基準も違います。どちらも割り算の分母には使えません。各カードの縦軸は0から始まり、その自治体の最大値に合わせています（カードごとに目盛が違います）。「―」は公表値がないこと（0とは別）、0は「0」と表示します。定義の境目では線を切り、境目をまたぐ増減は計算していません。</div>
<div class="cards">{cards}</div>
<p class="small">出典: こども家庭庁「保育所等関連状況取りまとめ」、文部科学省「学校基本調査」、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」。データ: <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a>（表示用JSON: <a href="../../../data/facilities/{code}.json">{code}.json</a>）</p>"""
        with open(os.path.join(pref_dir, code + ".html"), "w", encoding="utf-8") as f:
            f.write(page(f"{pname}の就学前・小学校", body, depth=3))
        users = pref_totals.get((pname, "users"), {})
        enroll = pref_totals.get((pname, "enrollment_elem"), {})
        waiting = pref_totals.get((pname, "waiting"), {})
        latest_users = users.get(max(users)) if users else None
        latest_enroll = enroll.get(max(enroll)) if enroll else None
        latest_waiting = waiting.get(max(waiting)) if waiting else None
        pref_rows.append(
            f"<tr><td><a href='pref/{code}.html'>{esc(pname)}</a></td>"
            f"<td>{latest_users:,}</td><td>{latest_enroll:,}</td><td>{latest_waiting:,}</td></tr>"
            if None not in (latest_users, latest_enroll, latest_waiting) else
            f"<tr><td><a href='pref/{code}.html'>{esc(pname)}</a></td><td>―</td><td>―</td><td>―</td></tr>")

    break_items = "".join(
        f"<li>{esc(b['year'])}年: {esc(b['description'])}（{esc(b['display_rule'])}）</li>"
        for b in breaks)
    body = f"""<nav class="crumbs"><a href="../../index.html">トップ</a> ＞ 就学前・小学校</nav>
<h1>市区町村別の就学前・小学校（保育利用者数・待機児童数・在籍者数）</h1>
<p class="lede">主役は人数です。就学前は保育利用者数（居住地基準、2015〜2026年度、2021年度は欠測）、小学校は在籍者数（所在地基準、2010〜2025年）を市区町村ごとに実数のまま置いています。学校数（小学校＋義務教育学校、休校・分校を含む）は推移の階段グラフと変化の文字で、待機児童数は数字の並びとして示します。</p>
<div class="note">割り算による率（利用率など）は出しません。保育利用者数（0〜5歳クラス相当・4月1日）と住基0〜4歳人口（1月1日）は年齢幅と基準日が違い、小学校在籍者数（所在地）と住基5〜9歳人口（居住地）は計上基準も違います。人口は規模感を見るための実数の並置です。順位付けはしません。</div>
<h2>都道府県から見る</h2>
<p class="small">最新の保育利用者数（2026年度）・小学校在籍者数（2025年）・待機児童数（2026年度、新要領）の実数です。都道府県の並びは団体コード順です。</p>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>保育利用者数（人）</th><th>小学校在籍者数（人）</th><th>待機児童数（人）</th></tr></thead><tbody>{''.join(pref_rows)}</tbody></table></div>
<h2>定義の境目（段差）</h2>
<p class="small">次の境目では線を切り、境目をまたぐ増減は計算しません（段差表 reference/breaks.csv をデータとして持ち、表示はそこから作っています）。</p>
<ul>{break_items}</ul>
<h2>データについて</h2>
<p>正本は正規化した縦持ちCSV（事実表＋系列辞書・地域辞書・注記辞書）で、結合すると16列の縦持ちCSVに完全一致します。配布用に結合済み16列の都道府県別CSV（zip）と全国Parquetを用意します。施設種別・設置者別・学級数・定員などの内訳は、正本データに収録しています（このページのカードには主系列だけを出しています）。企業主導型保育・認可外保育施設、特別支援学校の小学部は含まれていません。</p>
<p>出典: こども家庭庁「保育所等関連状況取りまとめ」、文部科学省「学校基本調査」、厚生労働省「社会福祉施設等調査」、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」を基に平凡生活が加工して作成。ライセンス: 加工部分は CC BY 4.0 です。</p>"""
    with open(os.path.join(SITE, "datasets", "facilities", "index.html"), "w", encoding="utf-8") as f:
        f.write(page("市区町村別の就学前・小学校", body, depth=2))
    total_files = sum(len(files) for _, _, files in os.walk(SITE))
    print(f"built facilities site: {len(prefs)} prefecture pages, "
          f"{sum(len(v) for v in by_pref.values())} municipality cards, site files={total_files}")


if __name__ == "__main__":
    main()
