#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BYOK（用户自带大模型 / 向量接口）本地测试：
- key 脱敏与保存（传掩码不改 key）
- SSRF 拦截（云元数据 169.254.x、本机 127.0.0.1、userinfo、非 http 协议）
- 模型优先级：BYOK > EasyAI 登录态；BYOK 不扣平台算力；模型下拉出现「我的大模型」
- 远程 embed：配置后自动重建该用户全部案件向量、tag 隔离不混算、切回本地恢复

用法：.venv314/bin/python tests/byok_local.py   → 期望 BYOK ALL OK
"""
import base64
import tempfile
import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))
BASE = tempfile.mkdtemp(prefix="lawdoc-byok-test-")
os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ.pop("LAWDOC_MODEL_ALLOW_LOCAL", None)
os.environ["LAWDOC_MODEL_ALLOW_PRIVATE"] = "1"
shutil.rmtree(BASE, ignore_errors=True)

import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:160] if detail else ""))
    if not cond:
        fails.append(name)


# ---------- mock 上游服务（记录收到的请求） ----------
SEEN = []
MODEL_TOGGLES = {"dim": 64}


class MockAI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        ln = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(ln).decode() or "{}")
        SEEN.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        if self.path.endswith("/chat/completions"):
            self._send({"model": body.get("model"), "choices": [{"message": {"content": "正常"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
        elif self.path.endswith("/embeddings"):
            texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
            dim = int(body.get("dimensions") or MODEL_TOGGLES["dim"])
            # 不同文本给可区分但稳定的向量：用文本哈希
            import hashlib
            data = []
            for i, t in enumerate(texts):
                seed = int(hashlib.sha256(str(t).encode()).hexdigest()[:8], 16) % 10007
                rng = np.random.RandomState(seed)
                v = rng.randn(dim).astype(float).tolist()
                data.append({"index": i, "embedding": v, "object": "embedding"})
            # 模拟上游返回乱序以验证客户端按 index 排序
            data = list(reversed(data))
            self._send({"object": "list", "data": data, "model": body.get("model"),
                        "usage": {"prompt_tokens": 10, "total_tokens": 10}})
        else:
            self._send({"error": "not found"}, 404)


srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAI)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
LOCAL_LLM = f"http://127.0.0.1:{PORT}/v1"

import embed  # noqa: E402
import main  # noqa: E402
import usercfg  # noqa: E402

client = TestClient(main.app)

# ---------- 1. SSRF 与 key 脱敏单元测试 ----------
for bad, why in [
    ("http://169.254.169.254/latest/meta-data/", "云元数据"),
    ("http://127.0.0.1:11434/v1", "本机回环"),
    ("http://localhost:8080/v1", "localhost"),
    ("http://user:pass@api.example.com/v1", "userinfo"),
    ("file:///etc/passwd", "非 http"),
    ("http://0.0.0.0:8080/v1", "unspecified"),
]:
    try:
        usercfg.check_base_url(bad)
        ok(f"SSRF 拦截 {why}", False, "居然通过了")
    except usercfg.ConfigError:
        ok(f"SSRF 拦截 {why}", True)

ok("内网私有地址默认放行", usercfg.check_base_url("http://192.168.1.10:8000") == "http://192.168.1.10:8000/v1")
ok("base_url 规范化补 /v1", usercfg.check_base_url("https://api.deepseek.com") == "https://api.deepseek.com/v1")
ok("base_url 剥掉 /chat/completions", usercfg.check_base_url("https://api.deepseek.com/v1/chat/completions") == "https://api.deepseek.com/v1")
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "1"
ok("开 LAWDOC_MODEL_ALLOW_LOCAL 后允许 127.0.0.1", usercfg.check_base_url(LOCAL_LLM).startswith("http://127.0.0.1:"))
os.environ.pop("LAWDOC_MODEL_ALLOW_LOCAL")

# ---------- 2. 注册两个用户 ----------
r1 = client.post("/api/auth/register", json={"username": "u_admin", "password": "pw123456"})
r2 = client.post("/api/auth/register", json={"username": "u_byok", "password": "pw123456"})
ok("注册成功", r1.status_code == 200 and r2.status_code == 200, r2.text[:100])
ta = r1.json()["token"]
tb = r2.json()["token"]
H_B = {"Authorization": "Bearer " + tb}
UID_B = r2.json()["user"]["id"]
H_A = {"Authorization": "Bearer " + ta}

# 给 B 塞一个「未过期」的 EasyAI 登录 token，验证 BYOK 优先级高于 EasyAI 登录态
exp = int(time.time()) + 3600
fake_jwt = "h." + base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=") + ".s"
import db  # noqa: E402
db.connect().execute("UPDATE tokens SET easyai_token=? WHERE token=?", (fake_jwt, tb))
db.connect().commit()

# ---------- 3. 未配 BYOK 时的模型列表与设置 ----------
d = client.get("/api/models", headers=H_B).json()
ok("未配置时模型下拉无 BYOK 项", d.get("byok") is None)
r = client.get("/api/settings/ai", headers=H_B)
ok("GET 设置接口可用", r.status_code == 200 and r.json()["embed"]["mode"] == "local", r.text[:120])

# ---------- 4. SSRF：通过 API 保存危险 base_url 被拒绝 ----------
r = client.put("/api/settings/ai", json={"llm_base_url": "http://169.254.169.254/v1", "llm_model": "x"}, headers=H_B)
ok("API 拒绝保存云元数据地址", r.status_code == 400, r.text[:120])

# ---------- 5. 保存 BYOK（须开 ALLOW_LOCAL 才能指向本地 mock） ----------
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "1"
secret = "sk-secret-abcdef123456"
r = client.put("/api/settings/ai", json={"llm_base_url": LOCAL_LLM, "llm_api_key": secret, "llm_model": "my-deepseek"}, headers=H_B)
ok("保存 BYOK 成功", r.status_code == 200 and r.json()["llm"]["ready"], r.text[:200])
raw = r.text + client.get("/api/settings/ai", headers=H_B).text
ok("接口不泄露明文 key", secret not in raw)
ok("返回掩码 key", r.json()["llm"]["api_key_masked"] == "sk-s***3456", r.json()["llm"]["api_key_masked"])
r = client.get("/api/models", headers=H_B).json()
ok("模型列表出现 BYOK 项", r.get("byok") and r["byok"]["id"] == "byok", r.get("byok"))

# 传掩码值不改 key
masked = usercfg.public_view(UID_B)["llm"]["api_key_masked"]
r = client.put("/api/settings/ai", json={"llm_api_key": masked}, headers=H_B)
ok("传掩码不改 key", usercfg.row(UID_B)["llm_api_key"] == secret, usercfg.row(UID_B)["llm_api_key"])

# ---------- 6. 测试连接（真实 HTTP 打到 mock 上游） ----------
SEEN.clear()
r = client.post("/api/settings/ai/test", json={"kind": "llm"}, headers=H_B)
ok("测试连接成功", r.status_code == 200 and r.json().get("ok") and r.json().get("reply") == "正常", r.text[:200])
ok("测试连接带上了用户 key 与 model", SEEN and SEEN[-1]["auth"] == "Bearer " + secret and SEEN[-1]["body"]["model"] == "my-deepseek",
   SEEN[-1] if SEEN else None)
# 用未保存的临时地址测试
r = client.post("/api/settings/ai/test", json={"kind": "llm", "overrides": {"llm_base_url": "http://169.254.169.254/v1", "llm_model": "x"}}, headers=H_B)
ok("测试连接也拦 SSRF", r.status_code == 400, str(r.status_code))

# ---------- 7. 抽取走 BYOK 且不扣算力（即使绑了 EasyAI 登录态） ----------
rc = client.post("/api/cases", json={"title": "BYOK测试案", "domain": "civil"}, headers=H_B)
ok("建案成功", rc.status_code == 200, rc.text[:120])
cid = rc.json()["id"]
cr = client.post(f"/api/cases/{cid}/materials", data={"name": "合同", "text": "原告张三与被告李四于2025年1月1日签订买卖合同，约定货款10000元。"}, headers=H_B)
ok("上传材料成功", cr.status_code == 200, cr.text[:200])
u_before = db.connect().execute("SELECT credits FROM users WHERE id=?", (UID_B,)).fetchone()["credits"]
r = client.post(f"/api/cases/{cid}/extract", json={"model_id": "byok"}, headers=H_B)
ok("BYOK 抽取成功且 billed=byok", r.status_code == 200 and r.json().get("billed") == "byok", r.text[:250])
u_after = db.connect().execute("SELECT credits FROM users WHERE id=?", (UID_B,)).fetchone()["credits"]
ok("BYOK 不扣平台算力", u_before == u_after, f"{u_before} -> {u_after}")

# 对比：显式选系统模型走 EasyAI 路径（本地 mock 下为 mock，仅核对 billed 判定逻辑）
_urow = main.con.execute("SELECT u.*, t.easyai_token AS easyai_token FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token=?", (tb,)).fetchone()
m, base, key, billed, upm = main._resolve_llm(dict(_urow), {"model_id": "byok"})
ok("有 EasyAI token 时选 BYOK 仍走用户 key", billed == "byok" and key == secret and base.startswith(f"http://127.0.0.1:{PORT}"), (billed, base))

# ---------- 8. 远程向量：自动重建 + tag 隔离 ----------
st0 = client.get(f"/api/cases/{cid}/vectors", headers=H_B).json()
ok("初始是本地向量 tag", st0["tag"].startswith("local:") and st0["dim"] == 512, st0)

r = client.put("/api/settings/ai", json={"embed_mode": "remote", "embed_base_url": LOCAL_LLM,
                                        "embed_api_key": "ek-test-999", "embed_model": "wemm-mock", "embed_dim": 64},
              headers=H_B)
ok("切换远程向量触发自动重建", r.status_code == 200 and r.json().get("rebuild_started") is True, r.text[:200])
for _ in range(60):
    rb = client.get("/api/settings/ai", headers=H_B).json().get("rebuild")
    if rb and not rb.get("running"):
        break
    time.sleep(0.3)
ok("自动重建完成且无失败", rb and not rb.get("running") and not rb["errors"] and rb["done"] == rb["total"], rb)

st1 = client.get(f"/api/cases/{cid}/vectors", headers=H_B).json()
ok("重建后是当前远程 tag 且维度 64", st1["tag"].startswith("remote:") and st1["fact"] >= 1 and st1["dim"] == 64, st1)
emb_reqs = [s for s in SEEN if s["path"].endswith("/embeddings")]
ok("向量请求带用户向量 key 与模型", emb_reqs and any(x["auth"] == "Bearer ek-test-999" and x["body"]["model"] == "wemm-mock" for x in emb_reqs))
ok("向量请求按 dimensions=64 请求", all(x["body"].get("dimensions") == 64 for x in emb_reqs))

iss = client.get(f"/api/cases/{cid}/vectors/issue/I1", headers=H_B).json()
ok("远程向量下争点候选正常返回", isinstance(iss.get("candidates"), list) and len(iss["candidates"]) >= 1, str(iss)[:200])

# 切回本地 → tag 再变、自动重建，且和本地向量空间不同
r = client.put("/api/settings/ai", json={"embed_mode": "local"}, headers=H_B)
ok("切回本地也触发重建", r.status_code == 200 and r.json().get("rebuild_started") is True)
for _ in range(60):
    rb = client.get("/api/settings/ai", headers=H_B).json().get("rebuild")
    if rb and not rb.get("running"):
        break
    time.sleep(0.3)
st2 = client.get(f"/api/cases/{cid}/vectors", headers=H_B).json()
ok("切回后恢复本地 tag / 512 维", st2["tag"] == st0["tag"] and st2["dim"] == 512 and st2["fact"] >= 1, st2)
ok("不同 tag 的向量分开存储没串", embed.tag_for({"mode": "remote", "base_url": LOCAL_LLM, "model": "wemm-mock", "dim": 64}) != embed.tag_for(None))

# 用户 A 没配置，仍用本地向量（互不影响）
ok("其他用户配置互不影响", usercfg.embed_cfg(r1.json()["user"]["id"]) == {"mode": "local"})

print("\nBYOK ALL OK" if not fails else f"FAILED: {fails}")
srv.shutdown()
sys.exit(1 if fails else 0)
