
import os
import tempfile, sys, shutil, json
base = tempfile.mkdtemp(prefix="lawdoc-lawdoc-studio-test-")
shutil.rmtree(base, ignore_errors=True)
os.environ["LAWDOC_STUDIO_DATA"] = base
os.environ["LAWDOC_LLM_MOCK"] = "1"
os.environ["LAWDOC_MODEL_BASE_URL"] = "http://mock.local/v1"
os.environ["LAWDOC_MODEL_API_KEY"] = "test"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "studio"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)

r = c.post("/api/auth/register", json={"username": "tutu", "password": "pass1234"})
print("register", r.status_code, r.json().get("user"))
tok = r.json()["token"]
H = {"Authorization": "Bearer " + tok}

print("me", c.get("/api/me", headers=H).json())
models = c.get("/api/models", headers=H).json()["models"]
print("models", [(m["id"], m["name"], m["price_in"], m["price_out"]) for m in models])

# 每个 domain 都建一个案件：类型的完备性冒烟
doms = c.get("/api/domains", headers=H).json()["domains"]
for d in doms:
    rc = c.post("/api/cases", headers=H, json={"title": "测试 " + d["label"], "domain": d["key"]})
    cid = rc.json()["id"]
    r = c.post(f"/api/cases/{cid}/materials", headers=H, data={"name": "合同", "text": "2025年1月1日，甲方与乙方签订买卖合同，约定货款10万元。"})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/cases/{cid}/extract", headers=H, json={"model_id": models[0]["id"]})
    print(d["label"], "extract", r.status_code, r.json())
    assert r.status_code == 200, r.text
    r = c.post(f"/api/cases/{cid}/build", headers=H, json={})
    print(d["label"], "build", r.status_code, r.json().get("files"))
    assert r.status_code == 200, r.text
    bdir = r.json()["dir"]
    for f in r.json()["files"]:
        rr = c.get(f"/api/cases/{cid}/download/{bdir}/{f}", headers=H)
        assert rr.status_code == 200 and len(rr.content) > 100, (f, rr.status_code)
print("credits", c.get("/api/credits", headers=H).json()["credits"])
print("ALL OK")
