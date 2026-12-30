#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 案件统计图（V6 精简版）：横条 / 玫瑰 / 竖柱 / 百点方阵 / 环形 / 哑铃 / 资金流向 / 日期区间胶囊。

所有数字由底稿算出，不写死；无数据的图给「无数据」占位而不是画假柱子。
"""
import html
import math

ETYPE = {"comm": "沟通往来", "agree": "协议约定", "pay": "款项往来", "perf": "履行",
         "notice": "通知催告", "decision": "决定审批", "proc": "诉讼程序", "other": "其他"}
INK, MUTED, ACCENT, ACCENT2, LINE = "#1a1a1a", "#777", "#9a1c1c", "#1f4d3a", "#e0dcd3"
PALETTE = ["#9a1c1c", "#1f4d3a", "#8a5610", "#3d5a80", "#6b4c7a", "#7a6a52", "#2f6f6f", "#a02a18"]


def _esc(s):
    return html.escape(str(s if s is not None else ""))


def _panel(x, y, w, h, title):
    a = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#fff" stroke="{LINE}"/>',
         f'<text x="{x + 16}" y="{y + 26}" font-size="14" font-weight="700" fill="{INK}">{_esc(title)}</text>']
    return a


def _nodata(x, y, msg="无数据"):
    return [f'<text x="{x + 16}" y="{y + 50}" font-size="12" fill="{MUTED}">{_esc(msg)}</text>']


def _hbar(x, y, w, h, rows, maxlab=8):
    """rows: [(label, n)] → 横条。"""
    a = []
    if not rows:
        return _nodata(x, y)
    mx = max(n for _, n in rows) or 1
    bw = w - 180
    for i, (lab, n) in enumerate(rows[:maxlab]):
        yy = y + 44 + i * 26
        a.append(f'<text x="{x + 90}" y="{yy + 13}" font-size="12" fill="{INK}" text-anchor="end">{_esc(str(lab)[:6])}</text>')
        a.append(f'<rect x="{x + 98}" y="{yy}" width="{max(2, round(bw * n / mx))}" height="16" rx="3" fill="{ACCENT}"/>')
        a.append(f'<text x="{x + 104 + round(bw * n / mx)}" y="{yy + 13}" font-size="12" fill="{MUTED}">{n}</text>')
    return a


def _vbar(x, y, w, h, rows):
    """rows: [(label, n)] → 竖柱（按月份等时序）。"""
    a = []
    if not rows:
        return _nodata(x, y)
    rows = rows[:12]
    mx = max(n for _, n in rows) or 1
    base = y + h - 26
    top = y + 46
    n = len(rows)
    step = (w - 60) / max(1, n)
    bwid = max(6, min(34, step * 0.55))
    for i, (lab, v) in enumerate(rows):
        cx = x + 30 + step * i + step / 2
        bh = (base - top) * v / mx
        a.append(f'<rect x="{cx - bwid / 2:.0f}" y="{base - bh:.0f}" width="{bwid:.0f}" height="{bh:.0f}" rx="2" fill="{ACCENT2}"/>')
        a.append(f'<text x="{cx:.0f}" y="{base - bh - 4:.0f}" font-size="10" fill="{MUTED}" text-anchor="middle">{v}</text>')
        a.append(f'<text x="{cx:.0f}" y="{base + 14:.0f}" font-size="9" fill="{MUTED}" text-anchor="middle">{_esc(lab[-5:])}</text>')
    return a


def _rose(x, y, w, h, rows):
    """南丁格尔玫瑰：扇形半径 ∝ sqrt(占比)，图例统一放右侧（不在扇区旁挤标签）。"""
    a = []
    if not rows:
        return _nodata(x, y)
    total = sum(n for _, n in rows) or 1
    cx, cy = x + 130, y + h / 2 + 18
    rmax = min(150, h / 2 - 44)
    ang = -math.pi / 2
    for i, (lab, n) in enumerate(rows[:8]):
        frac = n / total
        sweep = 2 * math.pi * frac
        if sweep <= 0:
            continue
        r = max(14, rmax * math.sqrt(frac))
        a1, a2 = ang, ang + sweep
        large = 1 if sweep > math.pi else 0
        x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
        x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)
        col = PALETTE[i % len(PALETTE)]
        a.append(f'<path d="M{cx} {cy} L{x1:.1f} {y1:.1f} A{r:.1f} {r:.1f} 0 {large} 1 {x2:.1f} {y2:.1f} z" '
                 f'fill="{col}" fill-opacity="0.82" stroke="#fff" stroke-width="1.2"/>')
        ang = a2
    lx = x + 270
    for i, (lab, n) in enumerate(rows[:8]):
        ly = y + 56 + i * 22
        col = PALETTE[i % len(PALETTE)]
        a.append(f'<rect x="{lx}" y="{ly - 9}" width="10" height="10" rx="2" fill="{col}"/>')
        a.append(f'<text x="{lx + 16}" y="{ly}" font-size="11" fill="{INK}">{_esc(str(lab)[:6])} '
                 f'<tspan fill="{MUTED}">{n} 项 · {round(100 * n / total)}%</tspan></text>')
    return a


def _dot_matrix(x, y, w, h, with_ev, total):
    """百点方阵：每件事实一个点；实心=有证据编号，空心=待补。"""
    a = []
    if total == 0:
        return _nodata(x, y)
    per = 20
    r = 5
    for i in range(total):
        cx = x + 18 + (i % per) * 17
        cy = y + 48 + (i // per) * 17
        fill = ACCENT if i < with_ev else "none"
        stroke = ACCENT if i < with_ev else "#b9b2a6"
        a.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
    pct = round(100 * with_ev / total)
    a.append(f'<text x="{x + 16}" y="{y + h - 14}" font-size="12" fill="{MUTED}">有证据编号 {with_ev} / {total}（{pct}%）</text>')
    return a


def _donut(x, y, w, h, key_n, total):
    a = []
    if total == 0:
        return _nodata(x, y)
    cx, cy, r = x + w / 2, y + h / 2 + 14, min(56, h / 2 - 34)
    frac = key_n / total

    def arc(fr):
        if fr <= 0.0001:
            return ""
        if fr >= 0.9999:
            fr = 0.9999
        a1 = -math.pi / 2
        a2 = a1 + 2 * math.pi * fr
        large = 1 if fr > 0.5 else 0
        x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
        x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)
        return f'<path d="M{cx} {cy} L{x1:.1f} {y1:.1f} A{r} {r} 0 {large} 1 {x2:.1f} {y2:.1f} z" fill="{ACCENT}"/>'
    a.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#eee" stroke="{LINE}"/>')
    a.append(arc(frac))
    a.append(f'<circle cx="{cx}" cy="{cy}" r="{r * 0.55:.0f}" fill="#fff"/>')
    a.append(f'<text x="{cx}" y="{cy + 4}" font-size="15" font-weight="700" fill="{INK}" text-anchor="middle">{round(100 * frac)}%</text>')
    a.append(f'<text x="{cx}" y="{cy + r + 18}" font-size="11" fill="{MUTED}" text-anchor="middle">关键事实 {key_n} / {total}</text>')
    return a


def _dmy(d):
    """'YYYY-MM-DD' / 'YYYY-MM' / 'YYYY' → 当年第几天（用于时间轴定位）；认不出返回 None。"""
    import datetime
    s = str(d or "").strip().replace("/", "-")
    try:
        if len(s) == 10:
            return datetime.date(int(s[:4]), int(s[5:7]), int(s[8:10])).timetuple().tm_yday, int(s[:4])
        if len(s) == 7:
            return datetime.date(int(s[:4]), int(s[5:7]), 15).timetuple().tm_yday, int(s[:4])
        if len(s) == 4:
            return 180, int(s)
    except Exception:
        return None
    return None


def _dumbbell(x, y, w, h, facts, party_name):
    """哑铃图：每个主体 首末事件日期（跨度）；无日期的不画。"""
    pts = {}
    for f in facts:
        d = _dmy(f.get("date"))
        if not d:
            continue
        for p in (f.get("parties") or []):
            cur = pts.get(p)
            if not cur:
                pts[p] = [d, d]
            else:
                cur[0] = min(cur[0], d)
                cur[1] = max(cur[1], d)
    rows = sorted(pts.items(), key=lambda kv: kv[1][0])[:6]
    if not rows:
        return _nodata(x, y, "没有带日期的主体记录")
    import datetime

    def to_ord(d):
        return datetime.date(d[1], 1, 1).toordinal() + d[0]

    allv = [to_ord(v[0]) for _, v in rows] + [to_ord(v[1]) for _, v in rows]
    lo, hi = min(allv), max(allv)
    if hi == lo:
        hi = lo + 1
    x0, x1 = x + 132, x + w - 26

    def px(d):
        return x0 + (x1 - x0) * (to_ord(d) - lo) / (hi - lo)
    a = []
    y0s = [v[0][1] for _, v in rows] + [v[1][1] for _, v in rows]
    for yr in sorted(set(y0s)):
        gx = px([180, yr])
        a.append(f'<line x1="{gx:.1f}" y1="{y + 40}" x2="{gx:.1f}" y2="{y + h - 34}" stroke="#eceae4" stroke-width="1"/>')
        a.append(f'<text x="{gx:.1f}" y="{y + h - 20}" font-size="9" fill="{MUTED}" text-anchor="middle">{yr}</text>')
    for i, (p, (d1, d2)) in enumerate(rows):
        yy = y + 52 + i * 26
        nm = str(party_name.get(p, p))
        a.append(f'<text x="{x0 - 8}" y="{yy + 4}" font-size="10" fill="{INK}" text-anchor="end">{_esc(nm[:10])}</text>')
        a.append(f'<line x1="{px(d1):.1f}" y1="{yy}" x2="{px(d2):.1f}" y2="{yy}" stroke="{ACCENT}" stroke-width="2.4" opacity="0.55"/>')
        a.append(f'<circle cx="{px(d1):.1f}" cy="{yy}" r="5" fill="{ACCENT2}"/>')
        a.append(f'<circle cx="{px(d2):.1f}" cy="{yy}" r="5" fill="{ACCENT}"/>')
    a.append(f'<text x="{x0}" y="{y + h - 6}" font-size="9" fill="{MUTED}">绿点 = 最早一项 · 红点 = 最晚一项（按底稿日期）</text>')
    return a


def _flow(x, y, w, h, facts, party_name):
    """资金流向：底稿里带 amount 的事实，按 主体1 → 主体2 汇总（无对方记「未指明去向」）。"""
    flows = {}
    for f in facts:
        amt = f.get("amount")
        if not isinstance(amt, (int, float)) or amt <= 0:
            continue
        ps = f.get("parties") or []
        src = party_name.get(ps[0], ps[0]) if ps else "未指明"
        dst = party_name.get(ps[1], ps[1]) if len(ps) > 1 else "未指明去向"
        flows[(src, dst)] = flows.get((src, dst), 0) + amt
    if not flows:
        return _nodata(x, y, "底稿里没有带金额的事实")
    items = sorted(flows.items(), key=lambda kv: -kv[1])[:5]
    total = sum(v for _, v in items) or 1
    left, right = {}, {}
    for (s, d), v in items:
        left[s] = left.get(s, 0) + v
        right[d] = right.get(d, 0) + v
    x0, x1 = x + 112, x + w - 112
    y0, y1 = y + 46, y + h - 30
    span = y1 - y0
    a = []
    lpos, rpos = {}, {}
    cur = y0
    for k, v in sorted(left.items(), key=lambda kv: -kv[1]):
        hh = span * v / total
        lpos[k] = (cur, cur + hh)
        a.append(f'<rect x="{x0 - 4}" y="{cur:.1f}" width="8" height="{max(3, hh - 3):.1f}" fill="{ACCENT2}"/>')
        a.append(f'<text x="{x0 - 10}" y="{cur + hh / 2 + 4:.1f}" font-size="10" fill="{INK}" text-anchor="end">{_esc(str(k)[:8])}</text>')
        cur += hh
    cur = y0
    for k, v in sorted(right.items(), key=lambda kv: -kv[1]):
        hh = span * v / total
        rpos[k] = (cur, cur + hh)
        a.append(f'<rect x="{x1 - 4}" y="{cur:.1f}" width="8" height="{max(3, hh - 3):.1f}" fill="{ACCENT}"/>')
        a.append(f'<text x="{x1 + 10}" y="{cur + hh / 2 + 4:.1f}" font-size="10" fill="{INK}">{_esc(str(k)[:8])}</text>')
        cur += hh
    lcur = {k: v[0] for k, v in lpos.items()}
    rcur = {k: v[0] for k, v in rpos.items()}
    for (s, d), v in items:
        hh = max(2.0, span * v / total)
        sy = lcur[s] + hh / 2
        dy = rcur[d] + hh / 2
        lcur[s] += hh
        rcur[d] += hh
        a.append(f'<path d="M{x0 + 4} {sy:.1f} C{x0 + (x1 - x0) * 0.4:.1f} {sy:.1f} {x0 + (x1 - x0) * 0.6:.1f} {dy:.1f} {x1 - 4} {dy:.1f}" '
                 f'fill="none" stroke="{ACCENT}" stroke-opacity="0.28" stroke-width="{max(1.5, hh):.1f}"/>')
    a.append(f'<text x="{x + 16}" y="{y + h - 10}" font-size="10" fill="{MUTED}">按底稿金额汇总 · 合计 {total:,.0f} 元</text>')
    return a


def _capsules(x, y, w, h, facts):
    """区间胶囊：日期精度只到年/月的事实，画成该年/月的区间条（精度不足的不装作有精确日期）。"""
    import calendar
    import datetime
    rows = []
    for f in facts:
        d = str(f.get("date") or "").strip()
        cert = str(f.get("date_certainty") or "").strip()
        if cert == "year" and len(d) >= 4 and d[:4].isdigit():
            yr = int(d[:4])
            rows.append((yr, 1, 1, yr, 12, 31, f.get("item") or "", "年"))
        elif cert == "month" and len(d) >= 7 and d[:4].isdigit() and d[5:7].isdigit():
            yr, mo = int(d[:4]), int(d[5:7])
            rows.append((yr, mo, 1, yr, mo, calendar.monthrange(yr, mo)[1], f.get("item") or "", "月"))
    if not rows:
        return _nodata(x, y, "没有日期精度只到年/月的事实")
    rows = rows[:12]
    lo = min(datetime.date(r[0], r[1], r[2]).toordinal() for r in rows)
    hi = max(datetime.date(r[3], r[4], r[5]).toordinal() for r in rows)
    if hi == lo:
        hi = lo + 1
    x0, x1 = x + 168, x + w - 24

    def px(o):
        return x0 + (x1 - x0) * (o - lo) / (hi - lo)
    a = []
    for i, (y1_, m1, d1, y2_, m2, d2, item, kind) in enumerate(rows):
        yy = y + 46 + i * 15
        o1 = datetime.date(y1_, m1, d1).toordinal()
        o2 = datetime.date(y2_, m2, d2).toordinal()
        a.append(f'<text x="{x0 - 8}" y="{yy + 8}" font-size="9.5" fill="{INK}" text-anchor="end">{_esc(str(item)[:14])}</text>')
        a.append(f'<rect x="{px(o1):.1f}" y="{yy}" width="{max(4, px(o2) - px(o1)):.1f}" height="9" rx="4.5" '
                 f'fill="{ACCENT if kind == "年" else ACCENT2}" fill-opacity="0.75"/>')
    a.append(f'<text x="{x + 16}" y="{y + h - 12}" font-size="10" fill="{MUTED}">深红 = 只到年 · 墨绿 = 只到月 · 共 {len(rows)} 项（按底稿 date_certainty）</text>')
    return a


def build_charts_svg(cf, domain_label=""):
    facts = cf.get("facts") or []
    case = cf.get("case") or {}
    party_name = {p.get("pid"): (p.get("name") or p.get("pid")) for p in (cf.get("parties") or [])}
    title = (case.get("title") or "案件") + " · 统计图"
    W, PH, GAP = 920, 250, 12
    rows_n = 4
    H = 84 + rows_n * (PH + GAP) + 20
    counts = {}
    for f in facts:
        counts[f.get("etype") or "other"] = counts.get(f.get("etype") or "other", 0) + 1
    rows = sorted([(ETYPE.get(k, k), n) for k, n in counts.items()], key=lambda x: -x[1])
    months = {}
    for f in facts:
        m = (f.get("date") or "")[:7]
        if m and len(m) == 7:
            months[m] = months.get(m, 0) + 1
    mrows = sorted(months.items())
    with_ev = sum(1 for f in facts if f.get("evidence_no"))
    key_n = sum(1 for f in facts if f.get("key"))
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">',
         f'<rect width="{W}" height="{H}" fill="#f7f5f0"/>',
         f'<text x="28" y="40" font-size="22" font-weight="700" fill="{INK}">{_esc(title)}</text>',
         f'<text x="28" y="64" font-size="12" fill="{MUTED}">共 {len(facts)} 项事实 · {_esc(domain_label)} · 数字均由底稿算出 · 法墨固定模板</text>']
    slots = [(24, 84), (466, 84), (24, 84 + PH + GAP), (466, 84 + PH + GAP),
             (24, 84 + 2 * (PH + GAP)), (466, 84 + 2 * (PH + GAP)),
             (24, 84 + 3 * (PH + GAP)), (466, 84 + 3 * (PH + GAP))]
    panels = [
        ("事件类型分布", lambda x, y: _hbar(x, y, 430, PH, rows)),
        ("事件类型占比（玫瑰图）", lambda x, y: _rose(x, y, 430, PH, rows)),
        ("事实数量（按月）", lambda x, y: _vbar(x, y, 430, PH, mrows)),
        ("证据覆盖（每点 = 1 项事实）", lambda x, y: _dot_matrix(x, y, 430, PH, with_ev, len(facts))),
        ("关键事实占比", lambda x, y: _donut(x, y, 430, PH, key_n, len(facts))),
        ("各主体活动跨度（哑铃图）", lambda x, y: _dumbbell(x, y, 430, PH, facts, party_name)),
        ("资金流向（带金额的事实）", lambda x, y: _flow(x, y, 430, PH, facts, party_name)),
        ("日期精度区间（胶囊）", lambda x, y: _capsules(x, y, 430, PH, facts)),
    ]
    for (ttl, fn), (px, py) in zip(panels, slots):
        p += _panel(px, py, 430, PH, ttl)
        p += fn(px, py)
    p.append("</svg>")
    return "\n".join(p) + "\n"
