#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抽取防截断/防幻觉守卫单测（不联网）：切块、合并、引用校验、截断重试。

跑法：.venv/bin/python tests/extract_guards.py
"""
import os
import tempfile
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "studio"))
os.environ["LAWDOC_LLM_MOCK"] = "1"
import llm  # noqa: E402

ok_n = 0


def ok(name, cond, info=""):
    global ok_n
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    if cond:
        ok_n += 1
    else:
        raise SystemExit(1)


# 1) 切块：不丢字、带重叠、每块不超限
text = "\n".join(f"第{i}行：" + "甲" * 40 for i in range(400))
parts = llm.split_text(text, size=2000, overlap=100)
ok("切块数量 > 1", len(parts) > 1, len(parts))
ok("每块不超上限", all(len(p) <= 2000 for p in parts), max(len(p) for p in parts))
joined = "".join(parts)
ok("原文每个标记行都还在", all(f"第{i}行：" in joined for i in (0, 100, 399)))
ok("相邻块有重叠（跨块句不丢）", any(parts[0][-40:] in parts[1] for _ in [0]))

# 2) 合并：同名当事人合并、事实去重重编号、争点 fid 跟着改
a = {"case": {"title": "甲诉乙"}, "parties": [{"pid": "P1", "name": "甲公司"}, {"pid": "P2", "name": "乙公司"}],
     "facts": [{"fid": "F001", "date": "2025-01-01", "item": "签合同", "content": "甲公司签订合同", "parties": ["P1", "P2"], "mid": "M01"}],
     "issues": [{"iid": "I1", "title": "合同是否成立", "fact_fids": ["F001"]}], "claims": [], "relations": []}
b = {"case": {"cause": "买卖合同纠纷"}, "parties": [{"pid": "P1", "name": "甲公司", "aliases": ["原告"]}],
     "facts": [{"fid": "F001", "date": "2025-01-01", "item": "签合同", "content": "甲公司签订合同", "parties": ["P1"], "mid": "M01"},
               {"fid": "F002", "date": "2025-02-01", "item": "未交货", "content": "乙公司未交货", "parties": ["P1"], "mid": "M01"}],
     "issues": [{"iid": "I1", "title": "是否逾期交货", "fact_fids": ["F002"]}], "claims": [], "relations": []}
m = llm._merge_extract([a, b], [{"name": "合同"}, {"name": "对账单"}])
ok("当事人按名称去重", [p["name"] for p in m["parties"]] == ["甲公司", "乙公司"], m["parties"])
ok("别名并入", m["parties"][0]["aliases"] == ["原告"])
ok("事实去重 + 重编号", len(m["facts"]) == 2 and [f["fid"] for f in m["facts"]] == ["F001", "F002"], m["facts"])
ok("争点 fid 重映射", m["issues"][1]["fact_fids"] == ["F002"], m["issues"])
ok("case 字段合并", m["case"].get("title") == "甲诉乙" and m["case"].get("cause") == "买卖合同纠纷")
ok("materials 用实际材料表", [x["name"] for x in m["materials"]] == ["合同", "对账单"])

# 3) 引用校验：照录匹配 / 改写未匹配 / 无效 pid / 无效 fact_fid
data = {"parties": [{"pid": "P1", "name": "甲公司"}],
        "facts": [{"fid": "F001", "mid": "M01", "content": "甲公司于2025年3月1日签订买卖合同", "parties": ["P1"]},
                  {"fid": "F002", "mid": "M01", "content": "乙公司于2025年9月9日单方解除合同并拒付全部货款", "parties": ["P1", "P9"]}],
        "issues": [{"iid": "I1", "title": "x", "fact_fids": ["F001", "F404"]}], "claims": [], "relations": []}
mats = [{"name": "合同", "text": "2025年3月1日，甲公司于2025年3月1日签订买卖合同，约定货款十万元。"}]
probs = llm.verify_casefile(data, mats, check_quotes=True)
ok("原文对上的不标 quote_ok", "quote_ok" not in data["facts"][0])
ok("改写/编造的被标 quote_ok=False", data["facts"][1].get("quote_ok") is False)
ok("问题条数 = 3", len(probs) == 3, probs)
ok("问题含未匹配", any("未在原文找到" in p and "F002" in p for p in probs))
ok("无效当事人被剔除", data["facts"][1]["parties"] == ["P1"])
ok("无效 fact_fid 被剔除", data["issues"][0]["fact_fids"] == ["F001"])

# 4) mock 端到端：小 chunk 强制切块 → 多批合并
llm.CHUNK_CHARS = 600
llm.CHUNK_OVERLAP = 50
long_text = "\n".join(f"2025年1月{i+1}日 第{i}条约定：甲公司向乙公司供货 {i} 件。" for i in range(60))
d, pt, ct, info = llm.extract_casefile("http://x", "k", "m", [{"name": "长合同", "text": long_text}])
ok("端到端切块生效", info["chunks"] > 1, info)
ok("端到端返回 facts", isinstance(d.get("facts"), list) and len(d["facts"]) >= 1)
llm.CHUNK_CHARS = 9000

# 5) 截断重试：第一次 finish_reason=length → 对半再分重试
llm._MOCK_TRUNC[0] = 1
big = "=== 材料 M01：x ===\n" + "\n".join("第%d行 " % i + "内容" * 20 for i in range(120))
d2, pt2, ct2, r2, cr2 = llm._extract_block("http://x", "k", "m", big, "")
ok("截断后对半重试", r2 >= 1, r2)
ok("重试后仍有 facts", len(d2.get("facts") or []) >= 1)

# 6) 短材料（≤2400字）非截断坏 JSON：同块自动重试 1 次后成功，不再直接报错
import json as _json
orig_chat = llm.chat
_calls = {"n": 0}
_GOOD6 = _json.dumps({"case": {"title": "短块案"}, "materials": [], "parties": [{"pid": "P1", "name": "甲"}],
                      "facts": [{"fid": "F001", "item": "签合同", "content": "甲签合同", "parties": ["P1"], "mid": "M01"}],
                      "claims": [], "issues": [], "relations": [], "uncertainties": []}, ensure_ascii=False)
def _fake_chat_first_bad(*a, **kw):
    _calls["n"] += 1
    if _calls["n"] == 1:
        return '```json\n{"case": {"title": "半截",', 100, 30, "stop", 0.0
    return "```json\n" + _GOOD6[:-1] + ",}\n", 120, 80, "stop", 0.0
llm.chat = _fake_chat_first_bad
try:
    d6, _p6, _c6, r6, _k6 = llm._extract_block("http://x", "k", "m", "2025年1月1日甲公司与乙公司签订合同。", "")
finally:
    llm.chat = orig_chat
ok("短块坏 JSON 自动重试成功", d6.get("case", {}).get("title") == "短块案" and r6 == 1 and _calls["n"] == 2, (_calls["n"], r6))

# 字符串内未转义英文双引号 / 字符串内换行 / 尾部解释文字 / 局部字段损坏抢救
p_bad1 = '{"case":{"title":"测试"},"facts":[{"fid":"F001","item":"公告","content":"载明"本次选举产生业委会"决议，涉及金额"五万元"。"}]}\n以上是抽取结果，请查收。'
d_b1 = llm._parse_json(p_bad1)
ok("字符串内未转义英文引号与尾部废话自动修复", isinstance(d_b1, dict) and len(d_b1["facts"]) == 1 and "本次选举" in d_b1["facts"][0]["content"], str(d_b1)[:80])
p_bad2 = '{"facts":[{"fid":"F001","content":"第一行\n第二行"}],"claims":[{"cid":"C1","text":"请求\"坏掉'
d_b2 = llm._parse_json(p_bad2)
ok("尾部 claims 损坏时仍可抢救完整 facts 字段", isinstance(d_b2, dict) and isinstance(d_b2.get("facts"), list) and d_b2["facts"][0]["content"] == "第一行\n第二行", str(d_b2)[:80])
p_think = '<think>思考过程里提到 {"fake": 1}</think>\n```json\n{"facts":[{"fid":"F001","content":"成立"}]}\n```'
d_b3 = llm._parse_json(p_think)
ok("think 标签与围栏包裹可正确剥离", isinstance(d_b3, dict) and d_b3["facts"][0]["content"] == "成立", str(d_b3)[:60])

m_alias = llm._merge_extract([
    {"parties": [{"pid": "P1", "name": "张某某", "aliases": ["原告"]}], "facts": [{"fid": "F1", "item": "a", "content": "c1", "parties": ["P1"]}]},
    {"parties": [{"pid": "P1", "name": "原告（业主）"}, {"pid": "P2", "name": "业委会", "aliases": ["被告"]}], "facts": [{"fid": "F1", "item": "b", "content": "c2", "parties": ["P1"]}]},
], None)
ok("多块泛称当事人按别名/诉讼地位归并", len([p for p in m_alias["parties"] if p["pid"] == m_alias["facts"][1]["parties"][0]]) == 1 and m_alias["facts"][1]["parties"] == [m_alias["facts"][0]["parties"][0]], [(p["pid"], p["name"]) for p in m_alias["parties"]])

th_doc = "民事起诉状\n诉讼请求\n一、判决撤销某决议；\n二、判令被告返还四万五千元。\n事实与理由\n原告认为还应申请调取记录，请求撤销该决定。"
d_th = {"claims": [{"cid": "C1", "text": "判决撤销某决议"}, {"cid": "C2", "text": "判令被告返还四万五千元"}, {"cid": "C3", "text": "申请调取记录，请求撤销该决定"}]}
dr = llm.filter_claims_by_theme(d_th, th_doc)
ok("诉请过滤只对照诉讼请求章节不捞事实理由尾句", dr == 1 and [c["cid"] for c in d_th["claims"]] == ["C1", "C2"], [c["text"] for c in d_th["claims"]])

print("\nALL OK (%d 项)" % ok_n)
