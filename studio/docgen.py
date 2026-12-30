#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lawdoc studio 文书模板：按案件类型（诉讼/行政诉讼/行政复议/仲裁/执行）生成固定格式文书。

统一底线（法茉莉口径）：照录事实、挂出处、不产判断；当事人/法院/落款留空。
"""
import html
import json
import os

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

FONT_CN, FONT_EN = "宋体", "Times New Roman"
BLANK = "＿＿＿＿＿＿"

_LIT = ["plan", "complaint", "defense", "evidence", "chronicle", "timeline", "timeline_summary", "board",
        "cross_exam", "relations", "charts", "confrontation", "deck", "redraw"]
_NONLIT = ["plan", "complaint", "defense", "evidence", "chronicle", "timeline", "timeline_summary", "board",
           "relations", "charts", "confrontation", "deck", "redraw"]

DOMAINS = {
    "civil": {"label": "民事诉讼", "petition": "民事起诉状", "reply": "民事答辩状",
              "agency": "人民法院", "docs": list(_LIT)},
    "admin_litigation": {"label": "行政诉讼", "petition": "行政起诉状", "reply": "行政答辩状",
                         "agency": "人民法院", "docs": list(_LIT)},
    "admin_review": {"label": "行政复议", "petition": "行政复议申请书", "reply": "行政复议答复书",
                     "agency": "行政复议机关", "docs": list(_NONLIT)},
    "arbitration": {"label": "仲裁", "petition": "仲裁申请书", "reply": "仲裁答辩书",
                    "agency": "仲裁委员会", "docs": list(_LIT)},
    "labor_arbitration": {"label": "劳动仲裁", "petition": "劳动仲裁申请书", "reply": "劳动仲裁答辩书",
                          "agency": "劳动人事争议仲裁委员会", "docs": list(_NONLIT)},
    "enforcement": {"label": "强制执行", "petition": "强制执行申请书", "reply": "执行异议书",
                    "agency": "人民法院", "docs": ["plan", "complaint", "evidence", "timeline", "timeline_summary",
                                                   "property_leads", "relations", "charts", "deck", "redraw"]},
}

DOC_LABELS = {
    "complaint": "诉状/申请书（事实部分）", "defense": "答辩状/答复书（事实部分）",
    "evidence": "证据目录（docx+xlsx）", "chronicle": "案件大事记", "timeline": "事实时间轴",
    "board": "交互案件看板", "cross_exam": "质证意见空表", "property_leads": "财产线索表",
    "timeline_summary": "时间轴摘要图（SVG/PNG/PPTX/VSDX/drawio + 溯源索引）",
    "relations": "法律关系图（SVG）", "charts": "案件统计图（SVG）",
    "confrontation": "庭审对抗图 + 分析表", "deck": "案情梳理课件（PPTX）",
    "redraw": "时间轴重画（白描 / 墨红 / 简蓝）", "plan": "出图方案（三问/清单/红线/编号对照）",
}


# ---------- 通用 ----------

def _set_font(run, size=24, bold=False):
    run.font.name = FONT_EN
    run.font.size = Pt(size / 2)
    run.font.bold = bold
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.append(rFonts)
    for k in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        rFonts.set(qn(k), FONT_CN if k == "w:eastAsia" else FONT_EN)


def _new_doc():
    doc = Document()
    for s in doc.sections:
        s.page_height, s.page_width = Cm(29.7), Cm(21.0)
        s.top_margin = s.bottom_margin = Cm(2.54)
        s.left_margin = s.right_margin = Cm(3.0)
    st = doc.styles["Normal"]
    st.font.name = FONT_EN
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_CN)
    return doc


def _p(doc, text="", size=24, bold=False, indent=0, align=None, after=0):
    p = doc.add_paragraph()
    if align == "center":
        p.alignment = 1
    elif align == "right":
        p.alignment = 2
    pf = p.paragraph_format
    pf.line_spacing = 1.4
    pf.space_after = Pt(after)
    if indent:
        pf.first_line_indent = Pt(size / 2 * indent)
    if text:
        _set_font(p.add_run(text), size, bold)
    return p


def _cell(cell, text, size=20, bold=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.line_spacing = 1.2
    _set_font(p.add_run("" if text is None else str(text)), size, bold)


ORD = "一二三四五六七八九十"


def _cn(i):
    """1→一 … 10→十，11→十一 … 99→九十九（不再混用阿拉伯数字）。"""
    if i <= 10:
        return ORD[i - 1]
    if i < 20:
        return "十" + ORD[i - 11]
    if i < 100:
        t, o = divmod(i, 10)
        return ORD[t - 1] + "十" + (ORD[o - 1] if o else "")
    return str(i)


def _dedupe_facts(facts):
    """同日期 + 同事项 + 同照录（前 40 字）的重复记载只留第一条（抽取偶尔会把同一段抽两遍）。"""
    out, seen = [], set()
    for f in facts:
        # 全文去空白后比对，不用 content[:40]：防止句尾「30日→90日」被前缀去重吞掉
        k = (str(f.get("date") or ""), "".join(str(f.get("item") or "").split()),
             "".join(str(f.get("content") or "").split()))
        if k in seen:
            continue
        seen.add(k)
        out.append(f)
    return out


def _load(case_dir):
    cf = json.load(open(os.path.join(case_dir, "casefile.json"), encoding="utf-8-sig"))
    ev = None
    p = os.path.join(case_dir, "evidence.json")
    if os.path.exists(p):
        ev = json.load(open(p, encoding="utf-8-sig"))
    return cf, ev


def _evidence_items(cf, ev):
    if ev and ev.get("items"):
        return ev["items"], ev.get("register") or {}
    items, seen = [], {}
    names = {m.get("mid"): m.get("name") for m in cf.get("materials") or []}
    for f in cf.get("facts") or []:
        no = f.get("evidence_no")
        if not no:
            continue
        if no not in seen:
            seen[no] = {"no": no, "name": names.get(f.get("mid")) or BLANK, "source": BLANK,
                        "form": BLANK, "pages": "", "span": "", "proof": []}
            items.append(seen[no])
        if f.get("item"):
            seen[no]["proof"].append(f["item"])
    for it in items:
        it["proof"] = "；".join(dict.fromkeys(it["proof"])) or BLANK
    return items, {}


# ---------- 诉状 / 答辩状 / 复议申请书 ----------

def doc_petition(case_dir, outdir, domain, kind):
    cf, ev = _load(case_dir)
    d = DOMAINS[domain]
    facts = cf.get("facts") or []
    case = cf.get("case") or {}
    title = d["petition"] if kind == "complaint" else d["reply"]
    doc = _new_doc()
    _p(doc, title + "（事实部分·草稿）", 36, True, align="center", after=4)
    if domain == "admin_review":
        _p(doc, f"申请人：{BLANK}　被申请人：{BLANK}", after=2)
        _p(doc, f"复议机关：{BLANK}", after=8)
        _p(doc, "复议请求", 28, True, after=2)
        _p(doc, "（由律师填写：请求撤销/变更/确认违法/责令履行等，逐项列明。）", 21, after=6)
    elif kind == "defense":
        _p(doc, f"答辩人：{BLANK}　被答辩人：{BLANK}", after=2)
        _p(doc, f"案号：{BLANK}", after=8)
    else:
        _p(doc, f"申请人/原告：{BLANK}　被申请人/被告：{BLANK}", after=2)
        _p(doc, f"案由：{BLANK}", after=8)
    _p(doc, "事实与理由", 28, True, after=4)
    if kind == "complaint":
        _p(doc, "（请求事项：由律师填写——金额、利息起算日与计算方式须逐个核定。）", 21, after=6)
    anchors = 0

    def _dated_key(f):
        d = str(f.get("date") or "").strip()
        return (0, d) if d else (1, str(f.get("fid") or ""))

    # 事实部分按时间排；没有日期的（多是规范条文、主张、无日期的记载）单列在后面一段，不混在时间线上
    ordered = sorted(_dedupe_facts(facts), key=_dated_key)
    dated_fs = [f for f in ordered if str(f.get("date") or "").strip()]
    undated_fs = [f for f in ordered if not str(f.get("date") or "").strip()]

    def _one(i, f, prefix_date=True):
        nonlocal anchors
        dte = f.get("date") or "（日期不详）"
        ev_no, loc = f.get("evidence_no"), f.get("locator") or ""
        if ev_no:
            anchor = f"［{ev_no}{('·' + loc) if loc else ''}］"
            anchors += 1
        else:
            anchor = "［待补出处］"
        head = f"{_cn(i)}、{dte}，{f.get('item') or ''}。" if prefix_date else f"{_cn(i)}、{f.get('item') or ''}。"
        _p(doc, f"{head}{f.get('content') or ''}{anchor}", 24, indent=2, after=2)

    for i, f in enumerate(dated_fs, 1):
        _one(i, f)
    if undated_fs:
        _p(doc, f"（以下 {len(undated_fs)} 条为底稿里未载明日期的记载与规范依据，按底稿顺序照录，供核对与引用）",
           21, after=4)
        for i, f in enumerate(undated_fs, len(dated_fs) + 1):
            _one(i, f, prefix_date=False)
    _p(doc, "", 24)
    _p(doc, "（以上事实照录案件事实底稿，未作法律定性；引用锚点自动生成，可回底稿逐条核对。）", 20, after=6)
    _p(doc, "此致", 24)
    _p(doc, f"{BLANK}（{d['agency']}）", 24, after=8)
    _p(doc, f"{'答辩人' if kind == 'defense' else '申请人' if domain in ('admin_review', 'arbitration', 'labor_arbitration', 'enforcement') else '具状人'}（签名/盖章）：{BLANK}", 24, align="right", after=2)
    _p(doc, f"{BLANK}年{BLANK}月{BLANK}日", 24, align="right")
    fn = f"{title}-事实部分.docx"
    doc.save(os.path.join(outdir, fn))
    return [fn], (0 if anchors else 1)


# ---------- 证据目录 ----------

def doc_evidence(case_dir, outdir, domain):
    cf, ev = _load(case_dir)
    items, register = _evidence_items(cf, ev)
    case = cf.get("case") or {}
    cols = [("序号", 1.0), ("证据编号", 1.6), ("证据名称", 3.4), ("来源", 2.0),
            ("形式", 1.4), ("页数", 1.0), ("册内页码", 1.4), ("证明对象", 3.2)]
    doc = _new_doc()
    _p(doc, (case.get("title") or "") + "　证据目录", 32, True, align="center", after=6)
    _p(doc, f"（提交人：{BLANK}　提交日期：{BLANK}年{BLANK}月{BLANK}日）", 21, align="center", after=8)
    t = doc.add_table(rows=1, cols=len(cols))
    t.style = "Table Grid"
    for i, (name, w) in enumerate(cols):
        t.columns[i].width = Cm(w)
        _cell(t.rows[0].cells[i], name, 21, True)
    for idx, it in enumerate(items, 1):
        row = t.add_row().cells
        for i, v in enumerate([idx, it.get("no", ""), it.get("name", ""), it.get("source", ""),
                               it.get("form", ""), it.get("pages", ""), it.get("span", ""),
                               it.get("proof", "")]):
            _cell(row[i], v)
    _p(doc, f"本目录共列证据 {len(items)} 项，计 {register.get('total_pages') or BLANK} 页。", 21, after=4)
    _p(doc, f"提交人（签名/盖章）：{BLANK}", 21, align="right", after=2)
    _p(doc, f"{BLANK}年{BLANK}月{BLANK}日", 21, align="right")
    fn = "证据目录.docx"
    doc.save(os.path.join(outdir, fn))

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "证据目录"
    ws.append([c[0] for c in cols])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for idx, it in enumerate(items, 1):
        ws.append([idx, it.get("no", ""), it.get("name", ""), it.get("source", ""), it.get("form", ""),
                   it.get("pages", ""), it.get("span", ""), it.get("proof", "")])
    for col, w in zip("ABCDEFGH", [6, 10, 28, 14, 10, 7, 10, 40]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    wb.save(os.path.join(outdir, "证据目录母表.xlsx"))
    return ["证据目录.docx", "证据目录母表.xlsx"], 0


# ---------- 大事记 ----------

def doc_chronicle(case_dir, outdir, domain):
    """V4：Word 交付版（含按争点分组）+ A4 简表（呈报用，横向）+ Excel 母表（律师填争点）。"""
    cf, _ = _load(case_dir)
    facts = cf.get("facts") or []
    case = cf.get("case") or {}
    issues = cf.get("issues") or []
    by_fid = {f.get("fid"): f for f in facts}

    def _ck(f):
        d = str(f.get("date") or "").strip()
        return (0, d) if d else (1, str(f.get("fid") or ""))

    # 大事记按时间排（没日期的排最后，不顶在最前面）；同日同事项同照录的重复记载去重
    facts_sorted = sorted(_dedupe_facts(facts), key=_ck)
    doc = _new_doc()
    _p(doc, (case.get("title") or "") + "　案件大事记", 32, True, align="center", after=6)
    cols = [("序号", 1.0), ("日期", 2.4), ("事项", 3.4), ("主要内容", 7.0), ("出处", 2.4)]
    t = doc.add_table(rows=1, cols=len(cols))
    t.style = "Table Grid"
    for i, (name, w) in enumerate(cols):
        t.columns[i].width = Cm(w)
        _cell(t.rows[0].cells[i], name, 20, True)
    for idx, f in enumerate(facts_sorted, 1):
        row = t.add_row().cells
        src = " ".join(x for x in [f.get("evidence_no") or "", f.get("locator") or ""] if x) or "待补出处"
        for i, v in enumerate([idx, f.get("date", "") or "未载明", f.get("item", ""), f.get("content", ""), src]):
            _cell(row[i], v, 19)
    # 按争点分组（同一批事实，换个口径重排：每条争点下挂它关联的事实）
    grouped = [(it, sorted([by_fid[x] for x in (it.get("fact_fids") or []) if x in by_fid], key=_ck)) for it in issues]
    grouped = [(it, fs) for it, fs in grouped if fs]
    if grouped:
        _p(doc, "按争议焦点分组", 26, True, after=4)
        for it, fs in grouped:
            tag = "（决定性要件）" if it.get("decisive") else ""
            _p(doc, f"{it.get('iid') or ''} {it.get('title') or ''}{tag}", 22, True, after=2)
            if it.get("requirement"):
                _p(doc, "要件：" + str(it.get("requirement")), 19, False, after=2)
            t2 = doc.add_table(rows=1, cols=4)
            t2.style = "Table Grid"
            for i, (name, w) in enumerate([("事实号", 1.6), ("日期", 2.2), ("事项", 3.2), ("主要内容（照录）", 7.2)]):
                t2.columns[i].width = Cm(w)
                _cell(t2.rows[0].cells[i], name, 19, True)
            for f in fs:
                row = t2.add_row().cells
                for i, v in enumerate([f.get("fid") or "", f.get("date", ""), f.get("item", ""), f.get("content", "")]):
                    _cell(row[i], v, 18)
            _p(doc, "", 12, after=4)
    fn = "案件大事记.docx"
    doc.save(os.path.join(outdir, fn))
    files = [fn]

    # A4 简表（横向，呈报用）：只留 序号/日期/事项/出处，行高压到最小
    from docx.enum.section import WD_ORIENT
    brief = _new_doc()
    sec = brief.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)
    sec.top_margin = sec.bottom_margin = Cm(1.6)
    sec.left_margin = sec.right_margin = Cm(1.8)
    _p(brief, (case.get("title") or "") + "　案件大事记（简表）", 28, True, align="center", after=4)
    _p(brief, f"共 {len(facts)} 项 · 呈报用简表，完整内容见《案件大事记》", 17, False, align="center", after=4)
    tb = brief.add_table(rows=1, cols=4)
    tb.style = "Table Grid"
    for i, (name, w) in enumerate([("序号", 1.2), ("日期", 2.6), ("事项", 7.6), ("出处", 5.4)]):
        tb.columns[i].width = Cm(w)
        _cell(tb.rows[0].cells[i], name, 18, True)
    for idx, f in enumerate(facts_sorted, 1):
        row = tb.add_row().cells
        src = " ".join(x for x in [f.get("evidence_no") or "", f.get("locator") or ""] if x) or "待补出处"
        for i, v in enumerate([idx, f.get("date", "") or "未载明", f.get("item", ""), src]):
            _cell(row[i], v, 16)
    fn2 = "案件大事记-简表.docx"
    brief.save(os.path.join(outdir, fn2))
    files.append(fn2)

    # Excel 母表：律师在里面填争点/取舍
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "大事记母表"
    ws.append([(case.get("title") or "") + " 案件大事记母表"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["序号", "事实号", "日期", "日期精度", "事项", "主要内容（照录）", "证据编号", "出处定位",
               "证据状态", "是否关键", "对应争点（律师填）", "取舍（采用/弃用，律师填）", "备注"])
    for c in ws[2]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    for idx, f in enumerate(facts, 1):
        hit = [it.get("iid") or "" for it in issues if f.get("fid") in (it.get("fact_fids") or [])]
        ws.append([idx, f.get("fid") or "", f.get("date", ""), f.get("date_certainty", ""), f.get("item", ""),
                   f.get("content", ""), f.get("evidence_no", ""), f.get("locator", ""),
                   f.get("evidence_status", ""), "是" if f.get("key") else "", " ".join(hit), "", ""])
    for col, w in zip("ABCDEFGHIJKLM", [6, 8, 12, 9, 22, 56, 10, 14, 12, 8, 12, 16, 14]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    fn3 = "案件大事记-母表.xlsx"
    wb.save(os.path.join(outdir, fn3))
    files.append(fn3)
    return files, 0


# ---------- 时间轴 ----------

def _esc(s):
    return html.escape(str(s or ""), quote=True)


def _wrap(text, width):
    out, cur, n = [], "", 0
    for ch in str(text or ""):
        w = 1 if ord(ch) < 128 else 2
        if n + w > width * 2 and cur:
            out.append(cur)
            cur, n = "", 0
        cur += ch
        n += w
    if cur:
        out.append(cur)
    return out or [""]


def doc_timeline(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    facts = sorted(cf.get("facts") or [],
                   key=lambda f: ((0, str(f.get("date"))) if str(f.get("date") or "").strip() else (1, str(f.get("fid") or ""))))
    W, M, MINH = 794, 48, 62
    rows, y = [], 0
    for f in facts:
        lines = _wrap(f.get("item", ""), 26)
        src = " ".join(x for x in [f.get("evidence_no") or "", f.get("locator") or ""] if x)
        sl = _wrap(src, 28) if src else []
        h = max(MINH, 26 * len(lines) + 20 * len(sl) + 34)
        rows.append((y, f, lines, sl))
        y += h
    H = M * 2 + 120 + y
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         f'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>',
         f'<text x="{M}" y="{M + 26}" font-size="24" font-weight="700" fill="#111">'
         f'{_esc((case.get("title") or "") + " · 事实时间轴")}</text>',
         f'<text x="{M}" y="{M + 52}" font-size="13" fill="#666">共 {len(facts)} 项 · '
         f'{_esc(DOMAINS[domain]["label"])} · lawdoc 固定模板</text>']
    top = M + 90
    p.append(f'<line x1="{M + 96}" y1="{top}" x2="{M + 96}" y2="{top + y + 10}" stroke="#9a1c1c" stroke-width="2"/>')
    for y0, f, lines, sl in rows:
        cy = top + y0
        p.append(f'<circle cx="{M + 96}" cy="{cy + 12}" r="5" fill="#9a1c1c"/>')
        p.append(f'<text x="{M + 84}" y="{cy + 17}" font-size="14" fill="#9a1c1c" text-anchor="end">{_esc(f.get("date"))}</text>')
        ty = cy + 18
        for ln in lines:
            p.append(f'<text x="{M + 112}" y="{ty}" font-size="15" fill="#111">{_esc(ln)}</text>')
            ty += 26
        for ln in sl:
            p.append(f'<text x="{M + 112}" y="{ty}" font-size="11" fill="#777">{_esc(ln)}</text>')
            ty += 20
    p.append("</svg>")
    open(os.path.join(outdir, "时间轴.svg"), "w", encoding="utf-8").write("\n".join(p) + "\n")
    return ["时间轴.svg"], 0


# ---------- 看板 ----------

BOARD_TPL = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>__TITLE__ · 案件看板</title><style>
body{font-family:"Noto Serif CJK SC","Songti SC",serif;margin:24px;color:#1a1a1a;background:#fff}
h1{font-size:22px;margin:0 0 4px}.sub{color:#666;font-size:13px;margin-bottom:16px}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
input,select{font:inherit;padding:4px 8px;border:1px solid #bbb;border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid #d0d0d0;padding:6px 8px;vertical-align:top;text-align:left}
th{background:#f4f4f4;position:sticky;top:0}tr:hover td{background:#fafafa}
.content{color:#444;max-width:46em}
</style></head><body><h1 id="t"></h1><div class="sub" id="s"></div>
<div class="bar"><input id="q" placeholder="搜索日期/事项/内容/证据"><select id="p"><option value="">全部主体</option></select></div>
<table><thead><tr><th>#</th><th>日期</th><th>事项</th><th>主要内容（照录）</th><th>主体</th><th>出处</th><th>证据状态</th></tr></thead><tbody id="b"></tbody></table>
<script>const D=__DATA__;
document.getElementById('t').textContent=(D.case.title||'')+' · 案件看板';
document.getElementById('s').textContent='共 '+D.facts.length+' 项 · '+ (D.domain_label||'') +' · 本看板为内部庭审准备材料，不对外提交';
const pb=document.getElementById('p');Object.entries(D.parties).forEach(([k,v])=>{const o=document.createElement('option');o.value=k;o.textContent=v;pb.appendChild(o)});
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function render(){const q=document.getElementById('q').value.trim(),pf=document.getElementById('p').value;
const rows=D.facts.filter(f=>{if(pf&&!(f.parties||[]).includes(pf))return false;if(!q)return true;return JSON.stringify(f).includes(q)});
document.getElementById('b').innerHTML=rows.map((f,i)=>`<tr><td>${esc(f.fid||i+1)}</td><td>${esc(f.date||'')}</td><td>${esc(f.item||'')}</td><td class="content">${esc(f.content||'')}</td><td>${(f.parties||[]).map(p=>esc(D.parties[p]||p)).join('、')}</td><td>${esc((f.evidence_no||'')+' '+(f.locator||''))}</td><td>${esc(f.evidence_status||'')}</td></tr>`).join('')}
document.getElementById('q').oninput=render;pb.onchange=render;render();</script></body></html>"""


def doc_board(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    # 交互式看板（时间线 / 点回原文 / 争点 / 法律关系 / 证据 / 待审 / 统计）
    import board as _board
    mats_map = {}
    mp = os.path.join(case_dir, "materials_map.json")
    if os.path.exists(mp):
        try:
            mats_map = json.load(open(mp, encoding="utf-8"))
        except Exception:
            mats_map = {}
    decisions = {}
    dp = os.path.join(case_dir, "decisions.json")
    if os.path.exists(dp):
        try:
            decisions = json.load(open(dp, encoding="utf-8"))
        except Exception:
            decisions = {}
    vex = None
    vp = os.path.join(case_dir, "vectors.json")
    if os.path.exists(vp):
        try:
            vex = json.load(open(vp, encoding="utf-8"))
        except Exception:
            vex = None
    out = _board.build_html(cf, DOMAINS[domain]["label"], mats_map, decisions, vex=vex)
    open(os.path.join(outdir, "案件看板.html"), "w", encoding="utf-8").write(out)
    data, _ = _board.build_data(cf, DOMAINS[domain]["label"], None, vex=vex)
    with open(os.path.join(outdir, "案件看板数据.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    return ["案件看板.html", "案件看板数据.json"], 0


# ---------- 质证意见空表 ----------

def doc_cross_exam(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "质证意见"
    heads = ["序号", "证据编号", "证据名称", "对方证明对象", "真实性", "合法性", "关联性",
             "证明力", "我方落点（认可/部分认可/不认可）", "依据（页码/原句）", "备注"]
    ws.append([(case.get("title") or "") + " 质证意见表"])
    ws.append(heads)
    ws["A1"].font = Font(bold=True, size=13)
    for c in ws[2]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    # 预填证据编号与名称，结论栏全部留空（由律师填）
    cf2, ev = _load(case_dir)
    items, _ = _evidence_items(cf2, ev)
    for i, it in enumerate(items, 1):
        ws.append([i, it.get("no", ""), it.get("name", ""), it.get("proof", "")] + [""] * 7)
    for col, w in zip("ABCDEFGHIJK", [6, 10, 26, 30, 14, 14, 14, 12, 22, 22, 16]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    wb.save(os.path.join(outdir, "质证意见表.xlsx"))
    return ["质证意见表.xlsx"], 0


# ---------- 财产线索表 ----------

def doc_property_leads(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "财产线索"
    heads = ["序号", "财产名称", "类型（房/车/账户/股权/其他）", "权属线索", "来源材料", "查封/冻结状态", "备注"]
    ws.append([(case.get("title") or "") + " 被执行人财产线索表"])
    ws.append(heads)
    ws["A1"].font = Font(bold=True, size=13)
    for c in ws[2]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    for col, w in zip("ABCDEFG", [6, 24, 24, 30, 22, 16, 20]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    wb.save(os.path.join(outdir, "财产线索表.xlsx"))
    return ["财产线索表.xlsx"], 0



# ---------- 法律关系图（V3 轻量版） ----------

def doc_relations(case_dir, outdir, domain):
    import graph as _graph
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    lay = _graph.layout(cf.get("parties") or [], cf.get("relations") or [])
    out = _graph.svg(lay, (case.get("title") or "案件") + " · 法律关系图",
                     f"{DOMAINS[domain]['label']} · 共 {len(cf.get('relations') or [])} 条关系 · 法墨固定模板")
    if not cf.get("relations"):
        out = out.replace("</svg>", '<text x="28" y="120" font-size="14" fill="#777">底稿里还没有 relations（可在工作台「争点 · 关系」页补，或点「AI 提炼争点与关系」）</text></svg>')
    open(os.path.join(outdir, "法律关系图.svg"), "w", encoding="utf-8").write(out)
    return ["法律关系图.svg"], 0


# ---------- 统计图（V6 轻量版） ----------

def doc_charts(case_dir, outdir, domain):
    import charts as _charts
    cf, _ = _load(case_dir)
    open(os.path.join(outdir, "统计图.svg"), "w", encoding="utf-8").write(
        _charts.build_charts_svg(cf, DOMAINS[domain]["label"]))
    return ["统计图.svg"], 0


# ---------- 庭审对抗图 + 分析表（V5 轻量版） ----------

def doc_confrontation(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    issues = cf.get("issues") or []
    facts_by = {f.get("fid"): f for f in cf.get("facts") or []}
    parties = {p.get("pid"): p.get("name") or p.get("pid") for p in cf.get("parties") or []}
    # SVG：每行一个争议焦点，三栏（主张 / 抗辩 / 待证）
    W = 1000
    row_h = 134
    H = 110 + max(1, len(issues)) * row_h
    cols = [(24, 250, "争议焦点"), (290, 250, "一方主张"), (556, 250, "对方抗辩"), (822, 154, "待证/审查要点")]
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="24" y="38" font-size="22" font-weight="700" fill="#171717">{_esc((case.get("title") or "案件") + " · 庭前对抗图")}</text>',
         f'<text x="24" y="60" font-size="12" fill="#777">争议焦点 {len(issues)} 项 · {_esc(DOMAINS[domain]["label"])} · 只列材料载明的主张与抗辩，不代为定性</text>']
    for x, w, lab in cols:
        p.append(f'<text x="{x}" y="90" font-size="12" fill="#777" font-weight="700">{lab}</text>')
    if not issues:
        p.append('<text x="24" y="130" font-size="13" fill="#777">底稿里还没有 issues（争议焦点）——可在工作台「争点 · 关系」页填写，或先点「AI 提炼争点与关系」。</text>')
    for i, it in enumerate(issues):
        y0 = 104 + i * row_h
        dec = bool(it.get("decisive"))
        fill, stroke = ("#fdf1ec", "#c98a78") if dec else ("#fbf9f5", "#e0dcd3")
        p.append(f'<rect x="24" y="{y0}" width="{W - 48}" height="{row_h - 10}" rx="8" fill="{fill}" stroke="{stroke}"/>')
        if dec:
            p.append(f'<rect x="24" y="{y0}" width="6" height="{row_h - 10}" rx="3" fill="#7a1a0c"/>')
            p.append(f'<text x="36" y="{y0 + 22}" font-size="11" font-weight="700" fill="#7a1a0c">'
                     f'{_esc(it.get("iid") or ("I" + str(i + 1)))} · 决定性要件</text>')
        else:
            p.append(f'<text x="36" y="{y0 + 22}" font-size="12" fill="#9a1c1c" font-weight="700">{_esc(it.get("iid") or ("I" + str(i + 1)))}</text>')
        _multi(p, 36, y0 + 44, it.get("title") or "—", 18, 14, "#1a1a1a")
        if it.get("requirement"):
            _multi(p, 36, y0 + 86, "要件：" + str(it.get("requirement")), 22, 10, "#6b5a45")
        _multi(p, 302, y0 + 26, it.get("claim") or "—", 17, 12, "#1a1a1a")
        _multi(p, 568, y0 + 26, it.get("counter") or "—", 17, 12, "#1a1a1a")
        _multi(p, 834, y0 + 26, it.get("focus") or "—", 10, 11, "#1a1a1a")
        fref = " ".join(it.get("fact_fids") or [])
        if fref:
            p.append(f'<text x="36" y="{y0 + row_h - 20}" font-size="10" fill="#777">关联事实：{_esc(fref)}</text>')
    p.append("</svg>")
    open(os.path.join(outdir, "庭审对抗图.svg"), "w", encoding="utf-8").write("\n".join(p) + "\n")

    # Excel 分析表
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "对抗分析"
    ws.append([(case.get("title") or "") + " 庭前对抗分析表"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["编号", "争议焦点", "要件", "决定性", "一方主张", "对方抗辩", "待证 / 审查要点", "关联事实", "关联事实内容（照录）", "待补证据"])
    for c in ws[2]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    for it in issues:
        fids = it.get("fact_fids") or []
        contents = "\n".join((facts_by.get(x) or {}).get("content", "") for x in fids)
        noev = "、".join((facts_by.get(x) or {}).get("fid", x) for x in fids if not (facts_by.get(x) or {}).get("evidence_no"))
        ws.append([it.get("iid") or "", it.get("title") or "", it.get("requirement") or "",
                   "是" if it.get("decisive") else "", it.get("claim") or "", it.get("counter") or "",
                   it.get("focus") or "", " ".join(fids), contents, noev])
    for col, w in zip("ABCDEFGHIJ", [8, 22, 22, 8, 30, 30, 26, 14, 44, 14]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    wb.save(os.path.join(outdir, "对抗分析表.xlsx"))
    return ["庭审对抗图.svg", "对抗分析表.xlsx"], 0


def _multi(p, x, y, text, width_chars, size, color, line_h=None):
    """把文本按宽度折行写入 SVG（中文按 2 宽度估算）。"""
    lines = _wrap(text, width_chars)
    lh = line_h or int(size * 1.5)
    for i, ln in enumerate(lines[:5]):
        p.append(f'<text x="{x}" y="{y + i * lh}" font-size="{size}" fill="{color}">{_esc(ln)}</text>')


# ---------- 课件 PPTX（V7 轻量版） ----------

def doc_deck(case_dir, outdir, domain):
    cf, _ = _load(case_dir)
    case = cf.get("case") or {}
    facts = cf.get("facts") or []
    issues = cf.get("issues") or []
    claims = cf.get("claims") or []
    rels = cf.get("relations") or []
    parties = {p.get("pid"): p.get("name") or p.get("pid") for p in cf.get("parties") or []}
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    # V7 模板/配色：casefile.deck_style = 纸墨（默认）/ 律所蓝 / 白描；casefile.firm = 页脚单位名
    style = str(cf.get("deck_style") or "纸墨")
    palettes = {"纸墨": (0x9A, 0x1C, 0x1C), "律所蓝": (0x1F, 0x3A, 0x5F), "白描": (0x1A, 0x1A, 0x1A)}
    ACC = RGBColor(*palettes.get(style, palettes["纸墨"]))
    firm = str(cf.get("firm") or case.get("firm") or "")
    FOOT = ("　".join(x for x in [firm, "案情梳理 · 内部庭审准备材料，不对外提交"] if x))

    def blank():
        s = prs.slides.add_slide(prs.slide_layouts[6])
        ft = s.shapes.add_textbox(Inches(0.8), Inches(6.95), Inches(11.7), Inches(0.35)).text_frame
        ft.text = FOOT
        ft.paragraphs[0].font.size = Pt(9)
        ft.paragraphs[0].font.color.rgb = RGBColor(0x88, 0x88, 0x88)
        return s

    def bullets(slide, lines, left=0.8, top=1.5, width=11.7, height=5.4, size=16):
        tf = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
        tf.word_wrap = True
        for i, ln in enumerate(lines):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.text = ln
            para.font.size = Pt(size)

    # 1 封面
    s = blank()
    t = s.shapes.add_textbox(Inches(0.8), Inches(2.2), Inches(11.7), Inches(1.2)).text_frame
    t.text = (case.get("title") or "案件") + " · 案情梳理"
    t.paragraphs[0].font.size = Pt(36)
    t.paragraphs[0].font.bold = True
    meta = " · ".join(x for x in [DOMAINS[domain]["label"], case.get("program") or "", case.get("cause") or ""] if x)
    bullets(s, [meta, f"共 {len(facts)} 项事实 · {len(claims)} 项主张 · {len(issues)} 个争议焦点 · {len(rels)} 条法律关系"], top=3.6)
    # 2 当事人与主张
    s = blank()
    lines = ["当事人："] + [f"· {n}（{k}）" for k, n in parties.items()] + ["", "诉讼请求 / 主张："]
    for c in claims:
        who = parties.get(c.get("by"), c.get("by") or "—")
        lines.append(f"· {who}：{c.get('text') or ''}")
    bullets(s, lines, size=14)
    # 3 事实时间线（前 10 条）
    s = blank()
    fs = sorted(facts, key=lambda f: str(f.get("date") or ""))[:10]
    lines = ["事实经过（按日期，最多 10 条；完整见大事记 Word）："]
    for f in fs:
        lines.append(f"{f.get('date') or '—'}  {f.get('item') or ''}：{str(f.get('content') or '')[:70]}")
    bullets(s, lines, size=12)
    # 4 争点对照
    s = blank()
    lines = ["争议焦点（主张 ↔ 抗辩 ↔ 待证）："]
    for it in issues:
        lines.append(f"{it.get('iid') or ''} {it.get('title') or ''}｜主张：{str(it.get('claim') or '—')[:40]}｜抗辩：{str(it.get('counter') or '—')[:40]}｜待证：{str(it.get('focus') or '—')[:40]}")
    bullets(s, lines, size=12)
    # 5 法律关系
    s = blank()
    lines = ["法律关系："]
    for r in rels:
        lines.append(f"{parties.get(r.get('from'), r.get('from'))} → {parties.get(r.get('to'), r.get('to'))}：{r.get('kind') or ''} {r.get('object') or ''}（{r.get('basis') or '—'}）")
    bullets(s, lines, size=13)
    # 6 统计（原生形状柱，可编辑）
    s = blank()
    counts = {}
    for f in facts:
        counts[f.get("etype") or "other"] = counts.get(f.get("etype") or "other", 0) + 1
    from charts import ETYPE as _ET
    mx = max(counts.values()) if counts else 1
    bullets(s, ["事件类型分布（数与底稿一致）："], top=0.9, height=0.8, size=16)
    for i, (k, n) in enumerate(sorted(counts.items(), key=lambda x: -x[1])[:8]):
        y = 1.8 + i * 0.62
        s.shapes.add_textbox(Inches(0.8), Inches(y), Inches(2.2), Inches(0.4)).text_frame.text = _ET.get(k, k)
        barw = max(0.2, 6.0 * n / mx)
        shp = s.shapes.add_shape(1, Inches(3.0), Inches(y + 0.05), Inches(barw), Inches(0.32))
        shp.fill.solid()
        shp.fill.fore_color.rgb = ACC
        shp.line.fill.background()
        s.shapes.add_textbox(Inches(3.1 + barw), Inches(y), Inches(0.8), Inches(0.4)).text_frame.text = str(n)
    # 7 结束页（带模板信息，配色跟主题一致）
    s = blank()
    t = s.shapes.add_textbox(Inches(0.8), Inches(2.6), Inches(11.7), Inches(1.0)).text_frame
    t.text = "以上为案情梳理，不构成法律意见"
    t.paragraphs[0].font.size = Pt(28)
    t.paragraphs[0].font.bold = True
    t.paragraphs[0].font.color.rgb = ACC
    bullets(s, [FOOT, f"模板：{style} · 共 7 页"], top=3.7, size=12)
    prs.save(os.path.join(outdir, "案情梳理课件.pptx"))
    return ["案情梳理课件.pptx"], 0

def doc_timeline_summary(case_dir, outdir, domain):
    import timelinesummary
    return timelinesummary.make(case_dir, outdir, domain, DOMAINS[domain]["label"])


def doc_redraw(case_dir, outdir, domain):
    import redraw
    return redraw.make(case_dir, outdir, domain, DOMAINS[domain]["label"])


def doc_plan(case_dir, outdir, domain):
    import plan as _plan
    return _plan.make(case_dir, outdir, domain, DOMAINS[domain]["label"])


GENERATORS = {
    "complaint": lambda cd, od, dm: doc_petition(cd, od, dm, "complaint"),
    "defense": lambda cd, od, dm: doc_petition(cd, od, dm, "defense"),
    "evidence": doc_evidence, "chronicle": doc_chronicle, "timeline": doc_timeline,
    "board": doc_board, "cross_exam": doc_cross_exam, "property_leads": doc_property_leads,
    "timeline_summary": doc_timeline_summary,
    "relations": doc_relations, "charts": doc_charts, "confrontation": doc_confrontation,
    "deck": doc_deck, "redraw": doc_redraw, "plan": doc_plan,
}


import threading as _threading

_PROGRESS = _threading.local()


class BuildCancelled(Exception):
    """生成中途被用户停止（docgen.build 的进度回调抛出）。"""


def set_progress_hook(fn):
    """设当前线程的进度回调 fn(done, total, label)；传 None 清掉。"""
    _PROGRESS.fn = fn


def build(case_dir, domain, docs, outdir):
    os.makedirs(outdir, exist_ok=True)
    files, warns = [], []
    todo = [d for d in docs if d in GENERATORS and d in DOMAINS[domain]["docs"]]
    cb = getattr(_PROGRESS, "fn", None)
    for _i, dk in enumerate(todo):
        if cb:
            cb(_i, len(todo), DOC_LABELS.get(dk, dk).split("（")[0])
        fns, nwarn = GENERATORS[dk](case_dir, outdir, domain)
        files += fns
        if nwarn:
            if isinstance(nwarn, (list, tuple)):
                warns.extend(str(x) for x in nwarn)
            else:
                warns.append(f"{DOC_LABELS.get(dk, dk)}：有 {nwarn} 条事实无证据编号，已标［待补出处］")
    if cb:
        cb(len(todo), len(todo), "收尾")
    return files, warns
