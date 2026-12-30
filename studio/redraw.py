#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 事实时间轴「重画」（V1 诉讼可视化重画，上游 mqc-litigation-visual-redraw v1.1.0，MIT）。

底稿 facts → V1 semantic map（numbered_point_timeline，schema_version=1）→ 上游 render.main()
→ SVG（+ PNG）。三种风格由底稿 `redraw_style` 决定：
  白描（默认，mono=True，纯黑白线稿，可交法院）/ 墨红（深红点睛默认色）/ 简蓝（蓝调点阵）

纪律（照抄上游）：图上的字只来自底稿事实的 item（只删不改写）；深红只标一处（第一条 key 事实，
emphasis_source=model，已在 spec 里记明）；版面由上游脚本从 A4 算。
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_V1 = os.path.join(_HERE, "vendor", "mqc-litigation-visual-redraw", "scripts")

STYLES = {"白描": {"mono": True, "theme": None}, "墨红": {"mono": False, "theme": None},
          "简蓝": {"mono": False, "theme": "guizang"}}
# 旧底稿里的旧风格名映射到新名，保证老案件出图不变
STYLE_ALIASES = {"奇川": "墨红", "歸藏": "简蓝", "归藏": "简蓝"}
MAX_EVENTS = 20


def build_map(cf, domain_label="", limit=MAX_EVENTS):
    case = cf.get("case") or {}
    facts = list(cf.get("facts") or [])
    facts.sort(key=lambda f: (str(f.get("date") or "9999"), str(f.get("fid") or "")))
    events, emph, skipped = [], False, 0
    seen = set()
    for f in facts:
        if len(events) >= limit:
            skipped += 1
            continue
        text = " ".join((f.get("item") or "").split()) or " ".join((f.get("content") or "").split())[:60]
        if not text:
            continue
        dk = (str(f.get("date") or ""), text[:30])
        if dk in seen:
            continue
        seen.add(dk)
        ev = {"id": str(len(events) + 1), "text": text[:60], "date_text": str(f.get("date") or "")}
        if f.get("key") and not emph:
            ev["emphasis"] = True
            emph = True
        events.append(ev)
    m = {
        "schema_version": 1,
        "diagram_type": "timeline",
        "layout": "numbered_point_timeline",
        "title_text": (case.get("title") or "案件") + " · 事实时间轴",
        "axis_unit": "month",
        "events": events,
        "provenance": {"generator": "lawdoc studio", "domain": domain_label,
                       "text_policy": "verbatim", "source_count": len(facts)},
        "checkpoint": {"confirmed": True, "emphasis_source": ("model" if emph else "none")},
    }
    return m, {"skipped": skipped, "emphasis": emph, "total": len(facts)}


def _bootstrap():
    if _V1 not in sys.path:
        sys.path.insert(0, _V1)
    import render  # noqa: E402
    return render


def make(case_dir, outdir, domain, domain_label=""):
    """返回 (files, warnings)。"""
    import docgen
    cf, _ = docgen._load(case_dir)
    style = STYLE_ALIASES.get(str(cf.get("redraw_style") or "白描"), str(cf.get("redraw_style") or "白描"))
    st = STYLES.get(style, STYLES["白描"])
    facts = cf.get("facts") or []
    if not facts:
        return [], ["重画：底稿里还没有事实"]
    # 歸藏风上游只在横向版式下 XML 合法；超过 9 个事件会转纵向版式并产出坏 XML → 歸藏限 9 个事件
    limit = 9 if st["theme"] else MAX_EVENTS
    m, info = build_map(cf, domain_label, limit)
    spec = os.path.join(outdir, "重画.spec.json")
    with open(spec, "w", encoding="utf-8") as fh:
        json.dump(m, fh, ensure_ascii=False, indent=2)
    render = _bootstrap()
    base = os.path.join(outdir, "重画-" + ("白描" if st["mono"] else style))
    try:
        rc = render.main(spec, base, mono=st["mono"], theme=st["theme"], formats=("svg", "png"))
    except Exception as e:
        return [], [f"重画：上游渲染失败（{str(e)[:80]}）"]
    files, warns = [], []
    if rc not in (0, None):
        warns.append(f"重画：渲染返回 {rc}，产物可能不完整")
    # 上游 歸藏 主题在某些版式下会写出坏 XML：校验一下，坏了就退回奇川再渲一遍
    if st["theme"] and os.path.exists(base + ".svg"):
        try:
            import xml.dom.minidom
            xml.dom.minidom.parse(base + ".svg")
        except Exception:
            try:
                os.remove(base + ".svg")
            except OSError:
                pass
            base = os.path.join(outdir, "重画-墨红")
            render.main(spec, base, mono=False, theme=None, formats=("svg", "png"))
            warns.append("重画：简蓝风格在当前版式下 XML 有缺陷，已回退为墨红风格")
    for ext in (".svg", ".png"):
        if os.path.exists(base + ext):
            files.append(os.path.basename(base + ext))
    if not files:
        warns.append("重画：没有生成 SVG")
    try:
        os.remove(spec)
    except OSError:
        pass
    if info["skipped"]:
        warns.append(f"重画：事实共 {info['total']} 项，图上只放前 {limit} 项（按日期），其余 {info['skipped']} 项见大事记")
    warns.append(f"重画：风格 {style}；图上文字只来自底稿事实事项（只删不改写），深红仅标一处（第一条关键事实，来源记 model）")
    return files, warns
