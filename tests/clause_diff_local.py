#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""条款精确比对与「30日→90日」防吞测试（纯本地、不调大模型）。

覆盖：
1) 抽取后置去重、跨块合并、出文书去重：前缀超长且只有句尾 30日/90日 不同的条款不得被截断前缀去重吞掉；完全重复仍正常去重。
2) 确定性两版 diff：期限（含中文数字）、金额（等价不误报）、比例、收款账号变动准确检出；HTML 标签剥掉后拼回原文逐字相等（无损自检）。
3) 单份关键数字清单：所有提取数值都是原文字串、原文照录。
4) 疑似重复模型判定护栏：即使模型返回 same=true，30日/90日 也被规则强制判 False；/vectors/merge 对数值冲突直接 400 拒绝。
5) API 端到端：粘贴文本 / 材料 ID 两种输入、HTML 下载、跨用户材料隔离。

跑法：.venv/bin/python tests/clause_diff_local.py   → 期望 CLAUSE DIFF ALL OK
"""
import os
import sys
import tempfile
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))
BASE = tempfile.mkdtemp(prefix="lawdoc-clause-diff-test-")
os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"

from fastapi.testclient import TestClient  # noqa: E402
import clause_diff as cd  # noqa: E402
import docgen  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
import vectors  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:160] if detail else ""))
    if not cond:
        fails.append(name)


# ---------- 1. 防截断前缀去重 ----------
base_p = "第八条 甲方应在收到乙方提交的经双方签字确认的竣工验收报告、完整结算资料、验收合格证书、付款申请书及合法有效的增值税专用发票，并经甲方财务部门及项目负责人双重审核确认无误后，"
for extra in ("", "补充条款细化说明：" * 4, "补充条款细化说明：" * 13):
    pre = base_p + extra
    f1 = {"fid": "F001", "date": "", "item": "约定付款期限", "content": pre + "30日内一次性支付合同款项。"}
    f2 = {"fid": "F002", "date": "", "item": "约定付款期限", "content": pre + "90日内一次性支付合同款项。"}
    facts = [f1, f2]
    kept, dropped = llm._drop_irrelevant(facts)
    ok(f"前缀去空白 {len(llm.norm_text(pre))} 字：_drop_irrelevant 两条都留", len(kept) == 2 and dropped == 0)
    ok(f"前缀去空白 {len(llm.norm_text(pre))} 字：_merge_extract 两条都留",
       len(llm._merge_extract([{"facts": facts, "parties": []}], [])["facts"]) == 2)
    ok(f"前缀去空白 {len(llm.norm_text(pre))} 字：docgen._dedupe_facts 两条都留",
       len(docgen._dedupe_facts(facts)) == 2)
dup_pair = [dict(f1), dict(f1, fid="F002")]
ok("字面完全重复的去重仍然生效", len(llm._drop_irrelevant(dup_pair)[0]) == 1 and len(docgen._dedupe_facts(dup_pair)) == 1)

# ---------- 2. 参数提取与两版精确 diff ----------
b_text = (
    "第八条 付款方式：甲方应在收到乙方开具的合法有效增值税专用发票之日起30日内，向乙方指定银行账户（账号：6222021234567890123）支付货款人民币45,000元。\n"
    "第九条 本合同任何一方逾期履行义务的，均按本合同约定承担相应违约责任，具体计算标准以本条后款所列费率及支付期限为准：每逾期一日按未付金额的万分之五支付违约金。\n"
    "第十条 本条款为不受任何版本变更影响的独立保密承诺条款，双方在合同签订、履行、解除及终止后均应持续履行保密义务，不因合作终止而免除。\n"
)
t_text = (
    "第八条 付款方式：甲方应在收到乙方开具的合法有效增值税专用发票之日起九十日内，向乙方指定银行账户（账号：6222021234567890999）支付货款人民币四万五千元。\n"
    "第九条 本合同任何一方逾期履行义务的，均按本合同约定承担相应违约责任，具体计算标准以本条后款所列费率及支付期限为准：每逾期一日按未付金额的千分之五支付违约金。\n"
    "第十条 本条款为不受任何版本变更影响的独立保密承诺条款，双方在合同签订、履行、解除及终止后均应持续履行保密义务，不因合作终止而免除。\n"
)
rep = cd.clause_diff(b_text, t_text, "原合同", "回传稿")
ok("diff 引擎声明不调用大模型、0 算力", rep["used_llm"] is False and rep["credits"] == 0)
ok("无损自检通过", rep["verified"]["lossless"] is True)
kinds_changes = [(pc["kind"], pc["old"], pc["new"]) for pc in rep["param_changes"]]
ok("句尾 30日→九十日（中文数字）被识别为期限变动", any(k == "days" and o == "30日" and n == "九十日" for k, o, n in kinds_changes), kinds_changes)
ok("收款账号末位改动被抓出", any(k == "longnums" for k, _o, _n in kinds_changes))
ok("万分之五→千分之五 被抓出", any(k == "ratios" for k, _o, _n in kinds_changes))
ok("45,000元 与 四万五千元 数值等价不误报金额变动", not any(k == "amounts" for k, _o, _n in kinds_changes), kinds_changes)
ok("未改动保密条款不计入 changed", sum(1 for x in rep["clauses"] if x["status"] == "unchanged") == 1)
# 独立验证 HTML 标签剥掉后是否严格等于去空白原文
for it in rep["clauses"]:
    a_strip = re.sub(r"<[^>]+>", "", it["base_html"])
    b_strip = re.sub(r"<[^>]+>", "", it["target_html"])
    ok(f"条款 seq={it['seq']} HTML 剥标签拼回原文逐字相等",
       a_strip == re.sub(r"\s+", "", it["base_text"]) and b_strip == re.sub(r"\s+", "", it["target_text"]))
ok("diff 报告 HTML 渲染包含 30日 与 九十日", "30日" in cd.render_html_report(rep) and "九十日" in cd.render_html_report(rep))

# 日期屏蔽：2026年1月15日 不应把「15日」当期限
dp = cd.extract_params("甲方应于2026年1月15日前交付货物，逾期宽限期为30日")
ok("日期屏蔽：15日不当期限，30日当期限", [x["raw"] for x in dp["days"]] == ["30日"] and len(dp["dates"]) == 1, dp["days"])

# ---------- 3. 单份关键数字清单 ----------
reg = cd.key_terms_register(b_text, "原合同")
ok("单份清单列出含期限金额条款", reg["counts"]["listed_clauses"] >= 2)
ok("单份清单 verified 标记", reg["verified"]["all_values_in_verbatim"] is True)
ok("每条照录原文非空且不含标签", all(r["verbatim"] and "<" not in r["verbatim_html"] for r in reg["rows"]))

# ---------- 4. 合并护栏与 judge_dups 模型不可越过的规则 ----------
fa = {"fid": "F001", "date": "", "item": "付款期限", "content": "甲方应于验收合格后30日内支付合同价款。"}
fb = {"fid": "F002", "date": "", "item": "付款期限", "content": "甲方应于验收合格后90日内支付合同价款。"}
ok("param_conflict 识别 30日 vs 90日", cd.param_conflict(fa["content"], fb["content"]) is True)
ok("param_conflict 不误判等价中文数字", cd.param_conflict("三十日内付款", "30日内付款") is False)

_orig_chat = llm.chat
try:
    # 故意让模型错误地判 same=true，验证规则护栏在模型之前拦截（模型根本不会被调用）
    def bad_model(*a, **kw):
        raise RuntimeError("模型不应被调用")

    llm.chat = bad_model
    res, _pt, _ct, _cr = vectors.judge_dups(1, {"facts": [fa, fb]}, "http://mock.local/v1", "k", "m",
                                           pairs=[{"a": "F001", "b": "F002", "score": 0.99, "conf": "high"}])
    ok("judge_dups 对 30日/90日 不送模型直接判 same=False", len(res) == 1 and res[0]["same"] is False and res[0].get("guarded") is True, res)
finally:
    llm.chat = _orig_chat

# ---------- 5. API 端到端 ----------
c = TestClient(main.app)
tok = c.post("/api/auth/register", json={"username": "cduser1", "password": "pass1234"}).json()["token"]
H = {"Authorization": "Bearer " + tok}
cid = c.post("/api/cases", headers=H, json={"title": "合成合同审核测试", "domain": "civil"}).json()["id"]
m1 = c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": "原合同.docx", "text": b_text}).json()
m2 = c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": "回传稿.docx", "text": t_text}).json()
m1_id = m1.get("id") or m1.get("material_id") or m1.get("mid")
m2_id = m2.get("id") or m2.get("material_id") or m2.get("mid")
if not isinstance(m1_id, int):
    mlist = c.get(f"/api/cases/{cid}", headers=H).json()["materials"]
    m1_id, m2_id = mlist[0]["id"], mlist[1]["id"]

r_paste = c.post(f"/api/cases/{cid}/clause-diff", headers=H,
                 json={"base_text": b_text, "target_text": t_text, "only_changes": True})
ok("API 粘贴文本精确比对 200 且抓到 30日→九十日", r_paste.status_code == 200 and any(pc["old"] == "30日" for pc in r_paste.json()["param_changes"]), r_paste.status_code)
ok("only_changes=true 时未变条款被过滤但 counts 保留全量", all(x["status"] != "unchanged" for x in r_paste.json()["clauses"]) and r_paste.json()["counts"]["unchanged"] == 1)

r_mid = c.post(f"/api/cases/{cid}/clause-diff", headers=H,
               json={"base_mid": m1_id, "target_mid": m2_id})
ok("API 材料 ID 比对 200", r_mid.status_code == 200 and r_mid.json()["counts"]["changed"] == 2, r_mid.text[:120])
r_reg = c.post(f"/api/cases/{cid}/clause-diff", headers=H, json={"mode": "register", "base_mid": m1_id})
ok("API 单份清单模式 200", r_reg.status_code == 200 and r_reg.json()["mode"] == "register")
r_html = c.post(f"/api/cases/{cid}/clause-diff/html", headers=H, json={"base_mid": m1_id, "target_mid": m2_id})
ok("HTML 报告下载 200 且为附件、含完整 3 段", r_html.status_code == 200 and "attachment" in r_html.headers.get("content-disposition", "") and "第十条" in r_html.text)

# 跨用户隔离：另一个用户拿 m1_id 传自己的案件做比对 → 404
tok2 = c.post("/api/auth/register", json={"username": "cduser2", "password": "pass1234"}).json()["token"]
H2 = {"Authorization": "Bearer " + tok2}
cid2 = c.post("/api/cases", headers=H2, json={"title": "他人案件", "domain": "civil"}).json()["id"]
r_forbid = c.post(f"/api/cases/{cid2}/clause-diff", headers=H2, json={"base_mid": m1_id, "base_text": "备用文本", "target_text": "对照文本"})
# base_text 为空才读 mid；这里再发一次纯 mid 越权测试
r_forbid2 = c.post(f"/api/cases/{cid2}/clause-diff", headers=H2, json={"base_mid": m1_id, "target_text": "对照文本"})
ok("跨用户读取他人材料 ID 返回 404", r_forbid.status_code == 200 and r_forbid2.status_code == 404, (r_forbid.status_code, r_forbid2.status_code))

# vectors/merge 数值冲突 400 拦截、一致可合
cf_m = {"case": {"title": "t"}, "facts": [
    {"fid": "F001", "date": "", "item": "付款期限", "content": "甲方应在验收合格后30日内向乙方支付货款。"},
    {"fid": "F002", "date": "", "item": "付款期限", "content": "甲方应在验收合格后90日内向乙方支付货款。"},
], "issues": [], "relations": [], "claims": [], "uncertainties": []}
cfp = os.path.join(BASE, "cases", str(cid), "casefile.json")
os.makedirs(os.path.dirname(cfp), exist_ok=True)
import json
json.dump(cf_m, open(cfp, "w", encoding="utf-8"), ensure_ascii=False)
rm = c.post(f"/api/cases/{cid}/vectors/merge", headers=H, json={"keep": "F001", "drop": "F002"})
ok("merge 接口拒绝合并 30日与90日（400）且原文未被改", rm.status_code == 400 and len(json.load(open(cfp))["facts"]) == 2, rm.text[:140])

# 前端 DOM 与入口函数存在
idx = open(os.path.join(ROOT, "studio", "static", "index.html"), encoding="utf-8").read()
ok("材料页含条款精确比对卡片与函数", all(k in idx for k in ("cdBaseSel", "cdTargetSel", "runClauseDiff('diff')", "runClauseDiff('register')", "exportClauseDiffHtml")))
ok("前端请求路径用 CASE.case.id（防止 CASE.id undefined）",
   "/api/cases/'+CASE.case.id+'/clause-diff" in idx and "/api/cases/'+CASE.id+'/clause-diff" not in idx)

import shutil
shutil.rmtree(BASE, ignore_errors=True)
if fails:
    print("CLAUSE DIFF FAILED:", fails)
    sys.exit(1)
print("CLAUSE DIFF ALL OK")
