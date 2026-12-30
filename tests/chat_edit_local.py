#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 对话修订底稿（mock）+ 无关事实过滤 + ops 应用 单测。

跑法：.venv/bin/python tests/chat_edit_local.py
"""
import os
import tempfile
import shutil
import sys

base = tempfile.mkdtemp(prefix="lawdoc-lawdoc-chat-test-")
shutil.rmtree(base, ignore_errors=True)
os.environ["LAWDOC_STUDIO_DATA"] = base
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "studio"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

from fastapi.testclient import TestClient  # noqa: E402

import llm  # noqa: E402
import main  # noqa: E402

c = TestClient(main.app)
ok_n = 0


def ok(name, cond, info=""):
    global ok_n
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    if cond:
        ok_n += 1
    else:
        raise SystemExit(1)


# ---------- 1. 无关事实过滤 ----------
facts = [
    {"fid": "F001", "date": "2026-10-03", "item": "转出补贴5笔", "content": "10月3日转出“补贴”5笔，每笔2,400元", "key": True},
    {"fid": "F002", "date": "2026-10-03", "item": "转出补贴5笔", "content": "10月3日转出“补贴”5笔，每笔2,400元", "key": True},   # 完全重复
    {"fid": "F003", "date": "", "item": "合同生效", "content": "本协议一式两份，自双方签字盖章之日起生效。", "key": False},           # 格式条款
    {"fid": "F004", "date": "2026-12-23", "item": "提起诉讼", "content": "具状人：李某 日期：2026年12月23日", "key": False},           # 落款
    {"fid": "F005", "date": "", "item": "附则", "content": "附则：本规则自2020年施行，未尽事宜另行协商解决。", "key": False},
    {"fid": "F006", "date": "", "item": "合同生效", "content": "本协议一式两份，自双方签字盖章之日起生效。", "key": True},            # key=True 保留
    {"fid": "F007", "date": "2026-11-16", "item": "递交履职申请", "content": "原告向街道递交履职申请", "key": True},
]
kept, dropped = llm._drop_irrelevant(facts)
ok("格式条款/落款/附则被过滤", [f["fid"] for f in kept] == ["F001", "F006", "F007"], [f["fid"] for f in kept])
ok("重复与过滤计数", dropped == 4, dropped)

# ---------- 2. apply_ops ----------
cf = {"parties": [{"pid": "P1", "name": "甲公司"}, {"pid": "P2", "name": "乙公司"}],
      "facts": [{"fid": "F001", "date": "2026-10-03", "item": "转出补贴", "content": "原文一", "parties": ["P1"]},
                {"fid": "F002", "date": "", "item": "重复", "content": "原文二", "parties": ["P1"]}],
      "issues": [{"iid": "I1", "title": "焦点", "fact_fids": ["F001", "F002"]}], "claims": [], "relations": []}
ops = [
    {"op": "update_fact", "fid": "F001", "fields": {"date": "2026年10月3日", "evidence_no": "原证2", "parties": ["P1", "P9"]}},
    {"op": "delete_fact", "fid": "F002"},
    {"op": "add_fact", "fields": {"date": "2026-11-16", "item": "递交申请", "content": "原告递交履职申请", "parties": ["P1"], "key": True}},
    {"op": "update_issue", "iid": "I1", "fields": {"title": "补贴对象", "fact_fids": ["F001", "F002", "F003"]}},
    {"op": "delete_fact", "fid": "F999"},
    {"op": "bogus"},
]
applied, skipped, touched = llm.apply_ops(cf, ops)
ok("update_fact 生效并归一日期", cf["facts"][0]["date"] == "2026-10-03" and cf["facts"][0]["evidence_no"] == "原证2", cf["facts"][0])
ok("无效 pid 被剔除", cf["facts"][0]["parties"] == ["P1"], cf["facts"][0]["parties"])
ok("delete_fact 生效并清争点引用", [f["fid"] for f in cf["facts"]] == ["F001", "F003"], [f["fid"] for f in cf["facts"]])
ok("add_fact 自动编号", cf["facts"][1]["fid"] == "F003" and cf["facts"][1]["key"] is True)
ok("update_issue 过滤不存在 fid", cf["issues"][0]["title"] == "补贴对象" and cf["issues"][0]["fact_fids"] == ["F001", "F003"], cf["issues"][0])
ok("无效/未知 op 进 skipped", len(skipped) == 2, skipped)
ok("applied 计数", len(applied) == 4, applied)
ok("quote_ok 被清掉等重新校验", "quote_ok" not in cf["facts"][0])

# ---------- 3. 接口：GET/POST/DELETE /api/cases/{cid}/chat（mock） ----------
r = c.post("/api/auth/register", json={"username": "tutu", "password": "pass1234"})
tok = r.json()["token"]
H = {"Authorization": "Bearer " + tok}
models = c.get("/api/models", headers=H).json()["models"]
cid = c.post("/api/cases", headers=H, json={"title": "对话修订测试", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": "合同", "text": "2025年1月1日，甲方与乙方签订买卖合同，约定货款10万元。"})
r = c.post(f"/api/cases/{cid}/extract", headers=H, json={"model_id": models[0]["id"]})
ok("抽取成功", r.status_code == 200, r.text[:200])
n0 = len(c.get(f"/api/cases/{cid}", headers=H).json()["casefile"]["facts"])
ok("初始有事实", n0 >= 1, n0)

ok("空历史", c.get(f"/api/cases/{cid}/chat", headers=H).json()["messages"] == [])
r = c.post(f"/api/cases/{cid}/chat", headers=H, json={"message": "删掉最后一条", "model_id": models[0]["id"]})
ok("chat 200", r.status_code == 200, r.text[:300])
j = r.json()
ok("chat 返回 reply/applied/casefile", j.get("reply") and j.get("applied") and j.get("casefile"), list(j.keys()))
ok("删掉了一条事实", len(j["casefile"]["facts"]) == n0 - 1, len(j["casefile"]["facts"]))
hist = c.get(f"/api/cases/{cid}/chat", headers=H).json()["messages"]
ok("历史记了 user+assistant", len(hist) == 2 and hist[0]["role"] == "user" and hist[1]["applied"], hist)
ok("落盘后的底稿也变了", len(c.get(f"/api/cases/{cid}", headers=H).json()["casefile"]["facts"]) == n0 - 1)
ok("清空对话", c.delete(f"/api/cases/{cid}/chat", headers=H).json().get("ok") and c.get(f"/api/cases/{cid}/chat", headers=H).json()["messages"] == [])
r = c.post(f"/api/cases/{cid}/chat", headers=H, json={"message": "  ", "model_id": models[0]["id"]})
ok("空消息 400", r.status_code == 400, r.status_code)

print("\nCHAT EDIT ALL OK (%d 项)" % ok_n)
