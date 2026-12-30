#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产物预览（/api/cases/{cid}/preview/...）本地单测：docx/xlsx/pptx/svg/png/html/json 各类型。

用法：.venv314/bin/python tests/preview_local.py  → 期望 PREVIEW ALL OK
"""
import os
import tempfile
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))
BASE = tempfile.mkdtemp(prefix="lawdoc-preview-test-")

os.environ["LAWDOC_STUDIO_DATA"] = BASE
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"
shutil.rmtree(BASE, ignore_errors=True)

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:120] if detail else ""))
    if not cond:
        fails.append(name)


c = TestClient(main.app)
tok = c.post("/api/auth/register", json={"username": "pvuser", "password": "pass1234"}).json()["token"]
H = {"Authorization": "Bearer " + tok}
cid = c.post("/api/cases", headers=H, json={"title": "预览测试", "domain": "civil"}).json()["id"]
c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": "起诉状", "text": "2025年3月1日甲公司与乙公司签订买卖合同，货款10万元。"})
c.post(f"/api/cases/{cid}/extract", headers=H, json={"model_id": c.get("/api/models", headers=H).json()["models"][0]["id"]})
r = c.post(f"/api/cases/{cid}/build", headers=H, json={}).json()
bdir = r["dir"]
files = r["files"]
DIGEST0 = r["digest"]
ok("build 成功", len(files) >= 26, len(files))


def pv(fn):
    return c.get(f"/api/cases/{cid}/preview/{bdir}/{fn}?token={tok}")


for fn, marker in [
    ("民事起诉状-事实部分.docx", "<div class='sheet'>"),
    ("证据目录.docx", "<table>"),
    ("证据目录母表.xlsx", "<table>"),
    ("对抗分析表.xlsx", "<table>"),
    ("案情梳理课件.pptx", "第 1 /"),
    ("统计图.svg", "<img class='pv'"),
    ("时间轴-摘要.png", "<img class='pv'"),
    ("时间轴-摘要.drawio", "text"),
    ("案件看板.html", "<iframe class='htm'"),
    ("案件看板数据.json", "<pre class='json'>"),
]:
    r = pv(fn)
    ok("预览 " + fn, r.status_code == 200 and marker in r.text, f"{r.status_code} {r.text[:80]}")

# 预览页里应有下载链接与 token
r = pv("民事起诉状-事实部分.docx")
ok("预览页含下载链接", "/download/" in r.text and "token=" in r.text)
ok("预览页不含未转义脚本", "<script>alert" not in r.text)
# 未登录 401 / 不存在 404
ok("预览未登录 401", c.get(f"/api/cases/{cid}/preview/{bdir}/案件看板.html").status_code == 401)
ok("预览不存在文件 404", pv("不存在.docx").status_code == 404)
# 预览不改文件（两次内容一致）
a = pv("民事起诉状-事实部分.docx").text
b = pv("民事起诉状-事实部分.docx").text
ok("预览幂等（同文件两次一样）", a == b)
# 预览不影响 build digest
r2 = c.post(f"/api/cases/{cid}/build", headers=H, json={}).json()
ok("预览后 rebuild digest 不变", r2["digest"] == DIGEST0)
c.delete(f"/api/cases/{cid}", headers=H)

print("\n" + ("PREVIEW ALL OK" if not fails else f"FAILED {len(fails)}: {fails}"))
sys.exit(1 if fails else 0)
