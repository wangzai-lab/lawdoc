#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 时间轴摘要图（横向多节点）—— 上游 mqc-timeline-master (V2, MIT) 的薄封装。

做法：
  底稿 facts[] → 上游 semantic map（numbered_point_timeline，单侧）→ 上游 render_figure.deliver()
  → 上游 export_formats.deliver() 转 PNG / PPTX / VSDX / drawio
  → 法墨自己用 python-docx 写「时间轴-溯源索引.docx」（上游的溯源索引要 node，容器没有 node）。

纪律（照抄上游）：
  - 图上的字只来自底稿：head = 事实的 item，source.quote = 事实的 content（照录）；
  - 不排序以外不改写；不编造日期；全图只标一处（第一条 key 事实，emphasis_source 如实记 model）；
  - 排布由上游脚本算，不手写坐标。
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_VENDOR = os.path.join(_HERE, "vendor")


def _bootstrap():
    """把上游两个 scripts 目录放进 sys.path 并 import 入口。"""
    tl = os.path.join(_VENDOR, "mqc-timeline-master", "scripts")
    v1 = os.path.join(_VENDOR, "mqc-litigation-visual-redraw", "scripts")
    for p in (tl, v1):
        if p not in sys.path:
            sys.path.insert(0, p)
    import render_figure          # noqa: E402
    import export_formats         # noqa: E402
    return render_figure, export_formats


def _date_sort_key(f):
    """粗精度日期排到该年/该月的末尾：2026 年的事实排在 2026 年所有精确日期之后。"""
    d = str(f.get("date") or "").strip()
    if len(d) == 4 and d.isdigit():
        d = d + "-12-31"
    elif len(d) == 7 and d[4] == "-":
        d = d + "-31"
    return (d or "9999", str(f.get("fid") or ""))


def _parse_time(date_str, certainty_hint=None):
    """底稿的 date（YYYY-MM-DD / YYYY-MM / YYYY）→ 上游 time 对象；认不出返回 None（不上轴时间）。"""
    import re
    d = (date_str or "").strip().replace("/", "-").replace(".", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", d)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        txt = f"{y}年{mo}月{da}日"
        s = f"{y}/{mo}/{da}"
        return {"certainty": "exact", "origin": "extracted", "kind": "occur", "raw": txt,
                "date": s, "from": s, "to": s, "date_text": txt}
    m = re.match(r"^(\d{4})-(\d{1,2})$", d)
    if m:
        import calendar
        y, mo = int(m.group(1)), int(m.group(2))
        last = calendar.monthrange(y, mo)[1]
        txt = f"{y}年{mo}月"
        return {"certainty": "range", "origin": "extracted", "kind": "occur", "raw": txt,
                "from": f"{y}/{mo}/1", "to": f"{y}/{mo}/{last}", "date_text": txt}
    m = re.match(r"^(\d{4})$", d)
    if m:
        y = int(m.group(1))
        return {"certainty": "range", "origin": "extracted", "kind": "occur", "raw": f"{y}年",
                "from": f"{y}/1/1", "to": f"{y}/12/31", "date_text": f"{y}年"}
    return None


# 摘要图节点上限：底稿事实多时只放「有日期 + 关键优先 + 时间均匀」的这么多条，其余进溯源索引附录
MAX_NODES = int(os.environ.get("LAWDOC_TLSUM_MAX", "24"))


def _pick_for_summary(dated, limit):
    """dated 已按日期排序。返回 (上轴的, 被略去的)：key 优先，其余按时间均匀取样。"""
    if len(dated) <= limit:
        return dated, []
    keys = [f for f in dated if f.get("key")]
    rest = [f for f in dated if not f.get("key")]
    picked_fids = {f.get("fid") for f in keys[:limit]}
    remain = limit - len(picked_fids)
    if remain > 0 and rest:
        step = len(rest) / float(remain)
        for i in range(remain):
            idx = min(len(rest) - 1, int(i * step))
            picked_fids.add(rest[idx].get("fid"))
    chosen = [f for f in dated if f.get("fid") in picked_fids][:limit]
    dropped = [f for f in dated if f.get("fid") not in {c.get("fid") for c in chosen}]
    return chosen, dropped


def build_map(cf, domain_label="", max_nodes=None):
    """底稿 → 上游 semantic map。返回 (map, stats)。

    摘要图的取舍（底稿事实多时）：
      - 只有「日期能解析」的事实上轴（没有日期的多是规范条文/主张，堆在轴上会把时间轴变成流水账）；
      - 有日期的事实超过 max_nodes（默认 24）时：关键事实优先，其余按时间均匀取样；
      - 未上轴的（无日期 / 被略去）都写进溯源索引附录，不丢。
    """
    limit = int(max_nodes or MAX_NODES)
    case = cf.get("case") or {}
    mats = {m.get("mid"): (m.get("name") or m.get("mid")) for m in (cf.get("materials") or [])}
    all_facts = list(cf.get("facts") or [])
    # 按日期升序；没日期的排最后（保持原顺序）
    all_facts.sort(key=_date_sort_key)
    dated = [f for f in all_facts if _parse_time(f.get("date"), f.get("date_certainty"))]
    undated = [f for f in all_facts if not _parse_time(f.get("date"), f.get("date_certainty"))]
    facts, dropped = _pick_for_summary(dated, limit)
    events = []
    skipped_nodate = len(undated)
    seen_dup = set()
    for i, f in enumerate(facts):
        head = " ".join((f.get("item") or "").split())
        quote = " ".join((f.get("content") or "").split())
        if not head and not quote:
            continue
        if not head:
            head = quote[:120]
        # 同日同事项（照录前 30 字也一致）的重复记载只上一个节点，避免图上出现并排重复卡片
        dupkey = (str(f.get("date") or ""), "".join(head.split())[:30], "".join(quote.split())[:30])
        if dupkey in seen_dup:
            continue
        seen_dup.add(dupkey)
        mid = f.get("mid") or ""
        src = {
            "file": mats.get(mid, mid or "案件材料"),
            "at": f.get("locator") or (f.get("evidence_no") or ""),
            "medium": "text_layer",
            "quote": quote or head,
        }
        ev = {
            "id": str(len(events) + 1),
            "unit_type": "event",
            "quote_depth": 0,
            "head": head[:200],
            "source": src,
        }
        t = _parse_time(f.get("date"), f.get("date_certainty"))
        if t:
            ev["time"] = t
        else:
            skipped_nodate += 1
            ev["date_text"] = "日期未载明"
        events.append((ev, f))

    # 全图只标一处：第一条 key 事实（不抢第一个，没有 key 就不标）
    emph = None
    for ev, f in events:
        if f.get("key"):
            ev["emphasis"] = True
            emph = f.get("fid") or ev["id"]
            break

    docs = []
    seen = set()
    for ev, f in events:
        mid = f.get("mid") or ""
        if mid and mid not in seen:
            seen.add(mid)
            docs.append({"file": mats.get(mid, mid), "kind": "案件材料"})

    m = {
        "schema_version": 2,
        "diagram_type": "timeline",
        "title_text": (case.get("title") or "案件") + " · 事实时间轴",
        "layout": "numbered_point_timeline",
        "medium": "a4_portrait",
        "axis": {"mode": "equidistant", "unit": "month"},
        "documents": docs or [{"file": "案件材料", "kind": "案件材料"}],
        "scope": {"mode": "full", "selection_source": "default"},
        "events": [ev for ev, _ in events],
        "provenance": {"generator": "lawdoc studio", "domain": domain_label},
        "checkpoint": {"confirmed": True, "extraction_confirmed": True,
                       "emphasis_source": ("model" if emph else "none")},
    }
    return m, {"emphasis_fid": emph, "skipped_nodate": skipped_nodate,
               "undated_fids": [f.get("fid") for f in undated],
               "dropped_fids": [f.get("fid") for f in dropped],
               "on_axis": len(facts), "total": len(all_facts), "limit": limit,
               "pairs": [(ev.get("id"), f.get("fid")) for ev, f in events]}


def _write_trace_docx(path, cf, m, stats, form_why):
    """时间轴-溯源索引.docx：图上每个节点 → 法墨事实编号 / 材料 / 定位 / 原文 / 证据编号。"""
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    facts = list(cf.get("facts") or [])
    by_fid = {f.get("fid"): f for f in facts}
    # events 已按日期排序；把同一排序复用回 map
    ordered = sorted(facts, key=_date_sort_key)
    mats = {mm.get("mid"): (mm.get("name") or mm.get("mid")) for mm in (cf.get("materials") or [])}
    case = cf.get("case") or {}

    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Cm(2.0)
    st = doc.styles["Normal"]
    st.font.name = "宋体"
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    h = doc.add_paragraph()
    r = h.add_run((case.get("title") or "案件") + " · 时间轴摘要图 溯源索引")
    r.bold = True
    r.font.size = Pt(14)

    meta = doc.add_paragraph()
    meta.add_run(f"共 {len(m.get('events') or [])} 个节点 · 排布：{form_why}").font.size = Pt(9)
    note = doc.add_paragraph()
    note.add_run("说明：图上每个节点的「图上事项」与「原文照录」均取自法墨底稿的事实（只删不改写）；"
                 "「日期」按底稿原样标注；深红标注仅一处（" +
                 (f"事实 {stats.get('emphasis_fid')}，由脚本自动挑取" if stats.get("emphasis_fid") else "无") + "）。")
    note.runs[0].font.size = Pt(9)

    heads = ["节点", "日期", "图上事项（head）", "事实编号", "材料", "定位", "原文照录（quote）", "证据编号"]
    tbl = doc.add_table(rows=1, cols=len(heads))
    tbl.style = "Table Grid"
    for i, t in enumerate(heads):
        cell = tbl.rows[0].cells[i]
        cell.text = ""
        rr = cell.paragraphs[0].add_run(t)
        rr.bold = True
        rr.font.size = Pt(9)
    pairs = stats.get("pairs") or []
    ev_by_id = {e.get("id"): e for e in (m.get("events") or [])}
    for ev_id, fid in pairs:
        ev = ev_by_id.get(ev_id) or {}
        f = by_fid.get(fid) or {}
        row = tbl.add_row().cells
        t = ev.get("time") or {}
        vals = [ev.get("id") or "", t.get("date_text") or ev.get("date_text") or "",
                ev.get("head") or "", f.get("fid") or "", mats.get(f.get("mid"), f.get("mid") or ""),
                f.get("locator") or "", " ".join((f.get("content") or "").split()),
                f.get("evidence_no") or ""]
        for i, v in enumerate(vals):
            row[i].text = ""
            rr = row[i].paragraphs[0].add_run(str(v))
            rr.font.size = Pt(8.5)
    for row in tbl.rows:
        for c in row.cells:
            for p in c.paragraphs:
                p.paragraph_format.space_after = Pt(0)

    # 附录：未上轴的事实（无日期 / 超出摘要上限）——图上是摘要，不是全记录，但一条都不丢
    for title, fids, why in (
            ("附：未载明日期的记载（未上轴，共 %d 条）", stats.get("undated_fids") or [],
             "日期未载明"),
            ("附：超出摘要节点上限未上轴的事实（共 %d 条，关键事实优先）", stats.get("dropped_fids") or [],
             "摘要上限 %d 条，按关键事实优先+时间均匀取样" % stats.get("limit", 0))):
        if not fids:
            continue
        p = doc.add_paragraph()
        p.add_run(title % len(fids)).bold = True
        t2 = doc.add_table(rows=1, cols=6)
        t2.style = "Table Grid"
        for i, hh in enumerate(["事实编号", "日期", "事项", "主要内容（照录）", "出处", "证据编号"]):
            c = t2.rows[0].cells[i]
            c.text = ""
            rr = c.paragraphs[0].add_run(hh)
            rr.bold = True
            rr.font.size = Pt(8.5)
        for fid in fids:
            f = by_fid.get(fid) or {}
            row = t2.add_row().cells
            vals = [f.get("fid") or "", f.get("date") or why, f.get("item") or "",
                    " ".join((f.get("content") or "").split()), f.get("locator") or "", f.get("evidence_no") or ""]
            for i, v in enumerate(vals):
                row[i].text = ""
                rr = row[i].paragraphs[0].add_run(str(v))
                rr.font.size = Pt(8)
        for row in t2.rows:
            for c in row.cells:
                for pp in c.paragraphs:
                    pp.paragraph_format.space_after = Pt(0)
    doc.save(path)


def _placeholder_svg(path, title, msg):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="240" viewBox="0 0 960 240" '
           'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">'
           '<rect width="960" height="240" fill="#ffffff"/>'
           f'<text x="40" y="70" font-size="22" font-weight="700" fill="#1c1b19">{_esc(title)} · 事实时间轴</text>'
           f'<text x="40" y="120" font-size="14" fill="#777">{_esc(msg)}</text></svg>\n')
    open(path, "w", encoding="utf-8").write(svg)


def _esc(s):
    import html
    return html.escape(str(s if s is not None else ""), quote=True)


def make(case_dir, outdir, domain, domain_label=""):
    """生成时间轴摘要：svg(主) + png + pptx + vsdx + drawio(.svg) + 溯源索引.docx + spec.json。
    返回 (files, warnings)。"""
    cf, _ = docgen_load(case_dir)
    case = cf.get("case") or {}
    facts = cf.get("facts") or []
    svg_path = os.path.join(outdir, "时间轴-摘要.svg")
    if not facts:
        _placeholder_svg(svg_path, case.get("title") or "案件", "底稿里还没有事实（先在「事实」页抽取或录入）")
        return ["时间轴-摘要.svg"], ["时间轴摘要：底稿里还没有事实"]

    m, stats = build_map(cf, domain_label)
    json.dump(m, open(os.path.join(outdir, "时间轴-摘要.spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    rf, ef = _bootstrap()
    try:
        kind, form, why, size = rf.deliver(m, svg_path)
    except Exception as e:
        _placeholder_svg(svg_path, case.get("title") or "案件", f"上游渲染器报错：{str(e)[:80]}")
        return ["时间轴-摘要.svg"], [f"时间轴摘要：渲染失败（{str(e)[:80]}）"]

    files = ["时间轴-摘要.svg"]
    warns = []
    # PNG / PPTX / VSDX / drawio（各自独立守护；缺工具就少一种格式）
    try:
        base = os.path.join(outdir, "时间轴-摘要")
        res = ef.deliver(svg_path, m, base=base, formats={"svg", "png", "pptx", "vsdx", "drawio"})
        for fmt, path, note in res:
            if not path:
                warns.append(f"时间轴摘要：{fmt} 未生成（{note}）")
                continue
            fn = os.path.basename(path)
            if fn not in files:
                files.append(fn)
    except Exception as e:
        warns.append(f"时间轴摘要：转其他格式失败（{str(e)[:80]}）")

    try:
        _write_trace_docx(os.path.join(outdir, "时间轴-溯源索引.docx"), cf, m, stats, f"{kind}·{form}")
        files.append("时间轴-溯源索引.docx")
    except Exception as e:
        warns.append(f"时间轴摘要：溯源索引写入失败（{str(e)[:80]}）")

    if stats.get("skipped_nodate"):
        warns.append(f"时间轴摘要：{stats['skipped_nodate']} 条事实没有可识别日期，未上轴（列在溯源索引附录）")
    if stats.get("dropped_fids"):
        warns.append(f"时间轴摘要：事实共 {stats['total']} 项，摘要图只上 {stats['on_axis']} 个节点（关键事实优先+时间均匀），"
                     f"其余 {len(stats['dropped_fids'])} 项列在溯源索引附录")
    return files, warns


def docgen_load(case_dir):
    """复用 docgen 的底稿加载（保持单一实现）。"""
    import docgen
    return docgen._load(case_dir)
