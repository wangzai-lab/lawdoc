#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地（mock LLM）补测：注册/登录/本地算力充值/角色/新增模型/抽取计费/超出算力 402"""
import os
import tempfile, sys, shutil, json
base = tempfile.mkdtemp(prefix="lawdoc-lawdoc-local-auth-")
shutil.rmtree(base, ignore_errors=True)
os.environ["LAWDOC_STUDIO_DATA"] = base
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "studio"))
from fastapi.testclient import TestClient
import main

c = TestClient(main.app)
res = []
def ok(n, cond, d=""):
    res.append((n, bool(cond)))
    print(("PASS " if cond else "FAIL ") + n, str(d)[:120])

# 注册（第一个用户默认 admin？看 db 初始化）
r = c.post("/api/auth/register", json={"username": "alice", "password": "pw123456"})
ok("注册 alice", r.status_code == 200 and r.json().get("token"), r.status_code)
ta = r.json()["token"]; Ha = {"Authorization": "Bearer " + ta}
ok("注册默认算力 200", r.json().get("user", {}).get("credits", 0) == 200, r.json().get("user"))
r = c.post("/api/auth/register", json={"username": "alice", "password": "pw123456"})
ok("重复用户被拒", r.status_code == 400, r.text[:80])
r = c.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
ok("错误密码 401", r.status_code == 401, r.status_code)
r = c.post("/api/auth/login", json={"username": "alice", "password": "pw123456"})
ok("登录", r.status_code == 200 and r.json().get("token"), r.status_code)
tb = r.json()["token"]
ok("两次登录 token 不同", tb != ta)

r = c.get("/api/models", headers=Ha); ok("模型表（mock 库有初始模型）", r.status_code == 200 and len(r.json()["models"]) >= 1, len(r.json().get("models", [])))

# 本地抽取计费
cid = c.post("/api/cases", headers=Ha, json={"title": "本地计费测试", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "m", "text": "2025年3月1日甲公司与乙公司签订合同，货款10万元。2025年4月1日乙公司未交货。"})
r = c.post(f"/api/cases/{cid}/extract", headers=Ha, json={"model_id": 1})
j = r.json(); ok("本地抽取扣算力", r.status_code == 200 and j.get("billed") == "local" and j.get("credits", 0) > 0, j)
cr = c.get("/api/credits", headers=Ha).json()
ok("算力流水记录", cr["credits"] < 200 and any("抽取" in x["reason"] for x in cr["ledger"]), {"credits": cr["credits"], "n": len(cr["ledger"])})

# 管理员给 alice 充值（alice 需要是 admin；若首个用户不是 admin，用 main 里的用户检查）
me = c.get("/api/me", headers=Ha).json()["user"]
ok("用户角色字段存在", me.get("role") in ("admin", "user"), me)
r = c.post("/api/credits/topup", headers=Ha, json={"amount": 50, "username": "alice"})
if me["role"] == "admin":
    ok("管理员给 alice +50", r.status_code == 200 and r.json().get("credits", 0) > cr["credits"], r.text[:100])
    r2 = c.post("/api/admin/set_role", headers=Ha, json={"role": "user", "username": "alice"})
    ok("set_role", r2.status_code == 200, r2.text[:80])
    r3 = c.post("/api/credits/topup", headers=Ha, json={"amount": 1, "username": "alice"})
    ok("非管理员充值 403", r3.status_code == 403, r3.status_code)
else:
    ok("普通用户充值他人 403（预期）", r.status_code == 403, r.text[:80])

# 算力耗尽 → 402
main.con.execute("UPDATE users SET credits=0.01 WHERE username='alice'"); main.con.commit()
r = c.post(f"/api/cases/{cid}/analyze", headers=Ha, json={"model_id": 1})
ok("算力不足 402", r.status_code == 402, r.text[:120])

print("\n共 %d 项，通过 %d" % (len(res), sum(1 for _, x in res if x)))
sys.exit(0 if all(x for _, x in res) else 1)
