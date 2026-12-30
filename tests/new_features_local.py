#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本轮新功能本地单测（不需要网络 / LLM）：

看板（对照矩阵 / 分泳道 / 裁决落库 API）、统计图 8 面板、V5 决定性要件、V4 大事记三件、
V7 课件模板与页脚、V1 重画（白描/墨红/简蓝）、V0 出图方案。

用法：.venv314/bin/python tests/new_features_local.py   → 期望 NEW FEATURES ALL OK
"""
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))
import tempfile
BASE = tempfile.mkdtemp(prefix="lawdoc-newfeat-test-")
FIX = os.path.join(ROOT, "tests", "fixtures", "sample_case")
os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"

import docgen  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:120] if detail else ""))
    if not cond:
        fails.append(name)


# ---------- 夹具：拷一份 case 109，并给争点补 requirement / decisive ----------
cd = os.path.join(BASE, "case")
shutil.copytree(FIX, cd)
cf = json.load(open(os.path.join(cd, "casefile.json"), encoding="utf-8"))
cf["issues"][0]["decisive"] = True
cf["issues"][0]["requirement"] = "是否属于业主共有收益"
cf["deck_style"] = "律所蓝"
cf["firm"] = "浙江某某律师事务所"
cf["redraw_style"] = "白描"
cf["plan"] = {"audience": "合议庭", "occasion": "开庭", "question": "补贴该不该返还", "side": "原告"}
json.dump(cf, open(os.path.join(cd, "casefile.json"), "w", encoding="utf-8"), ensure_ascii=False)
out = os.path.join(BASE, "out")

# ---------- 1 全套生成 ----------
files, warns = docgen.build(cd, "civil", docgen.DOMAINS["civil"]["docs"], out)
ok("全套生成件数 >= 26", len(files) >= 26, len(files))
for fn in ["出图方案.docx", "案件大事记-简表.docx", "案件大事记-母表.xlsx", "重画-白描.svg", "重画-白描.png"]:
    ok("生成 " + fn, fn in files)

# ---------- 2 统计图 8 面板 ----------
svg = open(os.path.join(out, "统计图.svg"), encoding="utf-8").read()
for t in ["事件类型分布", "玫瑰图", "按月", "证据覆盖", "关键事实占比", "哑铃图", "资金流向", "日期精度区间"]:
    ok("统计图面板：" + t, t in svg)
ok("统计图不含 NaN", "NaN" not in svg and "nan" not in svg)

# ---------- 3 V5 决定性要件 ----------
csv = open(os.path.join(out, "庭审对抗图.svg"), encoding="utf-8").read()
ok("对抗图：决定性要件标记", "决定性要件" in csv and "#7a1a0c" in csv)
ok("对抗图：要件文字", "要件：是否属于业主共有收益" in csv)
from openpyxl import load_workbook  # noqa: E402
wb = load_workbook(os.path.join(out, "对抗分析表.xlsx"))
ws = wb.active
heads = [c.value for c in ws[2]]
ok("对抗表：要件/决定性两列", "要件" in heads and "决定性" in heads, heads[:6])
ok("对抗表：决定性=是", any(r[3].value == "是" for r in ws.iter_rows(min_row=3)), )

# ---------- 4 V4 大事记三件 ----------
from docx import Document  # noqa: E402
d = Document(os.path.join(out, "案件大事记.docx"))
txt = "\n".join(p.text for p in d.paragraphs)
ok("大事记：按争点分组", "按争议焦点分组" in txt and "决定性要件" in txt)
ok("大事记：表数增加（主表+每组表）", len(d.tables) >= 2, len(d.tables))
d2 = Document(os.path.join(out, "案件大事记-简表.docx"))
sec = d2.sections[0]
ok("大事记简表：横向 A4", sec.page_width > sec.page_height, (sec.page_width, sec.page_height))
wb2 = load_workbook(os.path.join(out, "案件大事记-母表.xlsx"))
ok("大事记母表：有律师填的列", any("律师填" in str(c.value or "") for c in wb2.active[2]))

# ---------- 5 V7 课件模板 ----------
from pptx import Presentation  # noqa: E402
prs = Presentation(os.path.join(out, "案情梳理课件.pptx"))
ok("课件：7 页（+结束页）", len(prs.slides) == 7, len(prs.slides))
foot = "\n".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
ok("课件：页脚单位名", "浙江某某律师事务所" in foot)
ok("课件：模板配色已应用", "律所蓝" in foot or "模板" in "\n".join(
    sh.text_frame.text for sh in prs.slides[-1].shapes if sh.has_text_frame))

# ---------- 6 V1 重画三风格 ----------
for style, fn in (("墨红", "重画-墨红.svg"), ("简蓝", "重画-简蓝.svg")):
    cf2 = json.load(open(os.path.join(cd, "casefile.json"), encoding="utf-8"))
    cf2["redraw_style"] = style
    json.dump(cf2, open(os.path.join(cd, "casefile.json"), "w", encoding="utf-8"), ensure_ascii=False)
    fs, ws_ = docgen.doc_redraw(cd, out, "civil")
    ok("重画风格 " + style, fn in fs, fs)
cf2["redraw_style"] = "白描"
json.dump(cf2, open(os.path.join(cd, "casefile.json"), "w", encoding="utf-8"), ensure_ascii=False)
baimiao = open(os.path.join(out, "重画-白描.svg"), encoding="utf-8").read()
qichuan = open(os.path.join(out, "重画-墨红.svg"), encoding="utf-8").read()
def _hexes(s):
    return set(re.findall(r"#[0-9a-f]{6}", s.lower()))


def _gray(h):
    return h[1:3] == h[3:5] == h[5:7]


ok("白描 = 纯黑白（全部灰阶 hex）", all(_gray(h) for h in _hexes(baimiao)), sorted(_hexes(baimiao)))
ok("墨红 = 有彩色（不是全灰阶）", not all(_gray(h) for h in _hexes(qichuan)), sorted(_hexes(qichuan)))

# ---------- 7 V0 出图方案 ----------
d3 = Document(os.path.join(out, "出图方案.docx"))
t3 = "\n".join(p.text for p in d3.paragraphs)
for k in ["三问", "拟出图清单", "取舍清单", "红线清单", "编号对照"]:
    ok("出图方案：" + k, k in t3)
ok("出图方案：三问已填", "合议庭" in "\n".join(c.text for t in d3.tables for r in t.rows for c in r.cells))
ok("出图方案：编号对照表", any("事实号" in str(c.text) for t in d3.tables for c in t.rows[0].cells))

# ---------- 8 看板：对照矩阵 / 泳道 / 裁决落库 ----------
html = open(os.path.join(out, "案件看板.html"), encoding="utf-8").read()
ok("看板：对照矩阵页签", 'data-p="matrix"' in html and "renderMatrix" in html)
ok("看板：分泳道", 'id="tlLane"' in html and "lanes" in html)
ok("看板：裁决落库 JS", "saveDecision" in html and "/decisions" in html)
m = re.search(r"<script>(.*)</script>", html, re.S)
open(os.path.join(BASE, "board.js"), "w", encoding="utf-8").write(m.group(1))

# ---------- 9 裁决落库 API（TestClient + mock） ----------
from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402
c = TestClient(main.app)
r = c.post("/api/auth/register", json={"username": "tutu2", "password": "pass1234"})
tok = r.json()["token"]
H = {"Authorization": "Bearer " + tok}
r = c.post("/api/cases", headers=H, json={"title": "裁决落库测试", "domain": "civil"})
cid = r.json()["id"]
r = c.post(f"/api/cases/{cid}/decisions", headers=H, json={"key": "F001#无证据编号", "value": "存疑"})
ok("decisions POST", r.status_code == 200 and r.json().get("count") == 1, r.text[:80])
r = c.get(f"/api/cases/{cid}/decisions", headers=H)
ok("decisions GET 回读", r.json()["decisions"].get("F001#无证据编号") == "存疑", r.text[:80])
r = c.post(f"/api/cases/{cid}/decisions", headers=H, json={"key": "F001#无证据编号", "value": ""})
ok("decisions 撤销", r.json().get("count") == 0, r.text[:80])
r = c.post(f"/api/cases/{cid}/decisions", headers=H, json={"key": "", "value": "确认"})
ok("decisions 缺 key 400", r.status_code == 400)
r = c.delete(f"/api/cases/{cid}", headers=H)
ok("清理测试案", r.status_code == 200)

print("\n" + ("NEW FEATURES ALL OK" if not fails else f"FAILED {len(fails)}: {fails}"))
sys.exit(1 if fails else 0)
