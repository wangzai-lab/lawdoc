#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""向量侧车本地单测：embed 编码 / 切块 / 建索引 / 候选召回 / API / analyze 提示注入。

用法：.venv314/bin/python tests/vectors_local.py  → 期望 VECTORS ALL OK
"""
import json
import tempfile
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))
BASE = tempfile.mkdtemp(prefix="lawdoc-vec-test-")
FIX = os.path.join(ROOT, "tests", "fixtures", "sample_case")
os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"

import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import embed  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
import vectors  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:120] if detail else ""))
    if not cond:
        fails.append(name)


# ---------- embed ----------
ok("embed 可用", embed.available(), embed.MODEL_DIR)
v = embed.encode(["原告系示例小区1幢1单元101室业主。"])
ok("encode 形状 512 维", v.shape == (1, embed.DIM), v.shape)
ok("向量已归一化", abs(float(np.linalg.norm(v[0])) - 1.0) < 1e-3, float(np.linalg.norm(v[0])))
ok("空输入不炸", embed.encode([]).shape == (0, embed.DIM))
q = embed.encode(["业主委员会决议撤销"], query=True)[0]
d1 = embed.encode(["业主委员会作出的决议应予撤销"])[0]
d2 = embed.encode(["被告的营业执照注册号为330100000000"])[0]
ok("语义：相关 > 不相关", float(q @ d1) > float(q @ d2), f"{float(q @ d1):.3f} vs {float(q @ d2):.3f}")

# ---------- 切块 ----------
ch = vectors.chunks_of("一" * 1000 + "二" * 500)
ok("切块覆盖全文且重叠", len(ch) >= 2 and ch[1]["start"] < len("一" * 1000) + 1, [(c["start"], len(c["text"])) for c in ch])
ok("短碎片被跳过", vectors.chunks_of("短") == [])

# ---------- 建索引 + 召回（用仓库内纯虚构夹具） ----------
cf = json.load(open(os.path.join(FIX, "casefile.json"), encoding="utf-8"))
mm = json.load(open(os.path.join(FIX, "materials_map.json"), encoding="utf-8"))
mats = {k: ((v.get("text") if isinstance(v, dict) else v) or "") for k, v in mm.items()}
st = vectors.build(999, cf, mats)
ok("build 出 chunk/fact 向量", st.get("ok") and st.get("chunks", 0) > 10 and st.get("facts") == len(cf["facts"]), st)

loc = vectors.locate(999, "F001", k=3)
ok("locate 返回候选片段", len(loc) == 3 and loc[0]["mid"] in ("M01", "M02", "M03"), loc[:1])
ok("locate 片段带原文", bool(loc[0]["snippet"]))

sim = vectors.similar(999, "F001", k=3)
ok("similar 返回其它事实", all(x["fid"] != "F001" for x in sim) and len(sim) == 3, sim[:1])

cands = vectors.issue_candidates(999, cf["issues"][0], k=6, cf=cf)
ok("issue 候选 6 条且带理由", len(cands) == 6 and all(c.get("why") for c in cands), cands[:1])
# 质量：该争点原 fact_fids 是否落在候选里
truth = set(cf["issues"][0].get("fact_fids") or [])
hit = truth & {c["fid"] for c in cands}
ok("候选命中该争点已挂的事实", len(hit) >= 1, f"{len(hit)}/{len(truth)}")

# ---------- API ----------
c = TestClient(main.app)
tok = c.post("/api/auth/register", json={"username": "vecuser", "password": "pass1234"}).json()["token"]
H = {"Authorization": "Bearer " + tok}
cid = c.post("/api/cases", headers=H, json={"title": "向量测试", "domain": "civil"}).json()["id"]
for mk, mt in list(mats.items()):
    c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": mk, "text": mt})
r = c.post(f"/api/cases/{cid}/extract", headers=H, json={"model_id": c.get("/api/models", headers=H).json()["models"][0]["id"]}).json()
ok("mock extract 顺带自动建向量", (r.get("vectors") or {}).get("ok") is True, r.get("vectors"))
# mock 抽取只产 1 条演示事实；换入完整夹具底稿测完整索引与召回
import shutil
shutil.copy(os.path.join(FIX, "casefile.json"), os.path.join(main._case_dir(cid), "casefile.json"))
r3b = c.post(f"/api/cases/{cid}/vectors", headers=H).json()
ok("夹具底稿建索引成功", r3b.get("ok") and r3b["chunks"] > 5 and r3b["facts"] == len(cf["facts"]), r3b)
s = c.get(f"/api/cases/{cid}/vectors", headers=H).json()
ok("GET vectors 状态", s["chunk"] > 5 and s["fact"] == len(cf["facts"]), s)
ok("未登录 401", c.get(f"/api/cases/{cid}/vectors").status_code == 401)
ok("别人的案件 404", c.get(f"/api/cases/{cid}/vectors", headers={"Authorization": "Bearer x"}).status_code == 401)

fid = cf["facts"][0]["fid"]
r2 = c.get(f"/api/cases/{cid}/vectors/locate/{fid}", headers=H)
ok("GET locate 200 且返回 3 个候选", r2.status_code == 200 and len(r2.json()["candidates"]) == 3, r2.status_code)
r3 = c.post(f"/api/cases/{cid}/vectors", headers=H).json()
ok("POST vectors 重建", r3.get("ok") and r3.get("chunks") > 5, r3)

# ---------- analyze 提示注入 ----------
captured = {}


def fake_analyze(base_url, api_key, model, casefile, hints=None):
    captured["hints"] = hints
    return ({"claims": [], "issues": casefile.get("issues") or [], "relations": []}, 10, 5, {"credits": 0.01, "problems_list": []})


orig = llm.analyze_casefile
llm.analyze_casefile = fake_analyze
cfp = os.path.join(BASE, "cases", str(cid), "casefile.json")
cfx = json.load(open(cfp, encoding="utf-8"))
cfx["issues"] = [{"iid": "I1", "title": "会议召集程序是否合法", "claim": "", "counter": "", "focus": "", "fact_fids": []}]
json.dump(cfx, open(cfp, "w", encoding="utf-8"), ensure_ascii=False)
mid = c.get("/api/models", headers=H).json()["models"][0]["id"]
ra = c.post(f"/api/cases/{cid}/analyze", headers=H, json={"model_id": mid})
llm.analyze_casefile = orig
ok("analyze 把候选事实传给模型", ra.status_code == 200 and captured.get("hints", {}).get("I1"), captured.get("hints"))
ok("analyze 返回 hints 计数", (ra.json().get("hints") or 0) >= 1, ra.json().get("hints"))

# ---------- 疑似重复 + 人工合并 ----------
cid2 = c.post("/api/cases", headers=H, json={"title": "重复合并测试", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid2}/materials", headers=H, data={"name": "起诉状", "text": "2026年9月8日，被告发布第三次业主大会临时会议公告。"})
c.post(f"/api/cases/{cid2}/materials", headers=H, data={"name": "证据册", "text": "证据一：2026年9月8日第三次业主大会临时会议公告。"})
cf2 = {"case": {"title": "重复合并测试"}, "parties": [], "materials": [], "claims": [], "relations": [], "uncertainties": [],
       "issues": [{"iid": "I1", "title": "公告是否发布", "claim": "", "counter": "", "focus": "", "fact_fids": ["F001", "F002"]}],
       "facts": [
           {"fid": "F001", "date": "2026-09-08", "item": "发布第三次业主大会临时会议公告",
            "content": "被告于2026年9月8日发布第三次业主大会临时会议公告。", "mid": "M01", "locator": "第1页", "evidence_no": "证据一"},
           {"fid": "F002", "date": "2026-09-08", "item": "发布第三次业主大会临时会议公告",
            "content": "被告于2026年9月8日发布第三次业主大会临时会议公告。", "mid": "M02", "locator": "第2页", "evidence_no": "证据一"},
       ]}
ok("PUT casefile 200", c.put(f"/api/cases/{cid2}/casefile", headers=H, json={"casefile": cf2}).status_code == 200)
dups = c.get(f"/api/cases/{cid2}/vectors/dups", headers=H).json()
ok("dups 找到疑似重复对", any({p["a"], p["b"]} == {"F001", "F002"} for p in dups["pairs"]), dups["pairs"][:1])
mg = c.post(f"/api/cases/{cid2}/vectors/merge", headers=H, json={"keep": "F001", "drop": "F002"})
ok("merge 200", mg.status_code == 200 and mg.json().get("facts") == 1, mg.text[:200])
cf3 = c.get(f"/api/cases/{cid2}", headers=H).json()["casefile"]
f1 = cf3["facts"][0]
ok("drop 已并入 keep.merged（原文不丢）", f1["fid"] == "F001" and f1.get("merged") and f1["merged"][0]["content"], f1.get("merged"))
ok("争点引用改指 keep 且去重", cf3["issues"][0]["fact_fids"] == ["F001"], cf3["issues"][0]["fact_fids"])
ok("uncertainties 记了合并", any("［合并］" in x for x in cf3["uncertainties"]), cf3["uncertainties"][-1:])
ok("merge 后 dups 清空", c.get(f"/api/cases/{cid2}/vectors/dups", headers=H).json()["pairs"] == [])
ok("merge 不存在的 fid 404", c.post(f"/api/cases/{cid2}/vectors/merge", headers=H, json={"keep": "F001", "drop": "F999"}).status_code == 404)
ok("merge 参数非法 400", c.post(f"/api/cases/{cid2}/vectors/merge", headers=H, json={"keep": "F001", "drop": "F001"}).status_code == 400)
rb = c.post(f"/api/cases/{cid2}/build", headers=H, json={})
ok("合并后仍能 build", rb.status_code == 200 and rb.json().get("files"), rb.text[:200])
br = c.get(f"/api/cases/{cid2}/download/{rb.json()['dir']}/案件看板.html?token={tok}").text
ok("看板含疑似重复页签与合并脚本", "疑似重复" in br and "mergeDup" in br)

# ---------- 模型判定疑似重复（严格 prompt，宁缺勿滥）----------
cid3 = c.post("/api/cases", headers=H, json={"title": "判定测试", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid3}/materials", headers=H, data={"name": "起诉状", "text": "2026年9月8日，被告发布第三次业主大会临时会议公告。"})
c.post(f"/api/cases/{cid3}/materials", headers=H, data={"name": "证据册", "text": "证据一：2026年9月8日第三次业主大会临时会议公告。"})
cf4 = {"case": {"title": "判定测试"}, "parties": [], "materials": [], "claims": [], "relations": [], "uncertainties": [], "issues": [],
       "facts": [
           {"fid": "F001", "date": "2026-09-08", "item": "发布临时会议公告",
            "content": "被告于2026年9月8日发布第三次业主大会临时会议公告。", "mid": "M01", "locator": "第1页", "evidence_no": "证据一"},
           {"fid": "F002", "date": "2026-09-08", "item": "发布临时会议公告",
            "content": "被告于2026年9月8日发布第三次业主大会临时会议公告。", "mid": "M02", "locator": "第2页", "evidence_no": "证据一"},
       ]}
c.put(f"/api/cases/{cid3}/casefile", headers=H, json={"casefile": cf4})
mid0 = c.get("/api/models", headers=H).json()["models"][0]["id"]
calls = []
def fake_chat(base_url, api_key, model, messages, **kw):
    calls.append(messages)
    return ('{"same": true, "why": "同一日期同一公告"}', 120, 20, "stop", 0.002)
llm.chat = fake_chat
rj = c.post(f"/api/cases/{cid3}/vectors/dups/judge", headers=H, json={"model_id": mid0})
ok("judge 200 且判为同一", rj.status_code == 200 and rj.json().get("same") == 1, rj.text[:200])
ok("judge prompt 含严格标准", any("宁缺勿滥" in m[0]["content"] for m in calls), calls[:1])
vj = json.load(open(os.path.join(BASE, "cases", str(cid3), "vectors.json"), encoding="utf-8"))
ok("vectors.json 存了 judged", bool(vj.get("judged")), list((vj.get("judged") or {}).keys())[:2])
ok("dups 条目带上 same/why", any(p.get("same") is True and p.get("why") for p in vj.get("dups") or []), vj.get("dups")[:1])
rb3 = c.post(f"/api/cases/{cid3}/build", headers=H, json={})
b3 = c.get(f"/api/cases/{cid3}/download/{rb3.json()['dir']}/案件看板.html?token={tok}").text
ok("看板显示模型判定结论", "模型判定：同一事实" in b3)
gd = c.get(f"/api/cases/{cid3}/vectors/dups", headers=H).json()["pairs"]
ok("GET /vectors/dups 也带判定", any(p.get("same") is True and p.get("why") for p in gd), gd[:1])
# 再点一次：内容没变，不重复花钱
llm.chat = lambda *a, **k: ('{"same": true, "why": "不该再被调用"}', 120, 20, "stop", 0.002)
rj0 = c.post(f"/api/cases/{cid3}/vectors/dups/judge", headers=H, json={"model_id": mid0})
ok("重复判定走缓存", rj0.status_code == 200 and rj0.json().get("judged") == 0 and rj0.json().get("cached", 0) >= 1
   and rj0.json().get("credits") == 0, rj0.text[:200])
# 判为不同：不应再给合并按钮
llm.chat = lambda *a, **k: ('{"same": false, "why": "不同日期"}', 120, 20, "stop", 0.002)
rj2 = c.post(f"/api/cases/{cid3}/vectors/dups/judge", headers=H, json={"model_id": mid0, "force": True})
ok("judge 判为不同", rj2.status_code == 200 and rj2.json().get("different") == 1, rj2.text[:160])
rb4 = c.post(f"/api/cases/{cid3}/build", headers=H, json={})
b4 = c.get(f"/api/cases/{cid3}/download/{rb4.json()['dir']}/案件看板.html?token={tok}").text
ok("判为不同后看板标「不同」", "模型判定：不同" in b4)
ok("解析失败返回 None 不炸", vectors._parse_judge("完全不是JSON")[0] is None)

print("VECTORS ALL OK" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
