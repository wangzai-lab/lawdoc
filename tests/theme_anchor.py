#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主题锚定单测：找主题文书（起诉状>申请书>答辩状）、非原告方 claims 过滤。"""
import os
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


mats = [
    {"name": "证据册_03.pdf", "text": "示例小区物业选聘方案（草案） 第一章 总则 …"},
    {"name": "证据清单_03.pdf", "text": "证据清单 原告：李某 被告：业委会 案由：业主撤销权纠纷"},
    {"name": "民事起诉状_业主撤销权纠纷_20261216.pdf", "text": "民事起诉状 原告：李某 被告：… 案由：业主撤销权纠纷"},
]
t = llm._find_theme_material(mats)
ok("起诉状被认成主题文书（不是证据册/清单）", t and t[0] == 0 and t[1] == 2 and t[2] == "M03", t)

mats2 = [{"name": "行政复议申请书.pdf", "text": "行政复议申请书 申请人：李某 被申请人：…"}, {"name": "证据.pdf", "text": "证据一…"}]
t2 = llm._find_theme_material(mats2)
ok("无起诉状时取申请书（rank 1）", t2 and t2[0] == 1 and t2[2] == "M01", t2)

mats3 = [{"name": "材料1.txt", "text": "答辩状 答辩人：某公司 因…一案提出答辩"}, {"name": "合同.pdf", "text": "买卖合同 甲方…"}]
t3 = llm._find_theme_material(mats3)
ok("只有答辩状时按正文头识别（rank 2）", t3 and t3[0] == 2 and t3[2] == "M01", t3)

ok("都没有返回 None", llm._find_theme_material([{"name": "合同.pdf", "text": "买卖合同 甲方乙方"}]) is None)

cf = {"parties": [{"pid": "P1", "name": "李某", "roles_verbatim": ["原告"]},
                  {"pid": "P2", "name": "业委会", "roles_verbatim": ["被告"]},
                  {"pid": "P3", "name": "街道办", "roles_verbatim": ["致：街道办"], "aliases": ["申请人"]}],
      "claims": [{"cid": "C1", "by": "P1", "text": "判令返还4800元"},
                 {"cid": "C2", "by": "P1", "text": "诉讼费由被告承担"},
                 {"cid": "C3", "by": "P3", "text": "请责令退回并公示"},
                 {"cid": "C4", "by": "P2", "text": "被告方主张"}],
      "uncertainties": []}
d = llm._drop_non_plaintiff_claims(cf, 0)
ok("只留原告方 claims（P1）", [c["cid"] for c in cf["claims"]] == ["C1", "C2"], cf["claims"])
ok("过滤数写进 uncertainties", d == 2 and any("主题锚定" in u for u in cf["uncertainties"]), cf["uncertainties"])

cf2 = {"parties": [{"pid": "P1", "name": "甲", "roles_verbatim": ["原告"]}, {"pid": "P2", "name": "乙", "roles_verbatim": ["被告"]}],
       "claims": [{"cid": "C1", "by": "P2", "text": "答辩主张"}], "uncertainties": []}
ok("非起诉状主题（答辩状 rank2）不过滤", llm._drop_non_plaintiff_claims(cf2, 2) == 0 and len(cf2["claims"]) == 1)

print("\nTHEME ANCHOR ALL OK (%d 项)" % ok_n)
