#!/usr/bin/env python3
"""Build facility pages into site/ and per-prefecture JSON into
site/data/facilities/.

Design (2026-12-19 adjudication, revised same day):
- Main axis is facilities (ハコモノ): school counts (elementary +
  compulsory-education, incl. suspended/branch) and preschool
  facility counts (nursery+hoikusho-gata / yoho-renkei / kindergarten
  incl. yochien-gata; regional childcare separate). People (childcare
  users, enrollment, waiting children) are auxiliary, because child
  counts largely lag births. Top page: national totals + prefecture
  index comparison (facilities only) + distribution tables.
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
PRESCHOOL_YEARS = list(range(2015, 2027))   # 2015..2026年度
SCHOOL_YEARS = list(range(2010, 2026))      # 2010..2025年
FACILITY_YEARS = list(range(2015, 2025))    # 就学前施設数 2015..2024年
FACILITY_KEYS = {
    "nursery_hoikusho_hoikusho_gata-facility_count-total": "nursery_fac",
    "kodomoen_yoho_renkei-facility_count-total": "yoho_fac",
    "kindergarten-facility_count-total": "yochien_fac",
    "regional_childcare-facility_count-total-small_only_2015_2017": "regional_fac",
    "regional_childcare-facility_count-total-total_2018_2024": "regional_fac",
}

STATUS_LABEL = {
    "": "", "dash": "原表「－」", "not_available": "欠測（公表値なし）",
    "not_applicable": "制度上なし", "derived": "区合算",
    "recombined": "現行市域に組み替え合算（当サイトの算出値）",
    "renamed": "旧自治体名での公表値（区域不変）",
    "allocated": "大阪市外所在の大阪市立学校を含む（所在地自治体に振り分け）",
}

# 原典「大阪市外」疑似行（27129）の小学校数振り分け（表示のみ）。
# 学校は大阪市立弘済小学校（吹田市、本校）・大阪市立長谷川小学校
# （柏原市、本校）・大阪市立弘済小学校分校（高槻市、2011年4月1日開校）
# で、原典の本校2・分校1（2010年は本校2のみ）と一致する。所在地は
# 各校公式ページ（swa.city-osaka.ed.jp）で確認（2026-12-21）。
# 学級数・在籍者数は原典が3校合計のみで学校別の内訳がないため
# 振り分けず、正本CSVの疑似行に残す。
OSAKA_OUTSIDE_SCHOOLS = {
    # area_code: (first_year, last_year, school_name)
    "27205": (2010, 2025, "大阪市立弘済小学校"),      # 吹田市
    "27221": (2010, 2025, "大阪市立長谷川小学校"),    # 柏原市
    "27207": (2011, 2025, "大阪市立弘済小学校分校"),  # 高槻市
}


def load_area_changes():
    """Municipality code changes from reference/area_changes.csv.

    Rows with a new_code are recombined for display: 市制施行・政令市
    移行 (boundary unchanged) simply connect the series; 編入合併 sum
    the pre-merger values into the current boundary. Rows without a
    new_code (浜松市の区再編) cannot be recombined by summation and
    are only noted. The canonical CSVs keep values as published under
    the municipality of their time; recombination is display-only.
    """
    path = os.path.join(ROOT, "reference", "area_changes.csv")
    with open(path, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("scope", "both") != "births"]


AREA_CHANGES = load_area_changes()
REMAP = {c["old_code"]: c for c in AREA_CHANGES if c["new_code"]}
CHANGES_BY_NEW = defaultdict(list)
for _c in AREA_CHANGES:
    if _c["new_code"]:
        CHANGES_BY_NEW[_c["new_code"]].append(_c)


def esc(s):
    return html.escape(str(s), quote=True)


def load_breaks():
    path = os.path.join(ROOT, "reference", "breaks.csv")
    with open(path, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("scope", "both") != "births"]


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
    user_parts = defaultdict(dict)   # (area_code, year) -> {series_id: [(value,status)]}
    facility_rows = []  # applied later, only to known municipalities
    pref_user_parts = defaultdict(dict)
    # Pre-merger breakdown of elementary school counts, for card notes:
    # new_code -> {(component_code, component_name): {year: value}}
    breakdown = defaultdict(lambda: defaultdict(dict))
    national_age = defaultdict(dict)  # key -> {year: value} (torimatome national)

    def remap(row):
        """Rewrite an old municipality code to the current code.

        Attribution rule: a value belongs to the municipality whose
        boundary was in force on the statistic's reference date
        (schools/kindergarten May 1, childcare users Apr 1, nursery
        facilities Oct 1, resident-register population Jan 1 / Mar 31).
        The source tables already follow this, so pre-merger rows
        under old codes and the receiver's own rows share a reference
        date and are summed; from the first reference date on/after
        the merger the receiver's published value already covers the
        current boundary and no old-code row exists. 市制施行 rows
        never overlap the new code in the same series/year (verified
        2026-12-20), so connecting them cannot double-count.
        """
        change = REMAP.get(row["area_code"])
        if change is None:
            row["_remapped"] = ""
            return row
        row["_old_code"] = row["area_code"]
        row["_old_name"] = row["area_name"]
        row["area_code"] = change["new_code"]
        row["area_name"] = change["new_name"]
        row["_remapped"] = ("recombined" if change["change_type"] == "編入合併"
                            else "renamed")
        if row["area_type"] not in MUNI_TYPES:
            # Old municipalities carry no area_type in some datasets;
            # the current municipality's type governs the card.
            row["area_type"] = ("designated_city"
                                if change["change_type"] == "政令指定都市移行"
                                else "city")
        return row

    def ensure(row):
        m = munis.get(row["area_code"])
        if m is None:
            name = row["area_name"]
            if row["area_code"] in CHANGES_BY_NEW:
                name = CHANGES_BY_NEW[row["area_code"]][0]["new_name"]
            m = munis[row["area_code"]] = {
                "area_code": row["area_code"], "name": name,
                "pref_name": row["pref_name"], "area_type": row["area_type"],
                "data": defaultdict(dict),
            }
        # Prefer the latest name seen, except for recombined
        # municipalities, whose card keeps the current name.
        if row["area_name"] and row["area_code"] not in CHANGES_BY_NEW:
            m["name"] = row["area_name"]
        return m

    def combine(old_entry, value, status):
        """Add a contribution to an existing [value, status] entry.

        Used when pre-merger components are summed into the current
        boundary. A missing component makes the sum missing (never
        treated as 0), except not_applicable, which adds nothing.
        """
        if old_entry is None:
            return [value, status]
        ov, os_ = old_entry[:2]
        if ov is None and value is None:
            # e.g. compulsory-education schools before 2016 in both
            # components: still not_applicable, not missing.
            if "not_applicable" in (os_, status):
                return [None, "not_applicable"]
            return [None, "not_available"]
        if ov is None and os_ == "not_applicable":
            return [value, status]
        if value is None and status == "not_applicable":
            return [ov, os_]
        if ov is None or value is None:
            return [None, "not_available"]
        merged = "recombined"
        return [ov + value, merged]

    def put(row, key):
        year = int(row["year"])
        value = int(row["value"]) if row["value"] != "" else None
        status = (row["status"] if row["status"] == "not_applicable"
                  else row.get("_remapped") or row["status"])
        if row["area_type"] in MUNI_TYPES:
            data = ensure(row)["data"][key]
            data[year] = combine(data.get(year), value, status)
        elif row["area_type"] == "prefecture" and value is not None:
            pref_totals[(row["pref_name"], key)][year] = value

    for row in iter_joined_rows("preschool-municipality"):
        row = remap(row)
        sid = row["series_id"]
        year = int(row["year"])
        value = int(row["value"]) if row["value"] != "" else None
        if sid in USER_SERIES:
            if row["area_type"] in MUNI_TYPES:
                ensure(row)
                status = (row["status"] if row["status"] == "not_applicable"
                  else row.get("_remapped") or row["status"])
                user_parts[(row["area_code"], year)].setdefault(sid, []).append(
                    (value, status))
            elif row["area_type"] == "prefecture":
                pref_user_parts[(row["pref_name"], year)][sid] = value
        elif sid == "childcare_all-applicants-total":
            put(row, "applicants")
        elif sid in FACILITY_KEYS and year >= 2015:
            # Kindergarten counts exist from 2010, but the facility
            # chart starts in 2015. Deferred: rows for defunct
            # municipalities (e.g. 富谷町 in 2015) must not add cards.
            facility_rows.append(row)
        elif sid in WAITING_SERIES:
            if row["area_type"] in MUNI_TYPES:
                data = ensure(row)["data"]["waiting"]
                status = (row["status"] if row["status"] == "not_applicable"
                  else row.get("_remapped") or row["status"])
                merged = combine(data.get(year), value, status)
                data[year] = [merged[0], merged[1], WAITING_SERIES[sid]]
            elif row["area_type"] == "prefecture" and value is not None:
                pref_totals[(row["pref_name"], "waiting")][year] = value

    # Users = sum of the four groups within the same source/basis.
    # If any group is missing, the total is missing (not estimated).
    # Pre-merger components under old codes are summed first.
    for (code, year), parts in user_parts.items():
        vals = []
        for sid in USER_SERIES:
            contribs = parts.get(sid)
            if not contribs:
                vals.append((None, "not_available"))
                continue
            entry = None
            for v, st in contribs:
                entry = combine(entry, v, st)
            vals.append((entry[0], entry[1]))
        if all(v is not None for v, _ in vals):
            sts = {st for _, st in vals}
            status = ("recombined" if "recombined" in sts else
                      "renamed" if "renamed" in sts else
                      "derived" if "derived" in sts else "")
            munis[code]["data"]["users"][year] = [sum(v for v, _ in vals), status]
        else:
            munis[code]["data"]["users"][year] = [None, "not_available"]
    for (pref, year), parts in pref_user_parts.items():
        vals = [parts.get(sid) for sid in USER_SERIES]
        if all(v is not None for v in vals):
            pref_totals[(pref, "users")][year] = sum(vals)

    # Age-specific companion dataset (preschool-age-municipality).
    # Torimatome age rows are residence-based (Apr 1); gakkou age rows
    # are location-based (May 1). They overlap in coverage and are
    # never summed together on the site.
    for row in iter_joined_rows("preschool-age-municipality"):
        row = remap(row)
        sid = row["series_id"]
        year = int(row["year"])
        value = int(row["value"]) if row["value"] != "" else None
        if row["area_type"] == "national":
            national_age[sid][year] = value
            continue
        key = None
        if sid.startswith("childcare_all-applicants_age_"):
            key = "age_applicants_" + sid.split("_age_")[1].split("-")[0]
        elif sid.startswith("childcare_all-users_age_"):
            key = "age_users_" + sid.split("_age_")[1].split("-")[0]
        elif sid.startswith("childcare_all-waiting_children_age_"):
            key = "age_waiting_" + sid.split("_age_")[1].split("-")[0]
        elif sid.startswith("kindergarten-enrollment_age_"):
            key = "kg_age_" + sid.split("_age_")[1].split("-")[0]
        elif sid.startswith("kodomoen_yoho_renkei-enrollment_age_"):
            key = "yoho_age_" + sid.split("_age_")[1].split("-")[0]
        if key:
            put(row, key)

    school_keys = {
        "elementary_school-enrollment-total": "enrollment_elem",
        "compulsory_education_school-enrollment-total": "enrollment_comp",
        "elementary_school-facility_count-total": "schools_elem",
        "compulsory_education_school-facility_count-total": "schools_comp",
    }
    for row in iter_joined_rows("schools-municipality"):
        orig_code, orig_name = row["area_code"], row["area_name"]
        row = remap(row)
        if (row["series_id"] == "elementary_school-facility_count-total"
                and row["area_code"] in CHANGES_BY_NEW
                and any(c["change_type"] == "編入合併"
                        for c in CHANGES_BY_NEW[row["area_code"]])):
            # Component breakdown for the card note (pre-merger years
            # only; the receiver's own rows are one component).
            comp_name = orig_name
            for c in CHANGES_BY_NEW[row["area_code"]]:
                if c["old_code"] == orig_code:
                    comp_name = c["old_name"]
            if orig_code == row["area_code"]:
                comp_name = row["area_name"]
            if row["value"] != "":
                breakdown[row["area_code"]][(orig_code, comp_name)][
                    int(row["year"])] = int(row["value"])
        key = school_keys.get(row["series_id"])
        if key:
            put(row, key)

    # 大阪市外所在の大阪市立小学校を所在地自治体のカードに振り分ける
    # （学校数のみ。学級数・在籍者数は学校別内訳がないため対象外）。
    for code, (first, last, _name) in OSAKA_OUTSIDE_SCHOOLS.items():
        data = munis[code]["data"]["schools_elem"]
        for yr in range(first, last + 1):
            value, _status = data[yr][:2]
            assert value is not None, (code, yr)
            data[yr] = [value + 1, "allocated"]

    for row in iter_joined_rows("population-age-municipality"):
        row = remap(row)
        if row["series_id"].startswith("pop_age_0_4-"):
            put(row, "pop_0_4")
        elif row["series_id"].startswith("pop_age_5_9-"):
            put(row, "pop_5_9")

    names = {c: m["name"] for c, m in munis.items()}
    for row in facility_rows:
        if row["area_type"] == "prefecture" or row["area_code"] in munis:
            put(row, FACILITY_KEYS[row["series_id"]])
    for c, name in names.items():  # facility sources use plainer names
        munis[c]["name"] = name

    for m in munis.values():
        m["data"] = {k: dict(sorted(v.items())) for k, v in m["data"].items()}
        m["changes"] = CHANGES_BY_NEW.get(m["area_code"], [])
        m["breakdown"] = {k: dict(sorted(v.items()))
                          for k, v in breakdown.get(m["area_code"], {}).items()}
    return munis, pref_totals, national_age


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


def range_axis(lo_val, hi_val):
    """Axis fitted to the data range (not from 0), with round ticks.

    Facility counts change by only a few percent over the period
    (e.g. Sapporo schools 196 -> 187); on a 0-based axis with a round
    maximum (250) the line is a flat parallel line and the change is
    invisible. So small facility charts use a range axis whose lower
    and upper ticks are labelled on the chart. If the values reach
    near 0 (small municipalities), 0 stays the lower bound because
    reaching 0 is itself the information.
    """
    if lo_val <= 0 or lo_val < hi_val * 0.3:
        mx, axis_step = nice_axis(max(hi_val * 1.05, 1))
        return 0, mx, axis_step
    span = max(hi_val - lo_val, 1)
    pad = max(span * 0.3, hi_val * 0.02, 1)
    # Round step giving roughly 2-5 intervals over span + padding.
    target = span + 2 * pad
    pow10 = 1
    while True:
        for s in (1, 2, 2.5, 5, 10):
            axis_step = s * pow10
            if 2 <= target / axis_step <= 5:
                break
        else:
            pow10 *= 10
            continue
        break
    import math
    mn = math.floor((lo_val - pad) / axis_step) * axis_step
    mx = math.ceil((hi_val + pad) / axis_step) * axis_step
    if mn < 0:
        mn = 0
    if mx <= mn:
        mx = mn + axis_step
    return mn, mx, axis_step


def line_chart(years, lines, breaks_before=(), w=300, h=110, unit="人",
               legend=True, sparse=False, svg_class="", axis="zero",
               markers=()):
    """lines: [{label, color, values:{year:[value,status]}, dash,
    dash_before}]. markers: [(fractional_year, tooltip)] drawn as a
    dotted vertical line (merger date); a line's dash_before year
    makes the recombined pre-merger segment dashed.

    Points are joined diagonally (plain line chart) for every series,
    including facility counts. Axis is independent per card: "zero"
    starts at 0 (people counts, national totals); "range" fits the
    data range (small facility charts, see range_axis). Line segments
    are cut at missing values and before break years.
    """
    all_vals = [v[0] for ln in lines for v in ln["values"].values() if v[0] is not None]
    if not all_vals:
        return '<span class="small">公表値なし</span>'
    if axis == "range":
        mn, mx, axis_step = range_axis(min(all_vals), max(all_vals))
    else:
        mn = 0
        mx, axis_step = nice_axis(max(max(all_vals) * 1.05, 1))
    padL, padR, padT, padB = (24, 3, 6, 10) if sparse else (40, 6, 12, 18)
    n = len(years)

    def X(i):
        return padL + i * (w - padL - padR) / (n - 1)

    def Y(v):
        return padT + (mx - v) / (mx - mn) * (h - padT - padB)

    # Lightweight static SVG (2026-12-19 adjudication): integer
    # coordinates, one path for all gridlines, styling via CSS classes
    # (see EXTRA_CSS), points grouped per line with a short <title>
    # (native tooltip; the series label is in the legend below).
    cls_attr = f' class="{svg_class}"' if svg_class else ""
    p = [f'<svg{cls_attr} width="100%" viewBox="0 0 {w} {h}" role="img">']
    ticks = []
    v = mn
    while v <= mx + 0.001:
        ticks.append(v)
        v += axis_step
    grid = "".join(f"M{padL} {Y(t):.1f}H{w-padR}" for t in ticks)
    p.append(f'<path class="gl" d="{grid}"/>')
    shown_ticks = [ticks[0], ticks[len(ticks) // 2], ticks[-1]] if sparse else ticks
    for t in shown_ticks:
        p.append(f'<text class="gt" x="{padL-2 if sparse else padL-4}" y="{Y(t)+(2 if sparse else 3):.0f}">{round(t):,}</text>')
    for i, yr in enumerate(years):
        if yr in breaks_before:
            p.append(f'<path class="bk" d="M{X(i):.0f} {padT}V{h-padB}"/>')
        if (i in (0, n // 2, n - 1)) if sparse else (i % 3 == 0 or i == n - 1):
            anchor = "start" if i == 0 else ("end" if i == n - 1 else "middle")
            p.append(f'<text class="gy" x="{X(i):.0f}" y="{h-2 if sparse else h-4}" '
                     f'text-anchor="{anchor}">{yr}</text>')
    for frac_year, tip in markers:
        # years are consecutive in every chart that uses markers.
        mx_pos = X(frac_year - years[0])
        if padL <= mx_pos <= w - padR:
            p.append(f'<path class="mg" d="M{mx_pos:.1f} {padT}V{h-padB}" '
                     f'data-tip="{esc(tip)}"/>')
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
        dash_before = ln.get("dash_before")
        for seg in segments:
            # Split at the merger boundary point so the recombined
            # (pre-merger) part is dashed and the rest solid; the
            # boundary point belongs to both parts.
            parts = [(seg, cls)]
            if dash_before and not ln.get("dash"):
                pre = [pt for pt in seg if pt[1] <= dash_before]
                post = [pt for pt in seg if pt[1] >= dash_before]
                if len(pre) >= 2 and len(post) >= 2:
                    parts = [(pre, "ln dash"), (post, "ln")]
            for part, part_cls in parts:
                if len(part) >= 2:
                    # Plain line chart: consecutive points joined diagonally.
                    pts = " ".join(f"{X(i):.0f},{Y(val):.1f}"
                                   for i, _, val, _ in part)
                    p.append(f'<polyline class="{part_cls}" stroke="{ln["color"]}" points="{pts}"/>')
        circles = []
        for seg in segments:
            for i, yr, val, status in seg:
                tip = (f'{ln["label"].split("（")[0]} ' if len(lines) > 1 else "") + f'{yr}年 {val:,}{unit}'
                if status:
                    tip += f'（{STATUS_LABEL.get(status, status)}）'
                circles.append(f'<circle cx="{X(i):.0f}" cy="{Y(val):.1f}" '
                               f'data-tip="{esc(tip)}"/>')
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


def sum_series(data, keys, years, zero_na=False):
    """Sum component series year by year; missing if any component is
    missing (not_applicable counts as 0 only when zero_na)."""
    out = {}
    for yr in years:
        total, status, ok = 0, "", True
        for k in keys:
            v, st = data.get(k, {}).get(yr, [None, "not_available"])[:2]
            if v is None:
                if zero_na and st == "not_applicable":
                    continue
                ok = False
                break
            total += v
            if st in ("derived", "allocated"):
                status = st
        out[yr] = [total, status] if ok else [None, "not_available"]
    return out


def schools_total_of(data):
    return sum_series(data, ["schools_elem", "schools_comp"], SCHOOL_YEARS,
                      zero_na=True)


def preschool3_of(data):
    return sum_series(data, ["nursery_fac", "yoho_fac", "yochien_fac"],
                      FACILITY_YEARS)


def diff_bars(years, values, unit="校", breaks_before=(), w=680, h=120,
              color="#0072B2"):
    """Year-difference bars; break years get an empty slot labelled
    定義変更のため算出しない (never a zero bar)."""
    slots = []
    for i, yr in enumerate(years):
        if i == 0:
            continue
        cur = values.get(yr, [None])[0]
        prev = values.get(years[i - 1], [None])[0]
        if yr in breaks_before or cur is None or prev is None:
            slots.append((yr, None))
        else:
            slots.append((yr, cur - prev))
    diffs = [d for _, d in slots if d is not None]
    if not diffs:
        return ""
    mx, _ = nice_axis(max(max(abs(d) for d in diffs), 1))
    padL, padR, padT, padB = 56, 12, 8, 20
    mid = padT + (h - padT - padB) / 2
    bw = (w - padL - padR) / len(slots)

    def Y(d):
        return mid - d / mx * (h - padT - padB) / 2

    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    p.append(f'<text x="{padL-6}" y="{Y(mx)+4:.0f}" font-size="10" fill="#5c6470" text-anchor="end">+{round(mx):,}</text>')
    p.append(f'<text x="{padL-6}" y="{Y(-mx)+4:.0f}" font-size="10" fill="#5c6470" text-anchor="end">-{round(mx):,}</text>')
    for i, (yr, d) in enumerate(slots):
        x = padL + i * bw + 1.5
        if d is None:
            tip = f"{yr}年 定義変更のため算出しない"
            p.append(f'<text x="{x+(bw-3)/2:.0f}" y="{mid+3:.0f}" font-size="10" fill="#b3541e" text-anchor="middle" data-tip="{esc(tip)}">—</text>')
        else:
            y0, y1 = (Y(d), mid) if d >= 0 else (mid, Y(d))
            tip = f"{yr}年 前年差 {d:+,}{unit}"
            p.append(f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw-3:.1f}" height="{max(1.5, y1-y0):.1f}" fill="{color}" data-tip="{esc(tip)}"/>')
        p.append(f'<text x="{x+(bw-3)/2:.0f}" y="{h-4}" font-size="9" fill="#5c6470" text-anchor="middle">{yr}</text>')
    p.append(f'<line x1="{padL}" y1="{mid}" x2="{w-padR}" y2="{mid}" stroke="#595959" stroke-width="1.2"/>')
    p.append("</svg>")
    return "".join(p)


def dist_table(bins, columns):
    """bins: [(lo,hi,label)]; columns: [(heading, [values])]. Counts of
    municipalities per bin; missing values are counted separately."""
    head = "".join(f"<th>{esc(h)}</th>" for h, _ in columns)
    rows = []
    for lo, hi, label in bins:
        cells = []
        for _, vals in columns:
            cells.append(f"<td>{sum(1 for v in vals if v is not None and lo <= v <= hi):,}</td>")
        rows.append(f"<tr><td>{esc(label)}</td>{''.join(cells)}</tr>")
    miss = "".join(f"<td>{sum(1 for v in vals if v is None):,}</td>"
                   for _, vals in columns)
    rows.append(f"<tr><td>公表値なし</td>{miss}</tr>")
    total = "".join(f"<td>{len(vals):,}</td>" for _, vals in columns)
    rows.append(f"<tr><td>計（自治体数）</td>{total}</tr>")
    return (f'<div class="tblwrap"><table><thead><tr><th>階級</th>{head}</tr>'
            f"</thead><tbody>{''.join(rows)}</tbody></table></div>")


POP_BANDS = [
    (0, 5000, "5,000人未満"), (5000, 10000, "5,000〜9,999人"),
    (10000, 30000, "10,000〜29,999人"), (30000, 100000, "30,000〜99,999人"),
    (100000, 300000, "100,000〜299,999人"), (300000, 10**9, "300,000人以上"),
]
# Okabe-Ito palette (same family as the births page), in category order.
CHANGE_CATS = [
    ("減少なし", "#999999"), ("1校減", "#56B4E9"), ("2校減", "#0072B2"),
    ("3校以上減", "#D55E00"), ("増加", "#009E73"),
]


def school_decline_by_size(munis):
    """Section: school-count decline by municipality population band.

    Bands are fixed by 2010 census population (reference/
    census2010_population.csv; see its README for source). Cohort:
    municipalities present with a school count in both 2010 and 2025
    under the same code (designated cities as one city). School count
    = elementary + compulsory-education, incl. suspended/branch,
    all operators (national/public/private).
    """
    pop = {}
    path = os.path.join(ROOT, "reference", "census2010_population.csv")
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["population_2010"]:
                # 2010 census population summed into the current
                # boundary, matching the recombined school counts.
                code = REMAP[r["area_code"]]["new_code"] \
                    if r["area_code"] in REMAP else r["area_code"]
                pop[code] = pop.get(code, 0) + int(r["population_2010"])
    cohort = []
    for m in munis.values():
        total = schools_total_of(m["data"])
        if total[2010][0] is not None and total[2025][0] is not None:
            cohort.append((m, total))
    no_pop = [m["area_code"] for m, _ in cohort if m["area_code"] not in pop]
    cohort = [(m, t) for m, t in cohort if m["area_code"] in pop]

    bands = []
    for lo, hi, label in POP_BANDS:
        members = [(m, t) for m, t in cohort if lo <= pop[m["area_code"]] < hi]
        by_year = {y: sum(t[y][0] for _, t in members
                          if t[y][0] is not None)
                   for y in SCHOOL_YEARS}
        cats = [0] * len(CHANGE_CATS)
        for _, t in members:
            d = t[2025][0] - t[2010][0]
            cats[0 if d == 0 else 1 if d == -1 else 2 if d == -2
                 else 3 if d <= -3 else 4] += 1
        bands.append({
            "label": label, "n": len(members), "by_year": by_year,
            "cats": cats,
            "one2010": sum(1 for _, t in members if t[2010][0] == 1),
            "one2025": sum(1 for _, t in members if t[2025][0] == 1),
        })

    rows = []
    for b in bands:
        s10, s25 = b["by_year"][2010], b["by_year"][2025]
        pct = (s25 - s10) / s10 * 100 if s10 else 0
        rows.append(
            f"<tr><td>{esc(b['label'])}</td><td>{b['n']:,}</td>"
            f"<td>{s10:,}</td><td>{s25:,}</td><td>{s25-s10:+,}</td>"
            f"<td>{pct:+.1f}%</td><td>{b['one2010']:,}</td>"
            f"<td>{b['one2025']:,}</td></tr>")
    t10 = sum(b["by_year"][2010] for b in bands)
    t25 = sum(b["by_year"][2025] for b in bands)
    rows.append(
        f"<tr><td>計</td><td>{len(cohort):,}</td><td>{t10:,}</td>"
        f"<td>{t25:,}</td><td>{t25-t10:+,}</td>"
        f"<td>{(t25-t10)/t10*100:+.1f}%</td>"
        f"<td>{sum(b['one2010'] for b in bands):,}</td>"
        f"<td>{sum(b['one2025'] for b in bands):,}</td></tr>")
    table = ('<div class="tblwrap"><table><thead><tr><th>2010年人口帯</th>'
             "<th>自治体数</th><th>学校数 2010年</th><th>学校数 2025年</th>"
             "<th>差（校）</th><th>割合</th><th>1校の自治体数 2010年</th>"
             "<th>1校の自治体数 2025年</th></tr></thead>"
             f"<tbody>{''.join(rows)}</tbody></table></div>")

    # Stacked horizontal bars: municipalities per change category.
    w, row_h, padL, padR = 680, 30, 128, 8
    h = row_h * len(bands) + 6
    max_n = max(b["n"] for b in bands)
    p = [f'<svg width="100%" viewBox="0 0 {w} {h}" role="img">']
    for i, b in enumerate(bands):
        y = i * row_h + 4
        p.append(f'<text x="{padL-6}" y="{y+15}" font-size="11" '
                 f'fill="#333" text-anchor="end">{esc(b["label"])}</text>')
        x = padL
        for (cat, color), cnt in zip(CHANGE_CATS, b["cats"]):
            if not cnt:
                continue
            seg_w = cnt / max_n * (w - padL - padR)
            tip = f'{b["label"]} {cat}: {cnt:,}自治体'
            p.append(f'<rect x="{x:.1f}" y="{y}" width="{seg_w:.1f}" '
                     f'height="20" fill="{color}" data-tip="{esc(tip)}"/>')
            if seg_w >= 30:
                p.append(f'<text x="{x+seg_w/2:.1f}" y="{y+14}" '
                         f'font-size="11" fill="#fff" '
                         f'text-anchor="middle">{cnt:,}</text>')
            x += seg_w
    p.append("</svg>")
    legend = "　".join(
        f'<span><span class="sw" style="background:{c}"></span>{esc(n)}</span>'
        for n, c in CHANGE_CATS)
    bars = "".join(p) + f'<div class="legend">{legend}</div>'

    # Index lines (2010=100) per band; hover shows year, index, count.
    colors = ["#D55E00", "#E69F00", "#009E73", "#0072B2", "#56B4E9",
              "#CC79A7"]
    iw, ih, ipadL, ipadR, ipadT, ipadB = 680, 190, 40, 12, 10, 22
    idx_max, idx_tick = 110, 10

    def X(i):
        return ipadL + i * (iw - ipadL - ipadR) / (len(SCHOOL_YEARS) - 1)

    def Y(v):
        return ipadT + (idx_max - v) / idx_max * (ih - ipadT - ipadB)

    p = [f'<svg width="100%" viewBox="0 0 {iw} {ih}" role="img">']
    for v in range(0, idx_max + 1, idx_tick):
        p.append(f'<line x1="{ipadL}" y1="{Y(v):.1f}" x2="{iw-ipadR}" '
                 f'y2="{Y(v):.1f}" stroke="#e3e7ec"/>')
        if v % 20 == 0:
            p.append(f'<text x="{ipadL-6}" y="{Y(v)+4:.1f}" font-size="11" '
                     f'fill="#5c6470" text-anchor="end">{v}</text>')
    p.append(f'<line x1="{ipadL}" y1="{Y(100):.1f}" x2="{iw-ipadR}" '
             f'y2="{Y(100):.1f}" stroke="#595959" stroke-width="1.4"/>')
    for i, yr in enumerate(SCHOOL_YEARS):
        if i % 3 == 0 or i == len(SCHOOL_YEARS) - 1:
            p.append(f'<text x="{X(i):.1f}" y="{ih-6}" font-size="10" '
                     f'fill="#5c6470" text-anchor="middle">{yr}</text>')
    for b, color in zip(bands, colors):
        base = b["by_year"][2010]
        pts, circles = [], []
        for i, yr in enumerate(SCHOOL_YEARS):
            v = b["by_year"][yr]
            idx = v / base * 100
            pts.append(f"{X(i):.1f},{Y(idx):.1f}")
            tip = f'{b["label"]} {yr}年: {v:,}校（指数 {idx:.1f}）'
            circles.append(
                f'<circle cx="{X(i):.1f}" cy="{Y(idx):.1f}" r="4" '
                f'fill="{color}" stroke="transparent" stroke-width="10" '
                f'data-tip="{esc(tip)}"/>')
        p.append(f'<polyline fill="none" stroke="{color}" '
                 f'stroke-width="2.2" points="{" ".join(pts)}"/>')
        p.append("".join(circles))
    p.append("</svg>")
    legend = "　".join(
        f'<span><span class="sw" style="background:{c}"></span>'
        f'{esc(b["label"])}（{b["n"]:,}自治体）</span>'
        for b, c in zip(bands, colors))
    index_chart = "".join(p) + f'<div class="legend">{legend}</div>'

    # Municipalities with exactly one school, by year (same cohort).
    one_by_year = {y: [sum(1 for _, t in cohort if t[y][0] == 1), ""]
                   for y in SCHOOL_YEARS}
    one_chart = line_chart(SCHOOL_YEARS, [
        {"label": "1校の自治体数", "color": "#D55E00",
         "values": one_by_year}], w=680, h=150, unit="自治体",
        legend=False)

    no_pop_note = (f"人口が取得できず除外した自治体は{len(no_pop)}件です。"
                   if no_pop else
                   "対象自治体はすべて2010年国勢調査人口が取得できました。")
    return f"""<h2>小学校数の減り方と自治体の規模</h2>
<p class="small">自治体の規模（2010年国勢調査の総人口、2010年で固定）で分けると、学校数の減り方は規模で違います。対象は2010年と2025年の両年の学校数がある{len(cohort):,}自治体です（政令指定都市は市全体で1件。市制施行・政令市移行でコードが変わった自治体は系列をつなぎ、2011年以降に編入合併した自治体は合併前の値を現在の市域で合計しています。人口帯分けの2010年人口も同じ境域で合計しています）。{no_pop_note}学校数は小学校＋義務教育学校、休校・分校を含み、国立・公立・私立のすべてを含みます（所在地基準、5月1日現在）。</p>
{table}
<p class="small">割合は帯の合計同士の変化率です（帯の合計は数百校以上あるため割合を示しています）。帯の合計の割合は、その帯の典型的な自治体の値ではありません。帯の中でも大きめの自治体の動きが合計を左右します。1万人未満の区切りは、総務省が小規模市町村の目安として使う区切りに合わせています。</p>
<h3>自治体ごとの増減の内訳（2010年→2025年）</h3>
{bars}
<p class="small">帯ごとに、学校数が減らなかった自治体、1校・2校・3校以上減った自治体、増えた自治体の数です。棒の長さは自治体数で、帯の並びは人口順に固定しています（順位ではありません）。</p>
<h3>規模帯別の学校数合計の指数推移（2010年=100）</h3>
{index_chart}
<p class="small">点にカーソルを合わせる（タッチする）と、年と実数と指数が出ます。</p>
<h3>1校の自治体数の推移</h3>
{one_chart}
<p class="small">学校教育法第38条により、市町村は学齢児童を就学させるに必要な小学校（または義務教育学校）を設置しなければなりません。そのため自治体は原則として学校を0校にできません（市町村の組合による共同設置や、他の市町村への教育事務の委託が例外です）。2010年に1校だった自治体が2025年も1校のままなのは、この設置義務が床になっているためと考えられます。</p>
<div class="note">読み方: 学校数には休校中・分校の学校を含みます。数が減るのは学校が廃止された時点であり、児童がいなくなった時点より遅れて見えます。休校のまま残す自治体が多い小規模帯ほど、減少は小さく遅れて見える可能性があります。2010年以降の減少には、平成の合併の後に進んだ学校統廃合（遅行統合）も含まれます。規模帯は原因ではなく、ここに示すのは規模帯ごとの記述です。高齢化の進み方や面積など、規模と重なる条件が別にあります。</div>
"""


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


def change_markers(m, ref_month, ref_day):
    """(markers, dash_before) for merger changes on one chart.

    dash_before is the last year whose value was recombined by
    summation for a statistic with the given reference date.
    """
    markers, dash_before = [], None
    for c in m.get("changes", []):
        if c["change_type"] != "編入合併":
            continue
        y, mo, da = (int(x) for x in c["date"].split("-"))
        import datetime
        frac = y + (datetime.date(y, mo, da).timetuple().tm_yday - 1) / 365
        if all(abs(frac - f) > 1e-9 for f, _ in markers):
            names = "・".join(x["old_name"] for x in m["changes"]
                              if x["date"] == c["date"]
                              and x["change_type"] == "編入合併")
            markers.append((frac, f'{y}年{mo}月{da}日 {names}を編入合併'))
        boundary = y if (mo, da) > (ref_month, ref_day) else y - 1
        dash_before = max(dash_before or boundary, boundary)
    return markers, dash_before


def change_note_html(m):
    """Card note for municipalities with code changes (area_changes)."""
    notes = []
    for c in m.get("changes", []):
        y, mo, da = (int(x) for x in c["date"].split("-"))
        if c["change_type"] in ("市制施行", "政令指定都市移行"):
            notes.append(
                f'{y}年{mo}月{da}日に{c["old_name"]}から{c["change_type"]}'
                f'（{c["old_name"]}→{c["new_name"]}、区域は変わりません）。'
                f'それ以前の値は{c["old_name"]}の公表値をそのままつないでいます。')
    mergers = [c for c in m.get("changes", [])
               if c["change_type"] == "編入合併"]
    if mergers:
        by_date = defaultdict(list)
        for c in mergers:
            by_date[c["date"]].append(c["old_name"])
        events = "、".join(
            f'{int(dt[:4])}年{int(dt[5:7])}月{int(dt[8:10])}日に'
            f'{"・".join(names)}を編入合併'
            for dt, names in sorted(by_date.items()))
        breakdown = m.get("breakdown", {})
        years = sorted({y for comp in breakdown.values() for y in comp})
        # Only years where more than one component contributed.
        years = [y for y in years
                 if sum(1 for comp in breakdown.values() if y in comp) > 1]
        parts = []
        for y in years:
            comps = [(name, comp[y]) for (code, name), comp
                     in sorted(breakdown.items()) if y in comp]
            parts.append(f'{y}年 ' + "＋".join(f"{n}{v}校" for n, v in comps)
                         + f'＝{sum(v for _, v in comps)}校')
        breakdown_text = ("小学校数の内訳: " + "、".join(parts) + "。"
                          if parts else "")
        notes.append(
            f'{events}。合併前の値は、現在の市域（2025年時点の境域）に'
            f'合わせて旧自治体の公表値を合計した当サイトの算出値です'
            f'（出典の公表値ではありません）。グラフの紫の点線が合併時点、'
            f'破線の区間が合算した区間です。{breakdown_text}'
            f'正本CSVには当時の自治体の値をそのまま残しています。')
    if m["area_code"] == "22130":
        notes.append(
            "2024年1月1日に行政区が7区から3区に再編されました。"
            "区の境域が一部ずつ動くため区別の系列は組み替えておらず、"
            "このカードは市全体の系列のみを継続して表示しています。")
    if not notes:
        return ""
    return f'<div class="diff">{"".join(notes)}</div>'



AGE_ROWS = [("0", "0歳"), ("1", "1歳"), ("2", "2歳"), ("3plus", "3歳以上")]


def age_section_html(m):
    """Age breakdown: childcare applicants/users/waiting 2024-2026
    (residence, Apr 1) and kindergarten / yoho-renkei enrollment by
    single age in 2025 (location, May 1). Actual counts only; the two
    sources overlap and are not summed."""
    d = m["data"]

    def cell(key, year):
        v = d.get(key, {}).get(year, [None])[0]
        return f"{v:,}" if v is not None else "―"

    def change(key):
        a = d.get(key, {}).get(2024, [None])[0]
        b = d.get(key, {}).get(2026, [None])[0]
        if a is None or b is None:
            return "―"
        return f"{b - a:+,}"

    rows = []
    for age, label in AGE_ROWS:
        rows.append(
            f"<tr><td>{label}</td>"
            f"<td>{cell('age_applicants_' + age, 2026)}</td>"
            f"<td>{cell('age_users_' + age, 2024)}</td>"
            f"<td>{cell('age_users_' + age, 2025)}</td>"
            f"<td>{cell('age_users_' + age, 2026)}</td>"
            f"<td>{change('age_users_' + age)}</td>"
            f"<td>{cell('age_waiting_' + age, 2024)}</td>"
            f"<td>{cell('age_waiting_' + age, 2025)}</td>"
            f"<td>{cell('age_waiting_' + age, 2026)}</td></tr>")
    def total_cell(prefix, year):
        vals = [d.get(prefix + age, {}).get(year, [None])[0]
                for age, _ in AGE_ROWS]
        return "―" if any(v is None for v in vals) else f"{sum(vals):,}"
    def total_change():
        a = [d.get("age_users_" + age, {}).get(2024, [None])[0]
             for age, _ in AGE_ROWS]
        b = [d.get("age_users_" + age, {}).get(2026, [None])[0]
             for age, _ in AGE_ROWS]
        if any(v is None for v in a + b):
            return "―"
        return f"{sum(b) - sum(a):+,}"
    rows.append(
        "<tr><td><b>合計</b></td>"
        f"<td>{total_cell('age_applicants_', 2026)}</td>"
        f"<td>{total_cell('age_users_', 2024)}</td>"
        f"<td>{total_cell('age_users_', 2025)}</td>"
        f"<td>{total_cell('age_users_', 2026)}</td>"
        f"<td>{total_change()}</td>"
        f"<td>{total_cell('age_waiting_', 2024)}</td>"
        f"<td>{total_cell('age_waiting_', 2025)}</td>"
        f"<td>{total_cell('age_waiting_', 2026)}</td></tr>")
    table = ('<div class="tblwrap"><table class="agetbl"><thead><tr>'
             "<th>年齢</th><th>申込2026</th><th>利用2024</th><th>利用2025</th>"
             "<th>利用2026</th><th>利用の変化2024→2026</th>"
             "<th>待機2024</th><th>待機2025</th><th>待機2026</th>"
             f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>")
    age_colors = {"0": "#0072B2", "1": "#D55E00", "2": "#E69F00",
                  "3plus": "#009E73"}
    users_chart = line_chart([2024, 2025, 2026], [
        {"label": label, "color": age_colors[age],
         "values": d.get("age_users_" + age, {})}
        for age, label in AGE_ROWS], w=300, h=110, unit="人")
    legend = "　".join(
        f'<span style="color:{age_colors[age]}">■</span>{label}'
        for age, label in AGE_ROWS)
    kg = "　".join(f"{a}歳 {cell('kg_age_' + a, 2025)}人" for a in ("3", "4", "5"))
    yoho = "　".join(f"{a}歳 {cell('yoho_age_' + a, 2025)}人"
                     for a in ("0", "1", "2", "3", "4", "5"))
    prov = ("2026年度は熊本県データ未確定のため暫定値です。"
            if m["pref_name"] == "熊本県" else "")
    return f"""<div class="fac-sec">補助：年齢別（保育は居住地・4月1日、幼稚園・幼保連携型は所在地・5月1日）</div>
<div class="diff">保育利用者数の年齢別推移（2024〜2026年度）　{legend}</div>
{users_chart}
{table}
<div class="diff">利用は保育所・幼保連携型・幼稚園型等・地域型保育の4類型合計です（特例保育・企業主導型・地方単独事業は含みません）。{prov}</div>
<div class="diff">幼稚園在園者数（2025年、幼稚園型認定こども園を含む）: {kg}</div>
<div class="diff">幼保連携型認定こども園在園者数（2025年、1号・2号・3号すべて）: {yoho}</div>
<div class="diff">保育利用者数と幼稚園・幼保連携型在園者数は対象が重なるため、合計は「就園数」にはなりません。</div>
"""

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

    markers_apr, dash_apr = change_markers(m, 4, 1)
    markers_may, dash_may = change_markers(m, 5, 1)
    if small(users):
        preschool_chart = numbers_row(PRESCHOOL_YEARS, users)
    else:
        preschool_chart = line_chart(PRESCHOOL_YEARS, [
            {"label": "保育利用者数（4月1日・居住地）", "color": "#0072B2",
             "values": users, "dash_before": dash_apr},
            {"label": "0〜4歳人口（1月1日・住基）", "color": "#999999", "values": pop04, "dash": True},
        ], markers=markers_apr)
    if small(enroll) and small(enroll_comp):
        school_chart = numbers_row(SCHOOL_YEARS, enroll)
    else:
        school_chart = line_chart(SCHOOL_YEARS, [
            {"label": "小学校在籍者数（5月1日・所在地）", "color": "#009E73",
             "values": enroll, "dash_before": dash_may},
            {"label": "義務教育学校在籍者数", "color": "#E69F00", "values": enroll_comp},
            {"label": "5〜9歳人口（住基）", "color": "#999999", "values": pop59, "dash": True},
        ], breaks_before={2013, 2014}, markers=markers_may)
    # School-count trend: elementary + compulsory-education schools
    # (including suspended/branch schools), same series as the
    # school_events text below. Compulsory-education schools did not
    # exist before 2016 (not_applicable), so they add 0 in those years.
    schools_total = schools_total_of(d)
    # Preschool facilities (location basis): three main types. Nursery
    # is Oct 1, yoho-renkei/kindergarten May 1 (5-month offset, noted
    # on the page). Regional childcare is separate (break in 2018).
    preschool_fac_chart = line_chart(FACILITY_YEARS, [
        {"label": "保育所＋保育所型", "color": "#0072B2",
         "values": d.get("nursery_fac", {})},
        {"label": "幼保連携型", "color": "#009E73",
         "values": d.get("yoho_fac", {})},
        {"label": "幼稚園", "color": "#E69F00",
         "values": d.get("yochien_fac", {})},
    ], w=160, h=72, unit="園", sparse=True, svg_class="sm", axis="range")
    regional = diff_text(d.get("regional_fac", {}), reversed(FACILITY_YEARS),
                         unit="事業所")
    schools_chart = line_chart(SCHOOL_YEARS, [
        {"label": "小学校＋義務教育学校の数（休校・分校を含む）",
         "color": "#D55E00", "values": schools_total,
         "dash_before": dash_may},
    ], w=160, h=72, unit="校", legend=False, sparse=True,
        svg_class="sm", axis="range", markers=markers_may)
    events = school_events(m)
    events_html = ""
    if events:
        events_html = ('<div class="diff">学校数の変化（休校・分校を含む）: '
                       + esc("、".join(events)) + "</div>")
    if m["area_code"] in OSAKA_OUTSIDE_SCHOOLS:
        first, last, sname = OSAKA_OUTSIDE_SCHOOLS[m["area_code"]]
        events_html += (
            f'<div class="diff">学校数には大阪市外所在の大阪市立学校'
            f'（{esc(sname)}、{first}〜{last}年）を所在地基準で含めています'
            f'（原典では「大阪市外」の行）。学級数・在籍者数は学校別の'
            f'内訳が公表されていないため含めていません。</div>')
    applicants = diff_text(d.get("applicants", {}), reversed(PRESCHOOL_YEARS))
    return f"""<div class="card fac-card">
<div class="nm">{esc(m['name'])} <span class="small">{esc(m['area_code'])}</span></div>
{change_note_html(m)}
<div class="fac-sec">就学前施設数の推移（所在地基準、2015〜2024年）</div>
{preschool_fac_chart}
<div class="diff">保育所＋保育所型は10月1日、幼保連携型・幼稚園（幼稚園型含む）は5月1日現在。地域型保育（別枠）: {esc(regional)}。地方裁量型は含みません。</div>
<div class="fac-sec">学校数の推移（小学校＋義務教育学校、休校・分校を含む、所在地基準）</div>
{schools_chart}
{events_html}
<div class="fac-sec">補助：就学前（保育利用者数）</div>
{preschool_chart}
<div class="big">{esc(diff_text(users, reversed(PRESCHOOL_YEARS)))}</div>
<div class="diff">申込者数 {esc(applicants)}。利用者数は0〜5歳クラス相当、0〜4歳人口とは年齢幅が違います（割り算はしていません）。</div>
<div class="fac-sec">補助：待機児童数（4月1日・居住地）</div>
{waiting_html(m)}
{age_section_html(m)}
<div class="fac-sec">補助：小学校（在籍者数）</div>
{school_chart}
<div class="big">{esc(diff_text(enroll, reversed(SCHOOL_YEARS)))}</div>
<div class="diff">在籍者数は学校の所在地で数えます（組合立・越境通学を含む）。2016年以降に小学校から義務教育学校へ移った児童は、小学校在籍者数から抜けます（義務教育学校在籍者数は学校全体の人数です）。5〜9歳人口とは年齢幅も計上基準も違います。縦の破線は住基人口の定義・基準日の境目（2013・2014年）です。</div>
</div>"""


INDEX_JS = """
const PALETTE=["#0072B2","#D55E00","#009E73","#E69F00","#CC79A7","#56B4E9"];
function drawIndex(elId, cfg){
  const el=document.getElementById(elId); if(!el) return;
  const W=680,H=230,padL=44,padR=12,padT=10,padB=24;
  const years=cfg.years, maxV=cfg.max;
  const X=i=>padL+i*(W-padL-padR)/(years.length-1);
  const Y=v=>padT+(maxV-v)/maxV*(H-padT-padB);
  const checked=[...document.querySelectorAll('#'+elId+'-picker input:checked')].map(c=>c.value);
  let s=`<svg width="100%" viewBox="0 0 ${W} ${H}" role="img">`;
  for(let v=0;v<=maxV;v+=cfg.tick){const y=Y(v);
    s+=`<line x1="${padL}" y1="${y}" x2="${W-padR}" y2="${y}" stroke="#e3e7ec"/>`;
    s+=`<text x="${padL-6}" y="${y+4}" font-size="11" fill="#5c6470" text-anchor="end">${v}</text>`;}
  const y100=Y(100);
  s+=`<line x1="${padL}" y1="${y100}" x2="${W-padR}" y2="${y100}" stroke="#595959" stroke-width="1.4"/>`;
  years.forEach((yr,i)=>{s+=`<text x="${X(i)}" y="${H-6}" font-size="10" fill="#5c6470" text-anchor="middle">${yr}</text>`;});
  function line(it,col,width,points){
    const base=it.values[0]; if(!base) return "";
    let pts="",circles="";
    it.values.forEach((v,i)=>{ if(v==null) return;
      const idx=v/base*100, yy=Y(Math.min(idx,maxV));
      pts+=`${X(i).toFixed(1)},${yy.toFixed(1)} `;
      if(points){ const tip=`${it.name} ${years[i]}年: ${v.toLocaleString()}${cfg.unit}（指数 ${idx.toFixed(1)}）`;
        circles+=`<circle cx="${X(i)}" cy="${yy}" r="4" fill="${col}" stroke="transparent" stroke-width="10" data-tip="${tip}"/>`;
        if(idx>maxV) circles+=`<text x="${X(i)}" y="${yy-5}" font-size="11" fill="${col}" text-anchor="middle">▲</text>`; }
    });
    return `<polyline fill="none" stroke="${col}" stroke-width="${width}" points="${pts}"/>`+circles;
  }
  cfg.series.forEach(it=>{ if(it.code!=="national"&&!checked.includes(it.code)) s+=line(it,"#c9ced6",1,false); });
  cfg.series.forEach(it=>{ if(it.code==="national") s+=line(it,"#595959",2.2,true); });
  checked.forEach((code,i)=>{ const it=cfg.series.find(x=>x.code===code);
    if(it) s+=line(it,PALETTE[i%PALETTE.length],2.2,true); });
  s+="</svg>"; el.innerHTML=s;
  const lg=document.getElementById(elId+"-legend");
  if(lg){ let items=[`<span><span class="sw" style="background:#595959"></span>全国合計</span>`];
    checked.forEach((code,i)=>{ const it=cfg.series.find(x=>x.code===code);
      if(it) items.push(`<span><span class="sw" style="background:${PALETTE[i%PALETTE.length]}"></span>${it.name}</span>`); });
    lg.innerHTML=items.join(""); }
}
"""


def index_block(el_id, years, pref_series, national, max_v, tick, unit):
    """pref_series: [(code, name, {year: value})] in code order."""
    series = [{"code": "national", "name": "全国合計",
               "values": [national.get(y) for y in years]}]
    for code, name, vals in pref_series:
        series.append({"code": code, "name": name,
                       "values": [vals.get(y) for y in years]})
    cfg = {"years": years, "max": max_v, "tick": tick, "unit": unit,
           "series": series}
    picker = "".join(
        f'<label><input type="checkbox" value="{code}" '
        f'onchange="drawIndex(\'{el_id}\',window.{el_id}_cfg)"> {esc(name)}</label>'
        for code, name, _ in pref_series)
    return (f'<div id="{el_id}"></div><div class="legend" id="{el_id}-legend"></div>'
            f'<div class="picker" id="{el_id}-picker">{picker}</div>'
            f'<script>window.{el_id}_cfg={json.dumps(cfg, ensure_ascii=False)};'
            f'drawIndex("{el_id}",window.{el_id}_cfg);</script>')


EXTRA_CSS = """
.fac-card{content-visibility:auto;contain-intrinsic-size:auto 820px}
@media print{.fac-card{content-visibility:visible}}
.gl{stroke:#e3e7ec;fill:none}
.gt{font-size:9px;fill:#5c6470;text-anchor:end}
.gy{font-size:8px;fill:#5c6470;text-anchor:middle}
.bk{stroke:#b3541e;stroke-dasharray:3 3;fill:none}
.mg{stroke:#7a4a9e;stroke-dasharray:2 2;fill:none;stroke-width:2;stroke-opacity:.7}
.ln{fill:none;stroke-width:1.8}
.ln.dash{stroke-dasharray:4 3}
.pt circle{r:2.6px;stroke:transparent;stroke-width:9px;cursor:pointer}
.pt circle:hover{r:4px}
.sm .gt{font-size:6px}.sm .gy{font-size:5.5px}.sm .ln{stroke-width:1.2}.sm .pt circle{r:1.6px;stroke-width:7px}.sm .pt circle:hover{r:2.6px}
.fac-card .fac-sec{font-size:12px;font-weight:700;color:var(--acc);margin:10px 0 2px}
.numrow{display:flex;flex-wrap:wrap;gap:4px 8px;font-size:12px;margin:4px 0}
.numcell{white-space:nowrap}
.numyear{display:block;font-size:9px;color:var(--mut)}
.numbreak{color:#b3541e;font-weight:700;align-self:center}
.agetbl{font-size:11px}.agetbl th,.agetbl td{padding:2px 4px;text-align:right}.agetbl th:first-child,.agetbl td:first-child{text-align:left}
"""


def page(title, body, depth, extra_js=""):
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
document.addEventListener('pointermove',e=>{{const el=e.target.closest&&e.target.closest('[data-tip]');
if(el)showTip(e,el.getAttribute('data-tip'));else hideTip();}});
document.addEventListener('pointerdown',e=>{{const el=e.target.closest&&e.target.closest('[data-tip]');
if(el)showTip(e,el.getAttribute('data-tip'));}});
{extra_js}</script></body></html>"""


def main():
    breaks = load_breaks()
    munis, pref_totals, national_age = collect()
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
            "age_childcare_years": [2024, 2025, 2026],
            "age_enrollment_year": 2025,
            "breaks": [b for b in breaks],
            "municipalities": [
                dict({"area_code": m["area_code"], "name": m["name"],
                      "area_type": m["area_type"],
                      "data": {k: {str(y): v for y, v in vals.items()
                                   if not (k.startswith(("kg_age_", "yoho_age_"))
                                           and y != 2025)}
                               for k, vals in m["data"].items()}},
                     **({"area_changes": [{k: v for k, v in c.items() if k != "scope"}
                                          for c in m["changes"]]}
                        if m.get("changes") else {}))
                for m in lst],
        }
        with open(os.path.join(json_dir, code + ".json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        cards = "".join(card_html(m) for m in lst)
        body = f"""<nav class="crumbs"><a href="../../../index.html">トップ</a> ＞ <a href="../index.html">就学前・小学校</a> ＞ {esc(pname)}</nav>
<h1>{esc(pname)}の就学前・小学校</h1>
<p class="lede">市区町村ごとの施設数（就学前施設・小学校＋義務教育学校）の推移を先に、人数（保育利用者数・待機児童数・小学校在籍者数）を補助として後に並べたカードです。児童数は出生数に遅れてくる数字のため、このページでは施設の比較を主役にしています。政令指定都市は市全体で1件とし、区ごとの数は含みません。割り算による率は出さず、変化は実数の差で示します。順位付けはしません。</p>
<div class="note">読み方: 施設数は所在地基準です（保育所＋保育所型は10月1日現在、幼保連携型・幼稚園・小学校は5月1日現在。就学前施設数は2024年まで）。保育利用者数は4月1日・居住地基準（0〜5歳クラス相当）で、住基の0〜4歳人口（1月1日）とは年齢幅が違います。小学校在籍者数は5月1日・所在地基準で、住基の5〜9歳人口とは年齢幅も計上基準も違います。どちらも割り算の分母には使えません。各カードの縦軸はその自治体の値の範囲に合わせています（カードごとに目盛が違います。施設数の小さいグラフは変化が見えるよう0から始めない場合があり、下限と上限を目盛に示しています。人数のグラフは0から始まります）。点にカーソルを合わせる（タッチする）と年と実数が出ます。「―」は公表値がないこと（0とは別）、0は「0」と表示します。定義の境目では線を切り、境目をまたぐ増減は計算していません。市制施行・政令指定都市移行でコードが変わった自治体は、区域が変わらないため系列をつないでいます。編入合併した自治体は、合併前の値を現在の市域（2025年時点の境域）で合計して連続表示しています（紫の点線が合併時点、破線が合算区間。合算値は当サイトの算出値で、出典の公表値ではありません。帰属は各統計の基準日時点で有効だった境域によります）。組み替え表は reference/area_changes.csv、正本CSVの値は当時の自治体のままです。区再編（浜松市）の区別系列は、境域が一部ずつ動くため組み替えていません。{"大阪市は市外所在の大阪市立学校を含みません。学校数は所在地自治体（吹田市・柏原市は2010〜2025年、高槻市は分校開校の2011〜2025年）のカードに含めています（原典では「大阪市外」の行）。学級数・在籍者数は学校別の内訳が公表されていないため、所在地自治体にも大阪市にも含めていません。" if code == "27000" else ""}</div>
<div class="cards">{cards}</div>
<p class="small">出典: こども家庭庁「保育所等関連状況取りまとめ」、文部科学省「学校基本調査」、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」。データ: <a href="https://github.com/bon-taira/heibon-data">bon-taira/heibon-data</a>（表示用JSON: <a href="../../../data/facilities/{code}.json">{code}.json</a>）</p>"""
        with open(os.path.join(pref_dir, code + ".html"), "w", encoding="utf-8") as f:
            f.write(page(f"{pname}の就学前・小学校", body, depth=3))
        users = pref_totals.get((pname, "users"), {})
        waiting = pref_totals.get((pname, "waiting"), {})
        pdata = {k: {y: [v, ""] for y, v in pref_totals.get((pname, k), {}).items()}
                 for k in ("schools_elem", "schools_comp", "nursery_fac",
                           "yoho_fac", "yochien_fac")}
        for y in range(2010, 2016):
            pdata["schools_comp"].setdefault(y, [None, "not_applicable"])
        schools_latest = schools_total_of(pdata)[2025][0]
        preschool3_latest = preschool3_of(pdata)[2024][0]
        latest_users = users.get(max(users)) if users else None
        latest_waiting = waiting.get(max(waiting)) if waiting else None

        def fmt(v):
            return f"{v:,}" if v is not None else "―"
        pref_rows.append(
            f"<tr><td><a href='pref/{code}.html'>{esc(pname)}</a></td>"
            f"<td>{fmt(schools_latest)}</td><td>{fmt(preschool3_latest)}</td>"
            f"<td>{fmt(latest_users)}</td><td>{fmt(latest_waiting)}</td></tr>")

    break_items = "".join(
        f"<li>{esc(b['year'])}年: {esc(b['description'])}（{esc(b['display_rule'])}）</li>"
        for b in breaks)

    # ---- national / prefecture facility series for the top page ----
    def pref_data(pname):
        pd = {k: {y: [v, ""] for y, v in pref_totals.get((pname, k), {}).items()}
              for k in ("schools_elem", "schools_comp", "nursery_fac",
                        "yoho_fac", "yochien_fac", "regional_fac",
                        "users", "waiting")}
        for y in range(2010, 2016):  # compulsory-education schools: n/a
            pd["schools_comp"].setdefault(y, [None, "not_applicable"])
        return pd

    def plain(series):
        return {y: v[0] for y, v in series.items()}

    nat_schools, nat_preschool3 = {}, {}
    pref_schools, pref_preschool3 = [], []
    nat_parts = {k: {} for k in ("nursery_fac", "yoho_fac", "yochien_fac",
                                 "regional_fac", "users", "waiting")}
    for code, pname in prefs:
        pd = pref_data(pname)
        ps, pp = plain(schools_total_of(pd)), plain(preschool3_of(pd))
        pref_schools.append((code, pname, ps))
        pref_preschool3.append((code, pname, pp))
        for y, v in ps.items():
            if v is not None:
                nat_schools[y] = nat_schools.get(y, 0) + v
        for y, v in pp.items():
            if v is not None:
                nat_preschool3[y] = nat_preschool3.get(y, 0) + v
        for k in nat_parts:
            for y, v in pref_totals.get((pname, k), {}).items():
                nat_parts[k][y] = nat_parts[k].get(y, 0) + v

    def nat_chart(years, series_list, unit, breaks_before=()):
        lines = [{"label": label, "color": color,
                  "values": {y: [vals.get(y), ""] for y in years}}
                 for label, color, vals in series_list]
        return line_chart(years, lines, breaks_before=set(breaks_before),
                          w=680, h=210, unit=unit)

    schools_nat_chart = nat_chart(SCHOOL_YEARS, [
        ("小学校＋義務教育学校（休校・分校を含む）", "#D55E00", nat_schools)], "校")
    schools_nat_bars = diff_bars(SCHOOL_YEARS,
                                 {y: [nat_schools.get(y)] for y in SCHOOL_YEARS},
                                 unit="校", color="#D55E00")
    preschool_nat_chart = nat_chart(FACILITY_YEARS, [
        ("主要3類型合計", "#595959", nat_preschool3),
        ("保育所＋保育所型認定こども園（10月1日）", "#0072B2", nat_parts["nursery_fac"]),
        ("幼保連携型認定こども園（5月1日）", "#009E73", nat_parts["yoho_fac"]),
        ("幼稚園・幼稚園型含む（5月1日）", "#E69F00", nat_parts["yochien_fac"]),
    ], "園")
    preschool_nat_bars = diff_bars(FACILITY_YEARS,
                                   {y: [nat_preschool3.get(y)] for y in FACILITY_YEARS},
                                   unit="園", color="#595959")
    regional_nat_chart = nat_chart(FACILITY_YEARS, [
        ("地域型保育事業所数（別枠）", "#CC79A7", nat_parts["regional_fac"])],
        "事業所", breaks_before={2018})
    users_nat_chart = nat_chart(PRESCHOOL_YEARS, [
        ("保育利用者数（4月1日・居住地）", "#0072B2", nat_parts["users"])], "人")
    waiting_years = list(range(2018, 2027))
    waiting_nat_chart = nat_chart(waiting_years, [
        ("待機児童数（4月1日・居住地、新要領）", "#CC79A7",
         nat_parts["waiting"])], "人")

    # National age-specific charts (preschool-age-municipality).
    def nat_age(sid):
        return national_age.get(sid, {})

    age_users_chart = nat_chart(PRESCHOOL_YEARS, [
        ("0歳", "#0072B2", nat_age("childcare_all-users_age_0-total")),
        ("1・2歳", "#D55E00", nat_age("childcare_all-users_age_1_2-total")),
        ("3歳以上", "#009E73", nat_age("childcare_all-users_age_3plus-total")),
    ], "人")
    # Waiting by age: old regime 2015-2016, transition 2017 as a lone
    # point, new regime 2018 onward (breaks before 2017 and 2018).
    waiting_age_series = {}
    for age in ("0", "1_2", "3plus"):
        merged = {}
        for regime in ("old_2015_2016", "transition_2017", "new_2018plus"):
            merged.update(nat_age(
                f"childcare_all-waiting_children_age_{age}-total-{regime}"))
        waiting_age_series[age] = merged
    age_waiting_chart = nat_chart(PRESCHOOL_YEARS, [
        ("0歳", "#0072B2", waiting_age_series["0"]),
        ("1・2歳", "#D55E00", waiting_age_series["1_2"]),
        ("3歳以上", "#009E73", waiting_age_series["3plus"]),
    ], "人", breaks_before={2017, 2018})
    # Kindergarten / yoho-renkei enrollment by single age: national =
    # sum of prefecture rows.
    def pref_age_sum(key):
        out = {}
        for code, pname in prefs:
            for y, v in pref_totals.get((pname, key), {}).items():
                out[y] = out.get(y, 0) + v
        return out

    kg_age_chart = nat_chart(SCHOOL_YEARS, [
        ("3歳", "#0072B2", pref_age_sum("kg_age_3")),
        ("4歳", "#D55E00", pref_age_sum("kg_age_4")),
        ("5歳", "#009E73", pref_age_sum("kg_age_5")),
    ], "人", breaks_before={2015})
    yoho_years = list(range(2015, 2026))
    yoho_colors = ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#56B4E9"]
    yoho_age_chart = nat_chart(yoho_years, [
        (f"{a}歳", yoho_colors[a], pref_age_sum(f"yoho_age_{a}"))
        for a in range(6)
    ], "人")


    # Index axis: schools measured 66.0-98.8 in 2025 (max 100.3 over the
    # period), so the births-page cap of 120 (ticks of 20) never clamps.
    # Preschool 3-type total measured 78.5-144.1 in 2024 with 3
    # prefectures above 120; cap is widened to 150 (ticks of 25) so
    # those prefectures are shown in full instead of clamped with ▲.
    schools_index = index_block("idxschools", SCHOOL_YEARS, pref_schools,
                                nat_schools, 120, 20, "校")
    preschool_index = index_block("idxpreschool", FACILITY_YEARS,
                                  pref_preschool3, nat_preschool3, 150, 25, "園")

    # ---- distribution tables (municipality counts per size class) ----
    def muni_values(fn, year):
        return [fn(m["data"]).get(year, [None])[0] for m in munis.values()]

    schools_dist = dist_table(
        [(0, 0, "0校"), (1, 1, "1校"), (2, 2, "2校"), (3, 4, "3〜4校"),
         (5, 9, "5〜9校"), (10, 19, "10〜19校"), (20, 10**9, "20校以上")],
        [("2010年", muni_values(schools_total_of, 2010)),
         ("2025年", muni_values(schools_total_of, 2025))])
    enroll_dist = dist_table(
        [(0, 0, "0人"), (1, 49, "1〜49人"), (50, 99, "50〜99人"),
         (100, 499, "100〜499人"), (500, 999, "500〜999人"),
         (1000, 4999, "1,000〜4,999人"), (5000, 10**9, "5,000人以上")],
        [("2010年", [m["data"].get("enrollment_elem", {}).get(2010, [None])[0]
                    for m in munis.values()]),
         ("2025年", [m["data"].get("enrollment_elem", {}).get(2025, [None])[0]
                    for m in munis.values()])])
    waiting_dist = dist_table(
        [(0, 0, "0人"), (1, 9, "1〜9人"), (10, 49, "10〜49人"),
         (50, 99, "50〜99人"), (100, 10**9, "100人以上")],
        [(f"{y}年度", [m["data"].get("waiting", {}).get(y, [None])[0]
                       for m in munis.values()])
         for y in (2018, 2022, 2026)])

    # Age-specific childcare users, 3-year change 2024 -> 2026:
    # municipality distribution and prefecture comparison (people page).
    def age_change(m, age):
        vals = m["data"].get("age_users_" + age, {})
        a = vals.get(2024, [None])[0]
        b = vals.get(2026, [None])[0]
        return None if a is None or b is None else b - a

    age_change_dist = dist_table(
        [(-10**9, -100, "−100人以下"), (-99, -10, "−99〜−10人"),
         (-9, -1, "−9〜−1人"), (0, 0, "0人"), (1, 9, "1〜9人"),
         (10, 99, "10〜99人"), (100, 10**9, "100人以上")],
        [(label, [age_change(m, age) for m in munis.values()])
         for age, label in AGE_ROWS])
    pref_age_rows = []
    pref_age_change = {}
    for code, pname in prefs:
        lst = by_pref.get(pname, [])
        changes = {}
        for age, label in AGE_ROWS:
            vals24 = [m["data"].get("age_users_" + age, {}).get(2024, [None])[0]
                      for m in lst]
            vals26 = [m["data"].get("age_users_" + age, {}).get(2026, [None])[0]
                      for m in lst]
            if all(v is not None for v in vals24 + vals26):
                changes[age] = sum(vals26) - sum(vals24)
        pref_age_change[pname] = changes
    # Colored table (red = increase, blue = decrease, alpha by size).
    _all = [v for ch in pref_age_change.values() for v in ch.values()]
    _mx = max(abs(min(_all)), abs(max(_all))) if _all else 1

    def _cell(v):
        if v is None:
            return "<td>―</td>"
        alpha = min(abs(v) / _mx, 1) * 0.55
        rgb = "214,40,40" if v > 0 else "40,90,214" if v < 0 else "0,0,0"
        return (f'<td style="background:rgba({rgb},{alpha:.2f})">'
                f"{v:+,}</td>")

    for code, pname in prefs:
        changes = pref_age_change.get(pname, {})
        cells = "".join(_cell(changes.get(age)) for age, _ in AGE_ROWS)
        total = sum(changes.values()) if len(changes) == 4 else None
        pref_age_rows.append(
            f'<tr><td><a href="pref/{code}.html">{esc(pname)}</a></td>{cells}'
            f"{_cell(total)}</tr>")
    # Four diverging bar panels, one per age band (code order, no
    # ranking, shared vertical scale across panels).
    age_bar_colors = {"0": "#0072B2", "1": "#D55E00", "2": "#E69F00",
                      "3plus": "#009E73"}
    all_changes = [v for ch in pref_age_change.values() for v in ch.values()]
    mx = max(abs(min(all_changes)), abs(max(all_changes))) if all_changes else 1
    bw, bh, padl, padr, padt, padb = 680, 230, 48, 8, 22, 46
    mid = padt + (bh - padt - padb) / 2
    scale = (bh - padt - padb) / 2 / mx
    slot_w = (bw - padl - padr) / 47
    panels = []
    for age, label in AGE_ROWS:
        parts = [f'<svg width="100%" viewBox="0 0 {bw} {bh}" role="img">',
                 f'<text x="{padl}" y="14" font-size="13" '
                 f'fill="{age_bar_colors[age]}">{label}（2024年度→2026年度の変化）</text>']
        for frac in (-1, -0.5, 0, 0.5, 1):
            y = mid - frac * mx * scale
            parts.append(f'<path class="gl" d="M{padl} {y:.1f}H{bw - padr}"/>')
            parts.append(f'<text class="gt" x="{padl - 4}" y="{y + 3:.0f}">'
                         f"{round(frac * mx):,}</text>")
        for i, (code, pname) in enumerate(prefs):
            v = pref_age_change.get(pname, {}).get(age)
            gx = padl + i * slot_w
            if v is not None:
                y = mid - max(v, 0) * scale
                hgt = max(abs(v) * scale, 1)
                parts.append(
                    f'<rect x="{gx + slot_w * 0.1:.1f}" y="{y:.1f}" '
                    f'width="{slot_w * 0.8:.1f}" height="{hgt:.1f}" '
                    f'fill="{age_bar_colors[age]}">'
                    f"<title>{esc(pname)} {label} {v:+,}人</title></rect>")
            short = pname.replace("都", "").replace("府", "").replace("県", "")
            parts.append(
                f'<text class="gy" x="{gx + slot_w / 2:.1f}" y="{bh - 30}" '
                f'text-anchor="end" transform="rotate(-60 '
                f'{gx + slot_w / 2:.1f} {bh - 30})">{esc(short)}</text>')
        parts.append("</svg>")
        panels.append("".join(parts))
    # Municipalities whose total users fell, by prefecture (counts only).
    def muni_total_change(m):
        vals = [age_change(m, age) for age, _ in AGE_ROWS]
        return None if any(v is None for v in vals) else sum(vals)
    decline_rows = []
    n_down = n_flat = n_up = 0
    for code, pname in prefs:
        chs = [muni_total_change(m) for m in by_pref.get(pname, [])]
        chs = [c for c in chs if c is not None]
        down = sum(1 for c in chs if c < 0)
        flat = sum(1 for c in chs if c == 0)
        up = sum(1 for c in chs if c > 0)
        n_down += down; n_flat += flat; n_up += up
        decline_rows.append(
            f'<tr><td><a href="pref/{code}.html">{esc(pname)}</a></td>'
            f"<td>{len(chs):,}</td><td>{down:,}</td><td>{flat:,}</td>"
            f"<td>{up:,}</td>{_cell(sum(chs))}</tr>")
    decline_table = "".join(decline_rows)
    # Same change by municipality size (2024 total users).
    size_bands = [(0, 100, "100人未満"), (100, 300, "100〜300人"),
                  (300, 500, "300〜500人"), (500, 1000, "500〜1,000人"),
                  (1000, 2000, "1,000〜2,000人"), (2000, 5000, "2,000〜5,000人"),
                  (5000, 10000, "5,000〜1万人"), (10000, 30000, "1万〜3万人"),
                  (30000, 10**9, "3万人以上")]
    size_rows = []
    all_munis = [m for lst in by_pref.values() for m in lst]
    for lo, hi, label in size_bands:
        sel = []
        for m in all_munis:
            vals24 = [m["data"].get("age_users_" + age, {}).get(2024, [None])[0]
                      for age, _ in AGE_ROWS]
            if any(v is None for v in vals24):
                continue
            t24 = sum(vals24)
            chg = muni_total_change(m)
            if lo <= t24 < hi and chg is not None:
                sel.append((t24, chg))
        if not sel:
            continue
        down = sum(1 for _, c in sel if c < 0)
        size_rows.append(
            f"<tr><td>{label}</td><td>{len(sel):,}</td><td>{down:,}</td>"
            f"{_cell(sum(c for _, c in sel))}</tr>")
    size_table = "".join(size_rows)

    pref_age_chart = "".join(panels)
    pref_age_legend = "　".join(
        f'<span style="color:{age_bar_colors[age]}">■</span>{label}'
        for age, label in AGE_ROWS)

    body = f"""<nav class="crumbs"><a href="../../index.html">トップ</a> ＞ 就学前・小学校</nav>
<h1>市区町村別の就学前・小学校（施設数）</h1>
<p class="lede">このページは施設数（ハコモノ）です。就学前施設と小学校＋義務教育学校の数を、全国合計・都道府県比較・市区町村の分布で実数のまま置いています。人数（保育利用者数・待機児童数・年齢別の在園者数）は<a href="people.html">人数のページ</a>に分けました。児童数は出生数に遅れてくる数字のため、在籍者数の全国・都道府県の推移は<a href="../births/index.html">出生数ページ</a>に譲ります。</p>
<div class="note">割り算による率（利用率など）は出しません。施設数は所在地基準、保育利用者数・待機児童数は居住地基準です。順位付けはしません。定義の境目では線を切り、境目をまたぐ増減は計算しません（前年差バーでは「—」と示します）。</div>
<h2>全国の施設数（47都道府県の合計、実数）</h2>
<h3>小学校＋義務教育学校数（5月1日・所在地基準、休校・分校を含む）</h3>
{schools_nat_chart}
<p class="small">前年差（校）</p>
{schools_nat_bars}
<p class="small">義務教育学校は2016年創設です。小学校と義務教育学校を合算しているため、移行分は合計の中で相殺されます。</p>
<h3>就学前施設数・主要3類型（所在地基準、2015〜2024年）</h3>
{preschool_nat_chart}
<p class="small">主要3類型合計の前年差（園）</p>
{preschool_nat_bars}
<p class="small">主要3類型は保育所＋保育所型認定こども園、幼保連携型認定こども園、幼稚園（幼稚園型認定こども園を含む）の合計です。地方裁量型認定こども園と地域型保育は含まれていません。保育所＋保育所型は10月1日現在、幼保連携型・幼稚園は5月1日現在で、合計の中で基準日が5か月ずれます（その間に類型が移った園は二重計上または欠落しえます）。保育所＋保育所型の2025年分がまだないため、合計は2024年までです。類型単独の増減には、園が残ったまま認定こども園へ移る分が含まれます。</p>
<h3>地域型保育事業所数（別枠、所在地基準）</h3>
{regional_nat_chart}
<p class="small">2015〜2017年は小規模保育のみ、2018年以降は地域型保育全体です。対象範囲が広がった境目（2018年）で線を切っています。居宅訪問型など、施設を持たない形態も含まれます。</p>
<h2>都道府県同士の変化を比べる（指数）</h2>
<p class="small">47都道府県すべてを薄い灰色で描き、選んだ都道府県だけ色を付けます（全国合計は濃い灰色）。都道府県の並びは団体コード順で、順位は出しません。点にカーソルを合わせると実数と指数が出ます。</p>
<h3>小学校＋義務教育学校数（2010年を100とした指数、所在地基準）</h3>
{schools_index}
<p class="small">縦軸は上限120・20刻みで固定しています（実測では2025年の指数は66.0〜98.8で、上限に届く県はありません）。</p>
<h3>就学前施設数・主要3類型合計（2015年を100とした指数、所在地基準）</h3>
{preschool_index}
<p class="small">縦軸は上限150・25刻みで固定しています。2024年の指数は78.5〜144.1で、120を超える県が3県あるため、出生数ページの上限120ではなく150まで広げ、頭打ちにせずそのまま描いています。合計の範囲と基準日のずれは上の注記のとおりです。</p>
<h2>市区町村の分布</h2>
<h3>学校数（小学校＋義務教育学校）の階級別自治体数</h3>
{schools_dist}
<p class="small">0校は「市区町村内に学校が所在しない」ことで、子どもがいない意味ではありません（組合立の学校が隣の自治体にある場合などがあります）。政令指定都市は市全体で1件です。単位は各年の市区町村です。</p>
{school_decline_by_size(munis)}
<h2>人数はこちら</h2>
<p>保育利用者数・待機児童数・年齢別の在園者数は、<a href="people.html">人数のページ</a>に分けました。市区町村ごとの人数は、各都道府県ページのカードに施設数と並べて残しています。</p>
<h2>都道府県から見る</h2>
<p class="small">学校数（2025年）・就学前主要3類型合計（2024年）・保育利用者数（2026年度）・待機児童数（2026年度、新要領）の実数です。都道府県の並びは団体コード順です。</p>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>学校数（校）</th><th>就学前主要3類型（園）</th><th>保育利用者数（人）</th><th>待機児童数（人）</th></tr></thead><tbody>{''.join(pref_rows)}</tbody></table></div>
<h2>定義の境目（段差）</h2>
<p class="small">次の境目では線を切り、境目をまたぐ増減は計算しません（段差表 reference/breaks.csv をデータとして持ち、表示はそこから作っています）。</p>
<ul>{break_items}</ul>
<h2>データについて</h2>
<p>市区町村の境域の変更については、市制施行・政令指定都市移行（区域不変）は系列をつなぎ、編入合併は合併前の値を現在の市域（2025年時点の境域）で合計して表示しています（合算値は当サイトの算出値です）。組み替え表は <a href="https://github.com/bon-taira/heibon-data/blob/main/reference/area_changes.csv">reference/area_changes.csv</a> に置き、正本CSVの値は当時の自治体のまま残しています。出生数ページにも同じ原則を適用しています（2010年の合併分を含む）。</p>
<p>正本は正規化した縦持ちCSV（事実表＋系列辞書・地域辞書・注記辞書）で、結合すると16列の縦持ちCSVに完全一致します。配布用に結合済み16列の都道府県別CSV（zip）と全国Parquetを用意します。施設種別・設置者別・学級数・定員などの内訳は、正本データに収録しています（このページのカードには主系列だけを出しています）。企業主導型保育・認可外保育施設、特別支援学校の小学部は含まれていません。年齢別の系列は companion データセット preschool-age-municipality（保育の申込・利用・待機の年齢別2024〜2026年度と全国年齢区分2015〜2026年度、幼稚園・幼保連携型の年齢別在園者数）に同じ正規化形式で置き、このページは両データセットから生成しています。</p>
<p>出典: こども家庭庁「保育所等関連状況取りまとめ」、文部科学省「学校基本調査」、厚生労働省「社会福祉施設等調査」、総務省「住民基本台帳に基づく人口、人口動態及び世帯数調査」、総務省統計局「平成22年国勢調査 都道府県・市区町村別主要統計表」（人口帯分けに使用）を基に平凡生活が加工して作成。ライセンス: 加工部分は CC BY 4.0 です。</p>"""
    with open(os.path.join(SITE, "datasets", "facilities", "index.html"), "w", encoding="utf-8") as f:
        f.write(page("市区町村別の就学前・小学校（施設数）", body, depth=2,
                     extra_js=INDEX_JS))

    people_body = f"""<nav class="crumbs"><a href="../../index.html">トップ</a> ＞ <a href="index.html">就学前・小学校（施設数）</a> ＞ 人数</nav>
<h1>市区町村別の就学前・小学校（人数）</h1>
<p class="lede">このページは人数です。保育利用者数・待機児童数と、年齢別の在園者数を実数のまま置いています。施設数（ハコモノ）は<a href="index.html">施設数のページ</a>に分けました。児童数は出生数に遅れてくる数字のため、在籍者数の全国・都道府県の推移は<a href="../births/index.html">出生数ページ</a>に譲ります。</p>
<div class="note">割り算による率（利用率など）は出しません。保育利用者数・待機児童数は居住地基準、幼稚園・幼保連携型の在園者数は所在地基準です。順位付けはしません。定義の境目では線を切り、境目をまたぐ増減は計算しません。</div>
<h2>人数の全国合計</h2>
<h3>保育利用者数（4月1日・居住地基準、2015〜2026年度）</h3>
{users_nat_chart}
<h3>待機児童数（4月1日・居住地基準、新要領の2018年度以降）</h3>
{waiting_nat_chart}
<p class="small">在籍者数の全国・都道府県の推移は、出生数に遅れてくる数字のため<a href="../births/index.html">出生数ページ</a>を見てください。市区町村ごとの在籍者数は各都道府県ページのカードに残しています。</p>
<h2>年齢別の人数（全国）</h2>
<p class="small">保育の利用児童数と待機児童数は4月1日・居住地基準で、利用児童数は保育所・幼保連携型認定こども園・幼稚園型認定こども園等・地域型保育事業の4類型合計です（特例保育・企業主導型・地方単独事業は含みません）。2026年度は熊本県データ未確定のため暫定値です。市区町村別の年齢内訳（0歳・1歳・2歳・3歳以上）は2024年度から公表されており、各都道府県ページのカードに2024〜2026年度の実数を置いています。</p>
<h3>保育利用児童数・年齢区分別（2015〜2026年度）</h3>
{age_users_chart}
<h3>待機児童数・年齢区分別（2015〜2026年度、定義の境目で線を切る）</h3>
{age_waiting_chart}
<p class="small">待機児童数は2015・2016年度が旧要領、2017年度が新旧混在の移行年（単独の点）、2018年度以降が新要領です。境目をまたぐ増減は計算しません。待機児童0人は、需要が満たされた意味ではありません。</p>
<h3>幼稚園在園者数・年齢別（5月1日・所在地基準、2010〜2025年）</h3>
{kg_age_chart}
<p class="small">幼稚園型認定こども園を含みます。3歳には、本年度に満3歳になって入園した子を含みます。2015年の段差には、幼保連携型認定こども園が幼稚園の集計から分かれた影響が含まれるため、線を切っています。</p>
<h3>幼保連携型認定こども園在園者数・年齢別（5月1日・所在地基準、2015〜2025年）</h3>
{yoho_age_chart}
<p class="small">1号・2号・3号認定のすべてを含みます。保育利用児童数（4月1日・居住地）とは基準日も計上基準も対象も違うため、幼稚園・幼保連携型の在園者数と単純に合計しても「就園数」にはなりません（幼保連携型の2・3号と幼稚園型の2・3号は保育利用児童数にも入っています）。</p>
<h2>年齢別・3年間の変化（2024→2026年度）</h2>
<p class="small">保育利用者数（4類型合計、4月1日・居住地基準）の、2024年度から2026年度への変化です。比較がこの3年間なのは、市区町村別の年齢内訳（0歳・1歳・2歳・3歳以上）が公表され始めたのが2024年度で、それ以前の市区町村別・年齢別のデータがないためです。全国の年齢区分別（0歳・1・2歳・3歳以上）は2015年度からありますが、1歳と2歳を分けた市区町村別の変化は2024年度以降しか作れません。都道府県別の年齢内訳も公表表にはなく、このページの都道府県の数字は市区町村の合計なので、同じく2024年度以降だけです。2026年度は熊本県データ未確定のため暫定値で、熊本県とその市区町村の変化は確定値で動く可能性があります。市区町村ごとの年齢別推移グラフと実数は、各都道府県ページのカードに置いています。</p>
<h3>都道府県で比べる（2024年度→2026年度、年齢別の変化、単位：人）</h3>
<p class="small">{pref_age_legend}　都道府県の並びは団体コード順で、順位は出しません。棒にカーソルを合わせると実数が出ます。下の表は増加を赤、減少を青で塗っています（濃さは変化の大きさ）。</p>
{pref_age_chart}
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>0歳</th><th>1歳</th><th>2歳</th><th>3歳以上</th><th>合計</th></tr></thead><tbody>{''.join(pref_age_rows)}</tbody></table></div>
<h3>利用者数が減った市区町村の数（2024年度→2026年度、合計）</h3>
<p class="small">年齢合計の保育利用者数が2024年度から2026年度に減った市区町村は、全国{n_down:,}市区町村、横ばい{n_flat:,}、増えた市区町村は{n_up:,}です。合計の変化は全国で−58,302人で、年齢別では0歳+1,533人、1歳−11,671人、2歳−21,146人、3歳以上−27,018人です。都道府県の並びは団体コード順で、順位は出しません。率は出さず、市区町村数のまま置いています。</p>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>市区町村数</th><th>減った</th><th>横ばい</th><th>増えた</th><th>合計の変化（人）</th></tr></thead><tbody>{decline_table}</tbody></table></div>
<h3>市区町村の規模別に見た変化（2024年度→2026年度）</h3>
<p class="small">2024年度の保育利用者数（年齢合計）の規模で市区町村を分けた表です。小さい市区町村ほど、減った市区町村の数も、合計の減少幅も大きくなっています。率は出さず、市区町村数と人数のまま置いています。</p>
<div class="tblwrap"><table><thead><tr><th>2024年度利用者数</th><th>市区町村数</th><th>減った</th><th>合計の変化（人）</th></tr></thead><tbody>{size_table}</tbody></table></div>
<h3>市区町村の変化の分布（2024年度→2026年度、年齢別、単位：市区町村数）</h3>
{age_change_dist}
<p class="small">政令指定都市は市全体で1件です。変化の大きさは市区町村の規模にもよるため、率ではなく人数の変化のまま置いています。</p>
<h2>市区町村の分布</h2>
<h3>小学校在籍者数の規模階級別自治体数</h3>
{enroll_dist}
<p class="small">小学校の在籍者数（所在地基準）です。2016年以降に義務教育学校へ移った児童は含まれません。</p>
<h3>待機児童数の階級別自治体数（新要領の2018年度以降）</h3>
{waiting_dist}
<p class="small">待機児童0人は、需要が満たされた意味ではありません。</p>
<h2>都道府県から見る</h2>
<p class="small">市区町村ごとの人数は、各都道府県ページのカードに施設数と並べて置いています。都道府県の並びは団体コード順です。</p>
<div class="tblwrap"><table><thead><tr><th>都道府県</th><th>学校数（校）</th><th>就学前主要3類型（園）</th><th>保育利用者数（人）</th><th>待機児童数（人）</th></tr></thead><tbody>{''.join(pref_rows)}</tbody></table></div>
<h2>データについて</h2>
<p>正本は正規化した縦持ちCSV（事実表＋系列辞書・地域辞書・注記辞書）で、結合すると16列の縦持ちCSVに完全一致します。年齢別の系列は companion データセット preschool-age-municipality（保育の申込・利用・待機の年齢別2024〜2026年度と全国年齢区分2015〜2026年度、幼稚園・幼保連携型の年齢別在園者数）に同じ正規化形式で置き、このページは両データセットから生成しています。定義の境目と境域変更の扱いは<a href="index.html">施設数のページ</a>と同じです。</p>
<p>出典: こども家庭庁「保育所等関連状況取りまとめ」、文部科学省「学校基本調査」を基に平凡生活が加工して作成。ライセンス: 加工部分は CC BY 4.0 です。</p>"""
    with open(os.path.join(SITE, "datasets", "facilities", "people.html"), "w", encoding="utf-8") as f:
        f.write(page("市区町村別の就学前・小学校（人数）", people_body, depth=2,
                     extra_js=INDEX_JS))
    total_files = sum(len(files) for _, _, files in os.walk(SITE))
    print(f"built facilities site: {len(prefs)} prefecture pages, "
          f"{sum(len(v) for v in by_pref.values())} municipality cards, site files={total_files}")


if __name__ == "__main__":
    main()
