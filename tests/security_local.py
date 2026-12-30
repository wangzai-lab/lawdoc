#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""解耦与访问控制本地回归（纯 mock，不访问外网）：
1. 默认不带任何外部预置模型，用户不配模型时给出「模型设置」引导
2. 默认关闭外部扫码/SSO 登录（接口返回 400，不去连任何默认域名）
3. 产物下载 / 预览 / 打包严格校验案件属主，未登录 401，他人 404
4. LAWDOC_ALLOW_REGISTER=0 关闭自助注册且不影响老用户登录

跑法：.venv/bin/python tests/security_local.py  → 期望 SECURITY ALL OK
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))

BASE = tempfile.mkdtemp(prefix="lawdoc-security-test-")
os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "1"
for k in ("LAWDOC_MODEL_BASE_URL", "LAWDOC_EASYAI_API", "LAWDOC_EASYAI_MODEL_BASE", "LAWDOC_ALLOW_REGISTER"):
    os.environ.pop(k, None)

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:140] if detail else ""))
    if not cond:
        fails.append(name)


c = TestClient(main.app)

# 1. 健康检查与默认模型表
h = c.get("/health").json()
ok("health 默认 easyai_login=False", h.get("easyai_login") is False, h)

ra = c.post("/api/auth/register", json={"username": "alice", "password": "pass1234"})
rb = c.post("/api/auth/register", json={"username": "bob", "password": "pass1234"})
ok("alice/bob 注册成功", ra.status_code == 200 and rb.status_code == 200, rb.text[:100])
ta, tb = ra.json()["token"], rb.json()["token"]
Ha, Hb = {"Authorization": "Bearer " + ta}, {"Authorization": "Bearer " + tb}

mres = c.get("/api/models", headers=Ha).json()
ok("默认不预置任何外部模型（models 为空）", mres.get("models") == [], mres.get("models"))
ok("未配置时 byok 为空", mres.get("byok") is None, mres.get("byok"))

# 2. 外部登录默认关闭
wq = c.post("/api/auth/wechat/qr")
ok("未配置外部网关时微信二维码接口 400", wq.status_code == 400 and "账号密码" in wq.text, wq.status_code)
ss = c.post("/api/auth/sso", json={"easyai_token": "fake.token.value"})
ok("未配置外部网关时 SSO 接口 400", ss.status_code == 400 and "账号密码" in ss.text, ss.status_code)

# 3. 不配模型直接抽取 → 明确引导去模型设置
cid = c.post("/api/cases", headers=Ha, json={"title": "隔离测试案", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "合同", "text": "2025年1月1日甲公司向乙公司采购设备，价款10万元，约定3月1日前交付。"})
ex0 = c.post(f"/api/cases/{cid}/extract", headers=Ha, json={})
ok("未配模型时抽取返回 400 并引导「模型设置」", ex0.status_code == 400 and "模型设置" in ex0.text, ex0.text[:140])

# 4. 自己设置 BYOK 后抽取成功且不扣算力
sb = c.put("/api/settings/ai", headers=Ha, json={"llm_base_url": "http://127.0.0.1:9/v1", "llm_api_key": "sk-own-key-123456", "llm_model": "my-own-model"})
ok("用户保存自己的 BYOK 成功", sb.status_code == 200 and sb.json()["llm"]["ready"], sb.text[:120])
u0 = c.get("/api/me", headers=Ha).json()["user"]["credits"]
ex1 = c.post(f"/api/cases/{cid}/extract", headers=Ha, json={"model_id": "byok"})
ok("BYOK 抽取成功且 billed=byok", ex1.status_code == 200 and ex1.json().get("billed") == "byok", ex1.text[:160])
u1 = c.get("/api/me", headers=Ha).json()["user"]["credits"]
ok("BYOK 不扣站内算力", u0 == u1, f"{u0} -> {u1}")

# 5. 产物下载/预览/打包属主隔离
bdir = os.path.join(main._case_dir(cid), "build", "b1")
os.makedirs(bdir, exist_ok=True)
with open(os.path.join(bdir, "成果.txt"), "w", encoding="utf-8") as f:
    f.write("测试产物内容-机密")
with open(os.path.join(bdir, "看板.html"), "w", encoding="utf-8") as f:
    f.write("<html><body><h1>看板测试</h1></body></html>")

url_dl = f"/api/cases/{cid}/download/b1/%E6%88%90%E6%9E%9C.txt"
url_pv = f"/api/cases/{cid}/preview/b1/%E7%9C%8B%E6%9D%BF.html"
url_all = f"/api/cases/{cid}/download_all/b1"

ok("未登录下载返回 401/403", c.get(url_dl).status_code in (401, 403), c.get(url_dl).status_code)
ok("属主下载 200 且内容一致", c.get(url_dl, headers=Ha).status_code == 200 and c.get(url_dl, headers=Ha).text == "测试产物内容-机密")
ok("他人下载 404（不暴露案件存在）", c.get(url_dl, headers=Hb).status_code == 404, c.get(url_dl, headers=Hb).status_code)
ok("属主预览 200", c.get(url_pv + f"?token={ta}").status_code == 200, c.get(url_pv + f"?token={ta}").status_code)
ok("他人预览 404", c.get(url_pv + f"?token={tb}").status_code == 404, c.get(url_pv + f"?token={tb}").status_code)
ok("属主打包下载 200", c.get(url_all, headers=Ha).status_code == 200, c.get(url_all, headers=Ha).status_code)
ok("他人打包下载 404", c.get(url_all, headers=Hb).status_code == 404, c.get(url_all, headers=Hb).status_code)
# 直接跨案操作也不允许
cid_b = c.post("/api/cases", headers=Hb, json={"title": "bob 的案件", "domain": "civil"}).json()["id"]
ok("bob 改 alice 案件信息被拒（404）", c.put(f"/api/cases/{cid}/casefile", headers=Hb, json={"casefile": {}}).status_code in (403, 404, 405))

# 6. 关闭自助注册
os.environ["LAWDOC_ALLOW_REGISTER"] = "0"
r_closed = c.post("/api/auth/register", json={"username": "stranger", "password": "pass1234"})
ok("LAWDOC_ALLOW_REGISTER=0 时注册被拒 403", r_closed.status_code == 403, r_closed.status_code)
r_login_old = c.post("/api/auth/login", json={"username": "alice", "password": "pass1234"})
ok("关闭注册不影响老用户登录", r_login_old.status_code == 200 and r_login_old.json().get("token"))
os.environ["LAWDOC_ALLOW_REGISTER"] = "1"

# 5b. 用户上传体验守卫：xlsx 可读、老/二进制格式明确拒绝不塞乱码、HTML 保留换行、Docker 宿主机网关开关
import io as _io
from openpyxl import Workbook as _WB
_wb = _WB(); _ws = _wb.active; _ws.title = "流水"
_ws.append(["日期", "付款人", "金额"]); _ws.append(["2026-03-01", "张承业", 50000.0])
_ws2 = _wb.create_sheet("备注"); _ws2.append(["用途：货款保证金"])
_buf = _io.BytesIO(); _wb.save(_buf)
rx = c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "流水表"}, files={"file": ("流水.xlsx", _buf.getvalue())})
ok("xlsx 上传返回 200 且不算 OCR 页数", rx.status_code == 200 and not (rx.json().get("ocr_pages") or 0), rx.status_code)
if rx.status_code == 200:
    xid = rx.json()["id"]
    xtxt = c.get(f"/api/cases/{cid}/materials/{xid}", headers=Ha).json().get("text", "")
    ok("xlsx 解析出真实表格文字与数值（非二进制乱码）", "张承业" in xtxt and "50000" in xtxt and "用途：货款保证金" in xtxt and "PK" not in xtxt[:10], xtxt[:80])
rx_zip = c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "压缩包"}, files={"file": ("证据.zip", b"PK\x03\x04\xff\xfe")})
ok("zip 等不支持格式返回 400 明确提示（不静默存乱码）", rx_zip.status_code == 400 and "暂不支持" in rx_zip.text, f"{rx_zip.status_code} {rx_zip.text[:80]}")
rx_xls = c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "老表格"}, files={"file": ("老表.xls", b"\xd0\xcf\x11\xe0")})
ok("老版 .xls 给出转换格式提示", rx_xls.status_code == 400 and ".xlsx" in rx_xls.text, rx_xls.status_code)
rhtml = c.post(f"/api/cases/{cid}/materials", headers=Ha, data={"name": "网页材料"}, files={"file": ("催款函.html", "<html><style>p{color:red}</style><body><p>第一段</p><p>第二段</p></body></html>".encode("utf-8"))})
ok("HTML 上传剥标签且保留段落换行", rhtml.status_code == 200, rhtml.status_code)
if rhtml.status_code == 200:
    htxt = c.get(f"/api/cases/{cid}/materials/{rhtml.json()['id']}", headers=Ha).json().get("text", "")
    ok("HTML 正文无标签样式残留且分段", htxt == "第一段\n第二段", repr(htxt))

# host.docker.internal 仅在显式开启 ALLOW_LOCAL 时允许
import usercfg as _uc
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "0"
r_h1 = c.put("/api/settings/ai", headers=Ha, json={"llm_base_url": "http://host.docker.internal:11434/v1", "llm_model": "qwen"})
ok("未开 ALLOW_LOCAL 时拦截 host.docker.internal", r_h1.status_code == 400 and "LAWDOC_MODEL_ALLOW_LOCAL" in r_h1.text, r_h1.status_code)
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "1"
r_h2 = c.put("/api/settings/ai", headers=Ha, json={"llm_base_url": "http://host.docker.internal:11434/v1", "llm_model": "qwen"})
ok("开启 ALLOW_LOCAL 后允许 host.docker.internal（供 Docker 连宿主机 Ollama）", r_h2.status_code == 200, r_h2.status_code)
os.environ["LAWDOC_MODEL_ALLOW_LOCAL"] = "0"
# 清理该测试产生的 BYOK 配置，避免影响后续用例（此处已是最后一个用例组）

print("\n" + ("SECURITY ALL OK" if not fails else f"FAILED {len(fails)}: {fails}"))
sys.exit(1 if fails else 0)
