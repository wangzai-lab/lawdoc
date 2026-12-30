#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 出图方案（V0 规范引擎的轻量版，自写，不引上游 v3 代码）。

回答三件事：给谁看 / 要回答什么问题 / 出哪几张图（取舍与红线）。只做清单与对照，不下法律判断。
底稿可选字段 casefile.plan = {"audience": "...", "occasion": "...", "question": "...", "side": "原告/被告"}
"""
import os

from docx import Document
from docx.shared import Cm, Pt

FONT_CN, FONT_EN = "宋体", "Times New Roman"
BLANK = "＿＿＿＿＿＿"

# 每类交付物：回答什么问题 / 数据来源（写清依赖底稿哪一段）
DOC_SPEC = {
    "complaint": ("诉状事实部分：按时间与要点把事实写成诉状体", "facts + evidence_no"),
    "defense": ("答辩状事实部分：对起诉状事实逐段回应", "facts + issues"),
    "evidence": ("证据目录：证据编号 / 名称 / 证明对象 / 对应事实", "facts.evidence_no"),
    "chronicle": ("大事记（Word 交付 + A4 简表 + Excel 母表，可按争点分组）", "facts + issues"),
    "timeline": ("事实时间轴（纵向清单版 SVG）", "facts"),
    "timeline_summary": ("时间轴摘要图（SVG/PNG/PPTX/VSDX/drawio）+ 溯源索引", "facts"),
    "board": ("交互案件看板：事实 / 时间线 / 对照矩阵 / 争点 / 证据 / 待审 / 统计", "facts + issues + relations"),
    "cross_exam": ("质证意见空表（结论栏留空，由律师填）", "evidence_no"),
    "property_leads": ("财产线索表（空表）", "—"),
    "relations": ("法律关系图：谁与谁、就什么标的、何种关系", "relations"),
    "charts": ("统计图：类型 / 按月 / 证据覆盖 / 主体跨度 / 资金流向 / 日期精度", "facts"),
    "confrontation": ("庭前对抗图 + 分析表：主张 / 抗辩 / 待证 / 要件 / 决定性", "issues"),
    "deck": ("案情梳理课件（PPTX，可编辑形状）", "facts + issues + relations"),
    "redraw": ("事实时间轴重画（白描 / 墨红 / 简蓝）", "facts"),
    "plan": ("本件：出图方案（三问 / 清单 / 取舍 / 红线 / 编号对照）", "casefile"),
}


def _doc():
    doc = Document()
    s = doc.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.top_margin = s.bottom_margin = Cm(2.2)
    s.left_margin = s.right_margin = Cm(2.4)
    return doc


def _p(doc, text="", size=21, bold=False, align=None, after=4):
    p = doc.add_paragraph()
    if align == "center":
        p.alignment = 1
    p.paragraph_format.space_after = Pt(after)
    if text:
        r = p.add_run(text)
        r.bold = bold
        r.font.size = Pt(size / 2)
        r.font.name = FONT_EN
        from docx.oxml.ns import qn
        r._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), FONT_CN)
    return p


def _tbl(doc, heads, rows, widths, size=18):
    t = doc.add_table(rows=1, cols=len(heads))
    t.style = "Table Grid"
    for i, h in enumerate(heads):
        t.columns[i].width = Cm(widths[i])
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold = True
        r.font.size = Pt(size / 2)
    for row in rows:
        cs = t.add_row().cells
        for i, v in enumerate(row):
            cs[i].text = ""
            r = cs[i].paragraphs[0].add_run("" if v is None else str(v))
            r.font.size = Pt(size / 2)
    return t


def make(case_dir, outdir, domain, domain_label=""):
    import docgen
    cf, _ = docgen._load(case_dir)
    case = cf.get("case") or {}
    facts = cf.get("facts") or []
    issues = cf.get("issues") or []
    rels = cf.get("relations") or []
    claims = cf.get("claims") or []
    plan = cf.get("plan") or {}
    docs_sel = [d for d in docgen.DOMAINS[domain]["docs"]]
    fn = "出图方案.docx"
    doc = _doc()
    _p(doc, (case.get("title") or "案件") + "　出图方案", 30, True, "center", 6)
    _p(doc, f"{domain_label} · 共 {len(facts)} 项事实 / {len(claims)} 项主张 / {len(issues)} 个争点 / {len(rels)} 条关系",
       18, False, "center", 8)

    # 一、三问
    _p(doc, "一、三问（律师回答；未填的留空）", 22, True)
    _tbl(doc, ["问题", "回答"], [
        ["给谁看（法官 / 合议庭 / 当事人 / 内部）", plan.get("audience") or BLANK],
        ["在什么场合用（开庭 / 调解 / 内部讨论 / 汇报）", plan.get("occasion") or BLANK],
        ["要回答什么问题（一句话）", plan.get("question") or BLANK],
        ["代理方", plan.get("side") or BLANK],
    ], [8.0, 8.0])
    _p(doc, "", 14)

    # 二、拟出图清单
    _p(doc, "二、拟出图清单（本机件，按数据依赖排序）", 22, True)
    rows = []
    for d in docs_sel:
        what, src = DOC_SPEC.get(d, ("—", "—"))
        label = docgen.DOC_LABELS.get(d, d)
        rows.append([label, what, src])
    _tbl(doc, ["交付物", "回答什么问题", "数据来源"], rows, [4.6, 7.4, 4.0], size=17)
    _p(doc, "", 14)

    # 三、取舍清单（底稿现状 → 哪些图暂时出不来 / 会缺什么）
    _p(doc, "三、取舍清单（按底稿现状自动核对）", 22, True)
    cut = []
    if not facts:
        cut.append("底稿没有事实：时间轴 / 大事记 / 统计图都会是空图，先做事实抽取。")
    if not issues:
        cut.append("没有争点（issues）：庭前对抗图、大事记按争点分组、看板争点页会是空的。")
    if not rels:
        cut.append("没有法律关系（relations）：法律关系图只有当事人没有连线。")
    if not claims:
        cut.append("没有诉讼请求/主张（claims）：对抗图「一方主张」栏为空。")
    no_ev = [f.get("fid") for f in facts if not f.get("evidence_no")]
    if no_ev:
        cut.append(f"{len(no_ev)} 项事实没有证据编号（{', '.join(str(x) for x in no_ev[:8])}…）：文书里标［待补出处］。")
    amt = [f for f in facts if isinstance(f.get("amount"), (int, float))]
    if not amt:
        cut.append("没有带金额的事实：统计图「资金流向」面板会显示无数据。")
    coarse = [f for f in facts if str(f.get("date_certainty") or "") in ("year", "month", "range")]
    if coarse:
        cut.append(f"{len(coarse)} 项事实日期只到年/月：时间轴上按该年/该月末尾排，统计图画成区间胶囊（不装作精确日期）。")
    if len(facts) > 20:
        cut.append(f"事实 {len(facts)} 项 > 20：重画（V1）只放前 20 项，完整内容看大事记。")
    if not cut:
        cut.append("底稿数据齐备，无取舍项。")
    for x in cut:
        _p(doc, "· " + x, 18)
    _p(doc, "", 14)

    # 四、红线清单
    _p(doc, "四、红线清单（出图与文书一律遵守）", 22, True)
    for x in ["照录原文：图上/表上的话只删不改写，逐字对不上原文的标「待核」。",
              "不作法律判断：不写「构成违约」「应予支持」之类结论，只列材料载明的内容。",
              "当事人、法院、案号、落款留空为＿＿＿＿＿＿，不代填。",
              "无证据编号的事实标［待补出处］；日期精度照底稿（只到年/月不写成日）。",
              "深红只标一处（关键事实），其余不标；各方说法不一就并列，不替读者择一。",
              "数字由脚本从底稿算出，不手写；同输入同 digest。"]:
        _p(doc, "· " + x, 18)
    _p(doc, "", 14)

    # 五、编号对照
    _p(doc, "五、编号对照（同一件事在各件里指向同一个编号）", 22, True)
    by_date = sorted(facts, key=lambda f: (str(f.get("date") or "9999"), str(f.get("fid") or "")))
    seq = {f.get("fid"): i for i, f in enumerate(by_date, 1)}
    issue_of = {}
    for it in issues:
        for fid in (it.get("fact_fids") or []):
            issue_of.setdefault(fid, []).append(it.get("iid") or "")
    rows = []
    for idx, f in enumerate(facts, 1):
        fid = f.get("fid") or ""
        rows.append([fid, str(idx), str(seq.get(fid, "")), str(seq.get(fid, "")) if seq.get(fid, 99) <= 20 else "—",
                     " ".join(issue_of.get(fid, [])) or "—", f.get("evidence_no") or "待补"])
    _tbl(doc, ["事实号", "大事记序号", "时间轴节点", "重画节点", "关联争点", "证据编号"], rows,
         [2.6, 2.6, 2.6, 2.4, 3.0, 2.8], size=16)
    _p(doc, "", 12)
    _p(doc, "说明：本件只做清单与对照，不改变任何事实；三问填在「⑤ 生成文书」页的「出图方案 / 模板」里。", 16)
    doc.save(os.path.join(outdir, fn))
    return [fn], []
