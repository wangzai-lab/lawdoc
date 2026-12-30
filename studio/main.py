#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lawdoc studio — 法律文书工作台（FastAPI + SQLite）"""
import hashlib
import io
import json
import math
import os
import secrets
import shutil
import sys
import threading
import time
import zipfile
from typing import List, Optional

from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "bin"))

import db  # noqa: E402
import docgen  # noqa: E402
import llm  # noqa: E402
import clause_diff  # noqa: E402
import tasks as taskstore  # noqa: E402
import vectors  # noqa: E402
import usercfg  # noqa: E402
import wechat_login  # noqa: E402
from ooxml_normalize import normalize as normalize_ooxml  # noqa: E402

APP_VERSION = "0.4.0"
usercfg.init_db()
EASYAI_API = os.environ.get("LAWDOC_EASYAI_API", "").rstrip("/")
EASYAI_MODEL_BASE = (os.environ.get("LAWDOC_EASYAI_MODEL_BASE", "") or (EASYAI_API + "/v1" if EASYAI_API else "")).rstrip("/").rstrip("/")
# 易佳智点计费：用管理员 JWT 调 /users/balance/manual-adjustments 扣算力（和平台同一本账）
EASYAI_ADMIN_SUB = os.environ.get("LAWDOC_EASYAI_ADMIN_SUB", "")
JWT_SECRET = os.environ.get("LAWDOC_JWT_SECRET", "")
app = FastAPI(title="lawdoc studio", version=APP_VERSION)


class _ConProxy:
    """线程安全的 con：每次调用取当前线程的连接。"""
    def execute(self, sql, params=()):
        return db.connect().execute(sql, params)

    def executescript(self, s):
        return db.connect().executescript(s)

    def commit(self):
        return db.connect().commit()

    def close(self):
        return db.connect().close()


db.init_db()
con = _ConProxy()
db.seed(con)

STATIC = os.path.join(HERE, "static")
if os.path.isdir(STATIC):
    app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------- 工具 ----------

def _case_dir(cid):
    return os.path.join(db.CASES_ROOT, str(cid))


def _sync_material_map(cid, cf):
    """把底稿 materials 的 mid 对到数据库 materials.id，并落一份 materials_map.json 给看板/工具看原文。"""
    rows = con.execute("SELECT id,name,text FROM materials WHERE case_id=? ORDER BY id", (cid,)).fetchall()
    by_id = {r["id"]: r for r in rows}
    cf_mats = cf.get("materials") or []
    mmap = cf.get("material_map") or []
    mmap = [x for x in mmap if x.get("material_id") in by_id]
    if not mmap:
        mmap = []
        for i, r in enumerate(rows):
            mid = (cf_mats[i].get("mid") if i < len(cf_mats) and cf_mats[i].get("mid") else f"M{i + 1:02d}")
            mmap.append({"mid": mid, "material_id": r["id"], "name": r["name"]})
    payload = {}
    names = {}
    for x in mmap:
        r = by_id.get(x["material_id"])
        if r:
            payload[x["mid"]] = {"name": r["name"], "text": r["text"]}
            names[x["mid"]] = r["name"]
    cf["material_map"] = mmap
    for m in cf_mats:
        if m.get("mid") in names and not m.get("name"):
            m["name"] = names[m["mid"]]
    os.makedirs(_case_dir(cid), exist_ok=True)
    with open(os.path.join(_case_dir(cid), "materials_map.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    return cf


def _materials_text(cid):
    """{mid: 材料全文}：优先读已落盘的 materials_map.json，没有就现查库。"""
    p = os.path.join(_case_dir(cid), "materials_map.json")
    if os.path.exists(p):
        try:
            d = json.load(open(p, encoding="utf-8"))
            return {k: (v.get("text") or "") for k, v in d.items()}
        except Exception:
            pass
    rows = con.execute("SELECT id, text FROM materials WHERE case_id=? ORDER BY id", (cid,)).fetchall()
    return {f"M{i + 1:02d}": (r["text"] or "") for i, r in enumerate(rows)}


def _vectors_rebuild(cid, cf):
    """重建案件向量（材料片段 + 事实）+ 落一份 vectors.json 侧车（疑似重复对 / 争点候选）。
    纯侧车：失败只记 note，不影响主流程。"""
    try:
        ecfg = _embed_cfg_for_case(cid)
        if not vectors.embed.available_for(ecfg):
            return {"ok": False, "reason": "embed 不可用"}
        res = vectors.build(cid, cf, _materials_text(cid), ecfg=ecfg)
        tag = vectors.embed.tag_for(ecfg)
        try:
            vpath = os.path.join(_case_dir(cid), "vectors.json")
            judged = {}
            if os.path.exists(vpath):
                try:
                    judged = (json.load(open(vpath, encoding="utf-8")).get("judged") or {})
                except Exception:
                    judged = {}
            side = {"at": db.now(), "model": vectors.embed.model_name_for(ecfg), "tag": tag,
                    "dups": vectors.dups(cid, ecfg=ecfg),
                    "issues": {it["iid"]: vectors.issue_candidates(cid, it, k=6, cf=cf, ecfg=ecfg)
                               for it in (cf.get("issues") or []) if it.get("iid")},
                    "judged": judged}
            for p in side["dups"]:
                j = judged.get(f"{p['a']}|{p['b']}")
                if j:
                    p["same"] = j.get("same")
                    p["why"] = j.get("why") or ""
            with open(vpath, "w", encoding="utf-8") as fh:
                json.dump(side, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass
        return res
    except Exception as e:  # 不许把抽取/分析搞挂
        return {"ok": False, "reason": str(e)[:200]}


def _embed_cfg_for_case(cid):
    r = con.execute("SELECT user_id FROM cases WHERE id=?", (cid,)).fetchone()
    return usercfg.embed_cfg(r["user_id"]) if r else None


def _vector_hints(cid, cf, k=6, ecfg=None):
    """给 analyze 的候选事实提示：{iid: [fid, ...]}。没有向量/没有争点就返回 {}。"""
    try:
        if ecfg is None:
            ecfg = _embed_cfg_for_case(cid)
        if not vectors.embed.available_for(ecfg):
            return {}
        if not vectors.has_index(cid, ecfg):
            _vectors_rebuild(cid, cf)
        hints = {}
        for it in (cf.get("issues") or []):
            iid = it.get("iid")
            if not iid:
                continue
            cand = vectors.issue_candidates(cid, it, k=k, cf=cf, ecfg=ecfg)
            if cand:
                hints[iid] = [c["fid"] for c in cand]
        return hints
    except Exception:
        return {}


def _auth(authorization: Optional[str] = Header(None), token: Optional[str] = Query(None)):
    t = token
    if not t and authorization and authorization.startswith("Bearer "):
        t = authorization[7:].strip()
    if not t:
        raise HTTPException(401, "未登录")
    row = con.execute("SELECT u.*, t.easyai_token AS easyai_token FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token=?", (t,)).fetchone()
    if not row:
        raise HTTPException(401, "登录已失效")
    d = dict(row)
    d["easyai_token"] = _fresh_easyai_token(d)
    return d



def _jwt_exp(tok):
    try:
        b = (tok or "").split(".")[1]
        b += "=" * (-len(b) % 4)
        import base64 as _b
        return int(json.loads(_b.urlsafe_b64decode(b)).get("exp") or 0)
    except Exception:
        return 0


def _fresh_easyai_token(user):
    # EasyAI 的登录 token 只有 10 分钟（exp=iat+600）。快过期就用同一把 secret 现签一个，
    # 否则过了 10 分钟所有上游 /v1/chat/completions 都会 401。
    et = user.get("easyai_token") or ""
    if et and _jwt_exp(et) > time.time() + 120:
        return et
    eid = user.get("easyai_id")
    if not eid or not JWT_SECRET:
        return et
    import base64 as _b64, hashlib as _hl, hmac as _hm
    def b64u(b):
        return _b64.urlsafe_b64encode(b).rstrip(b"=").decode()
    now = int(time.time())
    h = b64u(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "1"}, separators=(",", ":")).encode())
    # 签 24 小时：抽取/分析任务要跑十几分钟，签 10 分钟会在中途过期（上游 401）
    p = b64u(json.dumps({"sub": eid, "username": user.get("username") or "", "iat": now, "exp": now + 86400}, separators=(",", ":")).encode())
    sig = b64u(_hm.new(JWT_SECRET.encode(), f"{h}.{p}".encode(), _hl.sha256).digest())
    return f"{h}.{p}.{sig}"


def _easyai_me(easyai_token):
    """用 EasyAI 的登录 token 调 /users/me 验身份。返回 dict 或 None（网络抖动重试 3 次）。"""
    if not EASYAI_API or not easyai_token:
        return None
    import httpx, time as _time
    for i in range(3):
        try:
            r = httpx.get(EASYAI_API + "/users/me", headers={"Authorization": "Bearer " + easyai_token}, timeout=10)
            if r.status_code == 200:
                d = r.json()
                if isinstance(d, dict) and d.get("_id"):
                    return d
                return None
            if r.status_code in (401, 403):
                return None  # token 过期，重试也没用
        except Exception:
            pass
        if i < 2:
            _time.sleep(0.4)
    return None


def _easyai_balance_by_admin(easyai_id):
    """用户 JWT 过期读不到余额时，用管理员 JWT 查 /users/{id}（含 balanceDetail.personalBalance）。"""
    admin = _mint_admin_jwt()
    if not admin or not easyai_id:
        return None
    try:
        import httpx
        r = httpx.get(EASYAI_API + "/users/" + str(easyai_id), headers={"Authorization": "Bearer " + admin}, timeout=10)
        if r.status_code != 200:
            return None
        d = r.json()
        bd = d.get("balanceDetail") or {}
        return bd.get("personalBalance", d.get("balance"))
    except Exception:
        return None


def _settings(key, default=None):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def _mint_admin_jwt():
    """用 EasyAI 同一把 CONFIG_JWT_SECRET 现签管理员 JWT（只用于算力扣费接口）。"""
    import base64 as _b64, hashlib as _hl, hmac as _hm, json as _js, time as _t
    if not EASYAI_API or not JWT_SECRET or not EASYAI_ADMIN_SUB:
        return ""
    def b64u(b):
        return _b64.urlsafe_b64encode(b).rstrip(b"=").decode()
    h = b64u(_js.dumps({"alg": "HS256", "typ": "JWT", "kid": "1"}, separators=(",", ":")).encode())
    now = int(_t.time())
    p = b64u(_js.dumps({"sub": EASYAI_ADMIN_SUB, "username": "admin", "role": ["admin"], "permission_level": 100,
                        "iat": now, "exp": now + 600}, separators=(",", ":")).encode())
    sig = b64u(_hm.new(JWT_SECRET.encode(), f"{h}.{p}".encode(), _hl.sha256).digest())
    return f"{h}.{p}.{sig}"


def _easyai_personal_balance(easyai_token, easyai_id=None):
    info = _easyai_me(easyai_token)
    if not info:
        return _easyai_balance_by_admin(easyai_id)
    bd = info.get("balanceDetail") or {}
    return bd.get("personalBalance", info.get("balance"))


def _easyai_charge(easyai_token, easyai_id, amount, reason, idem_key):
    """从算力余额扣算力。返回 (ok, 余额/错误信息)。"""
    if amount <= 0:
        return True, _easyai_personal_balance(easyai_token, easyai_id)
    admin = _mint_admin_jwt()
    if not admin:
        return False, "计费未配置（缺 LAWDOC_JWT_SECRET / LAWDOC_EASYAI_ADMIN_SUB）"
    import httpx
    for _ in range(3):
        bal = _easyai_personal_balance(easyai_token, easyai_id)
        if bal is None:
            return False, "读不到算力余额（易佳智点登录态可能已过期，请刷新页面重试）"
        if bal < amount:
            return False, f"易佳智点算力不足：本次需 {amount:.2f}，余额 {bal:.2f}"
        r = httpx.post(EASYAI_API + "/users/balance/manual-adjustments",
                       headers={"Authorization": "Bearer " + admin},
                       json={"targetUserId": easyai_id, "operation": "deduct", "amount": amount,
                             "expectedBalance": bal, "reason": reason[:480], "idempotencyKey": idem_key},
                       timeout=20)
        if r.status_code in (200, 201):
            d = r.json().get("data", r.json())
            return True, d.get("balanceAfter")
        if r.status_code == 409:  # 余额并发变化，重读重试
            continue
        return False, (r.json().get("message") if r.headers.get("content-type", "").startswith("application/json") else r.text[:200])
    return False, "余额并发变动，请重试"


_ocr_engine = None


def _disable_pymupdf():
    """LAWDOC_DISABLE_PYMUPDF=1 时不导入 PyMuPDF（AGPL/Artifex 双许可），供闭源商业许可场景使用。"""
    return str(os.environ.get("LAWDOC_DISABLE_PYMUPDF", "")).strip().lower() in ("1", "true", "yes")


def _ocr_price():
    """OCR 每页算力价：环境变量 LAWDOC_OCR_PRICE 优先，其次 settings.ocr_price，默认 1。"""
    v = os.environ.get("LAWDOC_OCR_PRICE")
    if v is not None and str(v).strip() != "":
        try:
            return max(0.0, float(v))
        except ValueError:
            pass
    return float(_settings("ocr_price", "1"))


def _ocr_image(raw):
    """图片 bytes → 文本（RapidOCR ONNX，CPU 可跑，中英文）。"""
    global _ocr_engine
    import numpy as np
    import cv2
    from rapidocr_onnxruntime import RapidOCR
    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ValueError("图片解码失败")
    res, _ = _ocr_engine(arr)
    if not res:
        return ""
    return "\n".join((x[1] or "").strip() for x in res if len(x) > 1 and (x[1] or "").strip())


def _ocr_pages_needed(name, raw):
    """轻量预估需要 OCR 的页数（用于先查余额，避免白跑）。"""
    ext = os.path.splitext((name or "").lower())[1]
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return 1
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            rd = PdfReader(io.BytesIO(raw))
            head = "".join((p.extract_text() or "") for p in rd.pages[:3])
            return 0 if head.strip() else len(rd.pages)
        except Exception:
            return 0
    return 0


def _looks_like_text(txt):
    # PDF 文本层抽出乱码（UTF-16 没解对、满屏 \x00）时不算有文本层，得走 OCR
    t = (txt or "").strip()
    if len(t) < 20:
        return False
    bad = sum(1 for ch in t if ch == "\x00" or (ord(ch) < 32 and ch not in "\n\r\t"))
    good = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff" or ch.isalnum())
    return bad / len(t) < 0.05 and good / len(t) > 0.5


def _decode_bytes(name, raw):
    """把上传文件转成 (纯文本, 需 OCR 的页数)；读不出来就抛 ValueError（带人话原因）。"""
    import re as _re
    ext = os.path.splitext((name or "").lower())[1]
    if ext in (".txt", ".md", ".csv", ".json", ".tsv"):
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                return raw.decode(enc), 0
            except Exception:
                pass
        return raw.decode("utf-8", "ignore"), 0
    if ext == ".doc":
        raise ValueError("旧版 Word(.doc) 请先另存为 .docx 再上传，或直接粘贴文字")
    if ext == ".xls":
        raise ValueError("旧版 Excel(.xls) 请先另存为 .xlsx 再上传")
    if ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        out_lines = []
        sheets = wb.sheetnames
        for sname in sheets:
            ws = wb[sname]
            rows = []
            for row in ws.iter_rows(values_only=True):
                cells = []
                for v in row:
                    if v is None:
                        cells.append("")
                    elif isinstance(v, float) and v.is_integer():
                        cells.append(str(int(v)))
                    else:
                        cells.append(str(v).replace("\n", " ").strip())
                line = " | ".join(cells).rstrip(" |")
                if line.strip():
                    rows.append(line)
            if rows:
                if len(sheets) > 1:
                    out_lines.append(f"【工作表：{sname}】")
                out_lines.extend(rows)
        wb.close()
        return "\n".join(out_lines), 0
    if ext == ".docx":
        from docx import Document
        d = Document(io.BytesIO(raw))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        for s in d.sections:
            parts += [p.text for p in s.header.paragraphs] + [p.text for p in s.footer.paragraphs]
        return "\n".join(x for x in parts if x and x.strip()), 0
    if ext == ".pdf":
        txt = ""
        try:
            from pypdf import PdfReader
            rd = PdfReader(io.BytesIO(raw))
            txt = "\n".join((pg.extract_text() or "") for pg in rd.pages)
        except Exception:
            txt = ""  # pypdf 读不了（xref 损坏等）就交给 fitz
        if _looks_like_text(txt):
            return txt, 0
        if _disable_pymupdf():
            # 闭源商业许可路径：完全不导入 PyMuPDF，扫描件改用外部 pdftoppm（poppler，GPL 命令行）渲染后 OCR
            import subprocess
            import tempfile
            if not shutil.which("pdftoppm"):
                raise ValueError("已设置 LAWDOC_DISABLE_PYMUPDF=1（不使用 PyMuPDF）：扫描件 PDF 请安装 poppler（pdftoppm）后重试，或直接上传图片")
            with tempfile.TemporaryDirectory() as td:
                pdfp = os.path.join(td, "in.pdf")
                with open(pdfp, "wb") as f:
                    f.write(raw)
                subprocess.run(["pdftoppm", "-png", "-r", "160", pdfp, os.path.join(td, "p")],
                               check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                imgs = sorted(f for f in os.listdir(td) if f.endswith(".png"))
                out = []
                for f in imgs:
                    with open(os.path.join(td, f), "rb") as fh:
                        t = _ocr_image(fh.read())
                    if t:
                        out.append(t)
            return "\n\n".join(out), len(imgs)
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        doc = fitz.open(stream=raw, filetype="pdf")
        # fitz 更宽容：再试一次文本层（有些 PDF pypdf 抽不出但 fitz 能）
        ftxt = "\n".join((page.get_text() or "") for page in doc)
        if _looks_like_text(ftxt):
            return ftxt, 0
        # 扫描件：逐页渲染成图再 OCR
        out = []
        for page in doc:
            pix = page.get_pixmap(dpi=160)
            t = _ocr_image(pix.tobytes("png"))
            if t:
                out.append(t)
        return "\n\n".join(out), len(doc)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return _ocr_image(raw), 1
    if ext == ".heic":
        raise ValueError("HEIC 暂不支持，请转成 JPG/PNG 再上传")
    if ext in (".html", ".htm"):
        h = raw.decode("utf-8", "ignore")
        h = _re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", h, flags=_re.S | _re.I)
        h = _re.sub(r"(?i)<\s*(br|/p|/div|/tr|/li|/h[1-6])[^>]*>", "\n", h)
        h = _re.sub(r"<[^>]+>", "", h)
        lines = [ln.strip() for ln in h.splitlines() if ln.strip()]
        return "\n".join(lines), 0
    raise ValueError(f"暂不支持 {ext or '无扩展名'} 格式（支持 txt / md / csv / xlsx / docx / pdf / html / 图片；请转换格式后重传）")


def _charge(user, credits, reason, ref=""):
    con.execute("UPDATE users SET credits = credits - ? WHERE id=?", (credits, user["id"]))
    con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                (user["id"], -credits, reason, ref, db.now()))
    con.commit()


# ---------- 页面 ----------

@app.get("/", response_class=HTMLResponse)
def index():
    p = os.path.join(STATIC, "index.html")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else "<h1>lawdoc studio</h1>"


@app.get("/health")
def health():
    return {"status": "ok", "version": APP_VERSION, "easyai_login": bool(EASYAI_API)}


# ---------- 认证 ----------

@app.post("/api/auth/register")
def register(body: dict):
    if str(os.environ.get("LAWDOC_ALLOW_REGISTER", "1")).strip().lower() in ("0", "false", "no", "off"):
        raise HTTPException(403, "当前实例未开放自助注册，请由管理员创建或开通账号")
    username = (body.get("username") or "").strip()
    pw = body.get("password") or ""
    if len(username) < 2 or len(pw) < 4:
        raise HTTPException(400, "用户名至少 2 字符，密码至少 4 位")
    if con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        raise HTTPException(400, "用户名已存在")
    signup = float(_settings("signup_credits", "200"))
    # 本地部署时第一个注册的用户给管理员（自托管便于管模型/调账）；之后注册都是普通用户
    role = "admin" if con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0 else "user"
    cur = con.execute("INSERT INTO users(username,password_hash,credits,role,created_at) VALUES(?,?,?,?,?)",
                      (username, db.hash_password(pw), signup, role, db.now()))
    uid = cur.lastrowid
    con.execute("INSERT INTO ledger(user_id,delta,reason,created_at) VALUES(?,?,?,?)",
                (uid, signup, "注册赠送", db.now()))
    con.commit()
    return _login(username, pw)


@app.post("/api/auth/login")
def login(body: dict):
    return _login(body.get("username", ""), body.get("password", ""))


def _login(username, pw):
    u = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not u or not db.verify_password(pw, u["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    import secrets
    t = secrets.token_hex(24)
    con.execute("INSERT INTO tokens(token,user_id,created_at) VALUES(?,?,?)", (t, u["id"], db.now()))
    con.commit()
    return {"token": t, "user": {"id": u["id"], "username": u["username"], "credits": u["credits"], "role": u["role"]}}


@app.post("/api/auth/sso")
def sso(body: dict):
    """EasyAI 登录态换法墨 token：body.easyai_token 来自同域 localStorage 的 easyai.auth.tokens.v2。"""
    if not EASYAI_API:
        raise HTTPException(400, "本实例未配置外部网关登录，请用账号密码登录")
    et = (body.get("easyai_token") or "").strip()
    info = _easyai_me(et)
    if not info:
        raise HTTPException(401, "易佳智点登录态无效或已过期，请重新登录")
    ea_id = str(info.get("_id"))
    username = str(info.get("username") or ("ea_" + ea_id[-6:]))
    roles = info.get("role") or []
    role = "admin" if "admin" in roles else "user"
    u = con.execute("SELECT * FROM users WHERE easyai_id=?", (ea_id,)).fetchone()
    if not u:
        # 已绑定的第二身份（例：微信扫码登录的 EasyAI 用户绑到某个法墨账号）
        row = con.execute("SELECT user_id FROM user_identities WHERE easyai_id=?", (ea_id,)).fetchone()
        if row:
            u = con.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
    if not u:
        u = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u:
            con.execute("UPDATE users SET easyai_id=? WHERE id=?", (ea_id, u["id"]))
        else:
            signup = float(_settings("signup_credits", "200"))
            cur = con.execute("INSERT INTO users(username,password_hash,credits,easyai_id,role,created_at) VALUES(?,?,?,?,?,?)",
                              (username, db.hash_password(secrets.token_hex(16)), signup, ea_id, role, db.now()))
            u = con.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            con.execute("INSERT OR IGNORE INTO user_identities(easyai_id,user_id,created_at) VALUES(?,?,?)",
                        (ea_id, u["id"], db.now()))
        con.commit()
    import secrets as _s
    t = _s.token_hex(24)
    con.execute("INSERT INTO tokens(token,user_id,created_at,easyai_token) VALUES(?,?,?,?)", (t, u["id"], db.now(), et))
    # 顺手把该用户名下旧登录态上的易佳智点 token 也刷新成最新的（旧页签上传/计费不再 401）
    con.execute("UPDATE tokens SET easyai_token=? WHERE user_id=?", (et, u["id"]))
    con.commit()
    return {"token": t, "user": {"id": u["id"], "username": u["username"], "credits": u["credits"], "role": u["role"]},
            "easyai": {"balance": info.get("balance"), "username": username}}


@app.post("/api/auth/wechat/qr")
def wechat_qr():
    """拿一张微信服务号扫码登录二维码（仅在服务端配置了 LAWDOC_EASYAI_API 时可用）。"""
    if not EASYAI_API:
        raise HTTPException(400, "本实例未配置微信扫码登录服务，请用账号密码登录")
    try:
        s = wechat_login.create_session()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"拿不到微信登录二维码：{e}")
    return {"scene": s["scene"], "qr": s["qr"], "expires_in": wechat_login.TTL}


@app.get("/api/auth/wechat/status")
def wechat_status(scene: str):
    """轮询扫码状态：waiting / ok（带法墨 token）/ expired / error。"""
    s = wechat_login.get_session(scene)
    if not s:
        return {"status": "expired"}
    if s["status"] != "ok":
        return {"status": s["status"], "error": s.get("error")}
    # 已换到易佳智点登录态 → 走与 /api/auth/sso 同一套换法墨 token
    try:
        out = sso({"easyai_token": s["easyai_token"]})
    except HTTPException as e:
        wechat_login.pop_session(scene)
        return {"status": "error", "error": e.detail}
    wechat_login.pop_session(scene)
    return {"status": "ok", "token": out["token"], "user": out["user"], "easyai": out.get("easyai")}


@app.get("/api/me")
def me(user=Depends(_auth)):
    out = {"user": {k: user[k] for k in ("id", "username", "credits", "role")}}
    if user.get("easyai_token"):
        info = _easyai_me(user["easyai_token"])
        if info:
            out["easyai"] = {"balance": info.get("balance"), "username": info.get("username")}
        else:
            # 登录态过期：用管理员通道读余额兜底，并把过期信号带给前端（前端会重新 SSO）
            bal = _easyai_balance_by_admin(user.get("easyai_id"))
            out["easyai"] = {"balance": bal, "username": user.get("username"), "expired": True}
            out["easyai_expired"] = True
        out["billing"] = "easyai"
    else:
        out["billing"] = "local"
    return out


# ---------- 模型 ----------

@app.get("/api/models")
def models(user=Depends(_auth)):
    rows = con.execute("SELECT * FROM models WHERE enabled=1 ORDER BY id").fetchall()
    return {"models": [{k: r[k] for k in ("id", "name", "price_in", "price_out", "note")} for r in rows],
            "byok": _byok_model_entry(user)}


def _byok_model_entry(user):
    """用户在「模型设置」里配了自己的大模型时，给模型下拉多出一项 id='byok'。"""
    if not usercfg.llm_ready(user["id"]):
        return None
    cfg = usercfg.llm_cfg(user["id"])
    return {"id": "byok", "name": f"我的大模型 · {cfg['model']}", "upstream_model": cfg["model"],
            "price_in": 0, "price_out": 0, "byok": True,
            "note": "用你自己配置的模型接口和 API Key，不扣平台算力"}


def _byok_cfg_with_overrides(user, body):
    """测试连接/保存前测试：用前端传来的临时字段覆盖已保存配置（key 传掩码则用已存的）。"""
    cur = usercfg.row(user["id"]) or {}
    body = body or {}
    key = str(body.get("llm_api_key") or "").strip()
    if not key or "*" in key:
        key = cur.get("llm_api_key") or ""
    base = str(body.get("llm_base_url") or cur.get("llm_base_url") or "").strip()
    model = str(body.get("llm_model") or cur.get("llm_model") or "").strip()
    return {"base_url": usercfg.check_base_url(base, "大模型接口地址"), "api_key": key, "model": model}


def _embed_cfg_with_overrides(user, body):
    cur = usercfg.row(user["id"]) or {}
    body = body or {}
    mode = str(body.get("embed_mode") or cur.get("embed_mode") or "local")
    if mode == "local":
        return {"mode": "local"}
    key = str(body.get("embed_api_key") or "").strip()
    if not key or "*" in key:
        key = cur.get("embed_api_key") or ""
    base = str(body.get("embed_base_url") or cur.get("embed_base_url") or "").strip()
    model = str(body.get("embed_model") or cur.get("embed_model") or "").strip()
    dim = body.get("embed_dim", cur.get("embed_dim") or 0) or 0
    return {"mode": "remote", "base_url": usercfg.check_base_url(base, "向量接口地址"),
            "api_key": key, "model": model, "dim": int(dim)}


def _resolve_llm(user, body):
    """统一模型解析。返回 (m dict-like, base_url, api_key, billed, model_name)。
    优先级：body.model_id == 'byok' 或 0 → 用户自带模型（BYOK）> EasyAI 登录态（若 models 表模型）> models 表配置。
    """
    mid = (body or {}).get("model_id")
    want_byok = mid in ("byok", 0, "0") or (mid in (None, "") and usercfg.llm_ready(user["id"]) and not body.get("use_system_model"))
    if want_byok:
        cfg = usercfg.llm_cfg(user["id"])
        if not cfg:
            raise HTTPException(400, "还没配置自己的大模型：请点右上角「模型设置」填接口地址、API Key 和模型名")
        m = {"id": 0, "name": f"BYOK · {cfg['model']}", "upstream_model": cfg["model"],
             "price_in": 0.0, "price_out": 0.0}
        return m, cfg["base_url"], cfg["api_key"], "byok", cfg["model"]
    m = con.execute("SELECT * FROM models WHERE id=? AND enabled=1", (mid,)).fetchone()
    if not m:
        raise HTTPException(400, "选一个可用的模型（或先在「模型设置」里配置自己的模型）")
    easytok = user.get("easyai_token") or ""
    if easytok and EASYAI_MODEL_BASE:
        return m, EASYAI_MODEL_BASE, easytok, "easyai", m["upstream_model"]
    if not (m["base_url"] or "").strip():
        raise HTTPException(400, "该模型未配置接口地址，请在「模型设置」里配置自己的大模型")
    return m, m["base_url"], m["api_key"], "local", m["upstream_model"]


@app.post("/api/models")
def add_model(body: dict, user=Depends(_auth)):
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员")
    if not (body.get("name") or "").strip() or not (body.get("upstream_model") or "").strip():
        raise HTTPException(400, "模型名称和上游模型名必填")
    cur = con.execute("INSERT INTO models(name,base_url,upstream_model,api_key,price_in,price_out,note) VALUES(?,?,?,?,?,?,?)",
                      (body.get("name", ""), body.get("base_url", ""), body.get("upstream_model", ""),
                       body.get("api_key", ""), float(body.get("price_in", 0)), float(body.get("price_out", 0)),
                       body.get("note", "")))
    con.commit()
    return {"id": cur.lastrowid}


# ---------- 用户模型 / 向量配置（BYOK） ----------

_VEC_REBUILD = {}   # user_id -> {"running": bool, "done": int, "total": int, "errors": [...], "tag": str}


def _embed_rebuild_all(uid):
    st = _VEC_REBUILD.get(uid)
    if not st:
        return
    try:
        rows = con.execute("SELECT id FROM cases WHERE user_id=? ORDER BY id", (uid,)).fetchall()
        st["total"] = len(rows)
        for r in rows:
            if st.get("cancel"):
                break
            cf = None
            p = os.path.join(_case_dir(r["id"]), "casefile.json")
            if os.path.exists(p):
                try:
                    cf = json.load(open(p, encoding="utf-8-sig"))
                except Exception:
                    cf = None
            if cf and (cf.get("facts") or []):
                res = _vectors_rebuild(r["id"], cf)
                if not res.get("ok"):
                    st["errors"].append(f"案件{r['id']}: {res.get('reason', '失败')[:80]}")
            st["done"] += 1
    except Exception as e:  # noqa: BLE001
        st["errors"].append(str(e)[:120])
    finally:
        st["running"] = False
        st["finished_at"] = db.now()


@app.get("/api/settings/ai")
def ai_settings_get(user=Depends(_auth)):
    out = usercfg.public_view(user["id"])
    out["rebuild"] = _VEC_REBUILD.get(user["id"])
    return out


@app.put("/api/settings/ai")
def ai_settings_put(body: dict, user=Depends(_auth)):
    old_tag = usercfg.embed_cfg(user["id"])
    import embed as _emb
    old_tag_s = _emb.tag_for(old_tag)
    try:
        usercfg.save(user["id"], body or {})
    except usercfg.ConfigError as e:
        raise HTTPException(400, str(e))
    new_ecfg = usercfg.embed_cfg(user["id"])
    new_tag_s = _emb.tag_for(new_ecfg)
    rebuild = False
    if new_tag_s != old_tag_s and _emb.available_for(new_ecfg):
        cur = _VEC_REBUILD.get(user["id"])
        if cur and cur.get("running"):
            cur["cancel"] = True     # 让旧的后台重建停下，另起新的
        st = {"running": True, "done": 0, "total": 0, "errors": [], "tag": new_tag_s}
        _VEC_REBUILD[user["id"]] = st
        threading.Thread(target=_embed_rebuild_all, args=(user["id"],), daemon=True).start()
        rebuild = True
    out = usercfg.public_view(user["id"])
    out["rebuild_started"] = rebuild
    out["rebuild"] = _VEC_REBUILD.get(user["id"])
    return out


@app.post("/api/settings/ai/test")
def ai_settings_test(body: dict, user=Depends(_auth)):
    import httpx
    import embed as _emb

    body = body or {}
    kind = body.get("kind") or "llm"
    over = body.get("overrides") or {}
    t0 = time.time()
    try:
        if kind == "llm":
            cfg = _byok_cfg_with_overrides(user, over)
            if not cfg["base_url"] or not cfg["model"]:
                raise HTTPException(400, "请先填大模型接口地址和模型名")
            usercfg.guard_request_url(cfg["base_url"] + "/chat/completions")
            headers = {"Content-Type": "application/json"}
            if cfg["api_key"]:
                headers["Authorization"] = "Bearer " + cfg["api_key"]
            r = httpx.post(cfg["base_url"] + "/chat/completions", headers=headers,
                           json={"model": cfg["model"], "max_tokens": 32,
                                 "messages": [{"role": "user", "content": "只回复两个字：正常"}]}, timeout=45)
            if r.status_code != 200:
                return {"ok": False, "ms": int((time.time() - t0) * 1000),
                        "error": f"HTTP {r.status_code}：{r.text[:200]}"}
            d = r.json()
            txt = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            return {"ok": True, "ms": int((time.time() - t0) * 1000), "model": d.get("model") or cfg["model"],
                    "reply": txt.strip()[:80]}
        ecfg = _embed_cfg_with_overrides(user, over)
        if not _emb.available_for(ecfg):
            raise HTTPException(400, "向量接口地址或模型名未填完整（本地模式请先确认本地模型文件已就位）")
        v = _emb.encode_for(ecfg, ["合同是否成立，租金如何计算？"], query=True)
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "dim": int(v.shape[1]),
                "tag": _emb.tag_for(ecfg)}
    except HTTPException:
        raise
    except usercfg.ConfigError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "ms": int((time.time() - t0) * 1000), "error": str(e)[:200]}


# ---------- 案件 ----------

@app.get("/api/domains")
def domains(user=Depends(_auth)):
    return {"domains": [{"key": k, "label": v["label"], "docs": v["docs"],
                         "doc_labels": {d: docgen.DOC_LABELS[d] for d in v["docs"]}}
                        for k, v in docgen.DOMAINS.items()]}


@app.get("/api/cases")
def list_cases(user=Depends(_auth)):
    rows = con.execute("SELECT * FROM cases WHERE user_id=? ORDER BY id DESC", (user["id"],)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["n_materials"] = con.execute("SELECT COUNT(*) FROM materials WHERE case_id=?", (r["id"],)).fetchone()[0]
        d["built"] = os.path.isdir(os.path.join(_case_dir(r["id"]), "build"))
        cfp = os.path.join(_case_dir(r["id"]), "casefile.json")
        nf = 0
        if os.path.exists(cfp):
            try:
                nf = len(json.load(open(cfp, encoding="utf-8-sig")).get("facts") or [])
            except Exception:
                nf = 0
        d["n_facts"] = nf
        out.append(d)
    return {"cases": out}


@app.post("/api/cases")
def create_case(body: dict, user=Depends(_auth)):
    domain = body.get("domain") or "civil"
    if domain not in docgen.DOMAINS:
        raise HTTPException(400, "未知案件类型")
    title = (body.get("title") or "").strip() or "未命名案件"
    t = db.now()
    cur = con.execute("INSERT INTO cases(user_id,title,domain,created_at,updated_at) VALUES(?,?,?,?,?)",
                      (user["id"], title, domain, t, t))
    cid = cur.lastrowid
    con.commit()
    os.makedirs(_case_dir(cid), exist_ok=True)
    return {"id": cid, "title": title, "domain": domain}


@app.get("/api/cases/{cid}")
def get_case(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    mats = [dict(m) for m in con.execute("SELECT id,name,created_at,length(text) AS chars FROM materials WHERE case_id=?", (cid,))]
    cf = None
    p = os.path.join(_case_dir(cid), "casefile.json")
    if os.path.exists(p):
        cf = json.load(open(p, encoding="utf-8-sig"))
    builds = []
    bdir = os.path.join(_case_dir(cid), "build")
    if os.path.isdir(bdir):
        for fn in os.listdir(bdir):
            fp = os.path.join(bdir, fn, "manifest.json")
            if os.path.exists(fp):
                try:
                    m = json.load(open(fp))
                except Exception:
                    continue
                builds.append({"dir": fn, "digest": m.get("digest"), "mtime": int(os.path.getmtime(fp)),
                               "files": [o["path"] for o in m.get("outputs", [])]})
        # 新 → 旧（前端「当前看板」取第一个含 案件看板.html 的 build）
        builds.sort(key=lambda b: b.get("mtime", 0), reverse=True)
    runs = [dict(r) for r in con.execute("SELECT * FROM runs WHERE case_id=? ORDER BY id DESC LIMIT 20", (cid,))]
    return {"case": dict(c), "materials": mats, "casefile": cf, "builds": builds, "runs": runs,
            "domain": {"key": c["domain"], **{k: docgen.DOMAINS[c["domain"]][k] for k in ("label", "docs")}},
            "doc_labels": {d: docgen.DOC_LABELS[d] for d in docgen.DOMAINS[c["domain"]]["docs"]}}


@app.delete("/api/cases/{cid}")
def delete_case(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    con.execute("DELETE FROM materials WHERE case_id=?", (cid,))
    con.execute("DELETE FROM cases WHERE id=?", (cid,))
    con.commit()
    shutil.rmtree(_case_dir(cid), ignore_errors=True)
    return {"ok": True}


# ---------- 材料 ----------

@app.post("/api/cases/{cid}/materials")
async def upload_material(cid: int, name: str = Form(""), text: str = Form(None), file: UploadFile = File(None),
                          user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    content = text or ""
    fname = name or ""
    ocr_pages = 0
    ocr_credits = 0.0
    billed = "local"
    bal_after = None
    if file is not None:
        raw = await file.read()
        fname = name or file.filename
        # 先按预估页数查一下余额，不够就别做了
        guess = _ocr_pages_needed(file.filename or fname, raw)
        if guess:
            need = round(guess * _ocr_price(), 4)
            et = user.get("easyai_token") or ""
            if et:
                bal = _easyai_personal_balance(et, user.get("easyai_id"))
                if bal is not None and bal < need:
                    raise HTTPException(402, f"易佳智点算力不足：本文件约 {guess} 页 OCR 需 {need:.2f}，余额 {bal:.2f}")
            elif (user.get("credits") or 0) < need:
                raise HTTPException(402, f"算力不足：本文件约 {guess} 页 OCR 需 {need:.2f}，余额 {user.get('credits', 0):.2f}")
        try:
            content, ocr_pages = _decode_bytes(file.filename or fname, raw)
        except ValueError as e:
            raise HTTPException(400, f"{file.filename or fname}：{e}")
        except Exception as e:
            raise HTTPException(400, f"{file.filename or fname} 读取失败：{e}")
        if not content.strip():
            raise HTTPException(400, f"{file.filename or fname} 没识别出文字（可能是空文件/模糊图片），请粘贴文字")
    if not content.strip():
        raise HTTPException(400, "材料内容为空")
    if not fname.strip():
        fname = "材料"
    # 扫描件/图片 OCR 计费：与易佳智点同一本账（1 算力 = ¥0.01）；自托管可设 LAWDOC_OCR_PRICE=0 免费
    if ocr_pages > 0 and _ocr_price() <= 0:
        billed = "free"
    elif ocr_pages > 0:
        ocr_credits = round(ocr_pages * _ocr_price(), 4)
        easytok = user.get("easyai_token") or ""
        if easytok:
            ok, val = _easyai_charge(easytok, user.get("easyai_id") or "", ocr_credits,
                                     f"法墨文书 OCR · {ocr_pages} 页 · {fname}",
                                     "lawdoc-ocr-" + secrets.token_hex(8))
            if not ok:
                raise HTTPException(402, f"OCR 计费失败：{val}")
            billed = "easyai"
            bal_after = val  # _easyai_charge 返回的 balanceAfter
            if bal_after is None:
                info2 = _easyai_me(easytok)
                bal_after = info2.get("balance") if info2 else None
            con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                        (user["id"], 0, f"扣费 · OCR {ocr_pages} 页", f"case:{cid}", db.now()))
            con.commit()
            con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,credits,status,created_at) VALUES(?,?,?,?,?,?,?)",
                        (cid, user["id"], "ocr", "OCR（RapidOCR）", ocr_credits, "ok", db.now()))
            con.commit()
        else:
            if (user.get("credits") or 0) < ocr_credits:
                raise HTTPException(402, f"算力不足：OCR {ocr_pages} 页需 {ocr_credits:.2f}，余额 {user.get('credits', 0):.2f}")
            _charge(user, ocr_credits, f"OCR 识读 · {ocr_pages} 页", f"case:{cid}")
    cur = con.execute("INSERT INTO materials(case_id,name,text,created_at) VALUES(?,?,?,?)",
                      (cid, fname, content, db.now()))
    con.commit()
    # 顺手存一份原文，便于溯源
    mdir = os.path.join(_case_dir(cid), "materials")
    os.makedirs(mdir, exist_ok=True)
    open(os.path.join(mdir, f"{cur.lastrowid:03d}.txt"), "w", encoding="utf-8").write(content)
    out = {"id": cur.lastrowid, "name": fname, "chars": len(content)}
    if ocr_pages:
        out.update({"ocr_pages": ocr_pages, "ocr_credits": ocr_credits, "billed": billed})
        if bal_after is not None:
            out["easyai_balance"] = bal_after
    return out


@app.get("/api/cases/{cid}/materials/{mid}")
def get_material(cid: int, mid: int, user=Depends(_auth)):
    m = con.execute("SELECT * FROM materials WHERE id=? AND case_id=?", (mid, cid)).fetchone()
    if not m:
        raise HTTPException(404, "材料不存在")
    return dict(m)


def _clause_input(cid, body, prefix):
    """解析比对接口的某一侧输入：优先用粘贴文本 base_text/target_text，其次用材料 ID base_mid/target_mid。"""
    txt = str(body.get(prefix + "_text") or "")
    mid = body.get(prefix + "_mid")
    label = str(body.get(prefix + "_label") or "").strip()
    if txt.strip():
        if len(txt) > 200000:
            raise HTTPException(400, "单侧文本超过 20 万字上限，请分段比对")
        return txt, label or "粘贴文本"
    if mid not in (None, "", 0):
        try:
            mid_i = int(mid)
        except Exception:
            raise HTTPException(400, "材料 ID 格式不正确")
        row = con.execute("SELECT id,name,text FROM materials WHERE id=? AND case_id=?", (mid_i, cid)).fetchone()
        if not row:
            raise HTTPException(404, "所选材料不存在或不属于当前案件")
        return row["text"] or "", label or (row["name"] or f"材料{mid_i}")
    return "", ""


def _guard_merge_pair(kf, df):
    """禁止把期限/金额/比例/账号或具体日期不同的两条记录当重复合并（防止 30日 被 90日 吞掉）。"""
    a_full = f"{kf.get('item') or ''}。{kf.get('content') or ''}"
    b_full = f"{df.get('item') or ''}。{df.get('content') or ''}"
    if clause_diff.param_conflict(a_full, b_full) or clause_diff.date_conflict(kf.get("date"), df.get("date")):
        raise HTTPException(400, "两条记录的期限/金额/比例/账号/日期关键数值不一致（如 30日 与 90日），禁止按重复合并；请保留为两条独立记录，或先修正其中一条的录入错误后再合并")


def _build_clause_report(cid, body):
    mode = str(body.get("mode") or "diff").strip()
    if mode == "register":
        txt, label = _clause_input(cid, body, "base")
        if not txt.strip():
            txt, label = _clause_input(cid, body, "target")
        if not txt.strip():
            raise HTTPException(400, "请粘贴合同文本，或选择一份已上传的合同材料")
        return clause_diff.key_terms_register(txt, label or "待审合同")
    btxt, blabel = _clause_input(cid, body, "base")
    ttxt, tlabel = _clause_input(cid, body, "target")
    if not btxt.strip() or not ttxt.strip():
        raise HTTPException(400, "两版精确比对需要同时提供「基准版本」与「对照版本」（粘贴文本或选择已上传材料各一份）")
    rep = clause_diff.clause_diff(btxt, ttxt, blabel or "基准版本", tlabel or "对照版本")
    if body.get("only_changes", True):
        rep["clauses"] = [x for x in rep["clauses"] if x["status"] != "unchanged"]
    return rep


@app.post("/api/cases/{cid}/clause-diff")
def clause_diff_api(cid: int, body: dict, user=Depends(_auth)):
    """条款精确比对 / 单份关键数字清单（纯确定性规则，不调大模型、不扣算力）。"""
    _case_owned(cid, user)
    return _build_clause_report(cid, body)


@app.post("/api/cases/{cid}/clause-diff/html")
def clause_diff_html_api(cid: int, body: dict, user=Depends(_auth)):
    """导出可保存/打印的 HTML 比对报告（完整列出全部条款，不受 only_changes 过滤影响）。"""
    _case_owned(cid, user)
    full_body = dict(body or {})
    full_body["only_changes"] = False
    rep = _build_clause_report(cid, full_body)
    html_text = clause_diff.render_html_report(rep)
    fname = "条款精确比对报告.html" if rep["mode"] == "diff" else "合同关键数字核对清单.html"
    return HTMLResponse(content=html_text, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}",
    })


@app.delete("/api/cases/{cid}/materials/{mid}")
def delete_material(cid: int, mid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    con.execute("DELETE FROM materials WHERE id=? AND case_id=?", (mid, cid))
    con.commit()
    cfp = os.path.join(_case_dir(cid), "casefile.json")
    if os.path.exists(cfp):
        try:
            _sync_material_map(cid, json.load(open(cfp, encoding="utf-8-sig")))
        except Exception:
            pass
    return {"ok": True}


# ---------- 抽取 ----------

@app.post("/api/cases/{cid}/extract")
def extract(cid: int, body: dict, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    mats = con.execute("SELECT * FROM materials WHERE case_id=? ORDER BY id", (cid,)).fetchall()
    if not mats:
        raise HTTPException(400, "先上传案件材料")
    m, base_url, api_key, billed, up_model = _resolve_llm(user, body)
    easytok = user.get("easyai_token") if billed == "easyai" else ""
    try:
        cf, pt, ct, vinfo = llm.extract_casefile(base_url, api_key, up_model,
                                                  [{"name": x["name"], "text": x["text"]} for x in mats])
    except Exception as e:
        con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,status,note,created_at) VALUES(?,?,?,?,?,?,?)",
                    (cid, user["id"], "extract", m["name"], "error", str(e)[:300], db.now()))
        con.commit()
        raise HTTPException(502, f"模型抽取失败：{e}")
    credits = 0.0 if billed == "byok" else (float((vinfo or {}).get("credits") or 0) or (pt * m["price_in"] + ct * m["price_out"]) / 1e6 * 100)
    u = dict(user)
    if billed == "local" and u["credits"] < credits:
        raise HTTPException(402, f"算力不足：本次约需 {credits:.2f}，余额 {u['credits']:.2f}")
    cf.setdefault("case", {})
    cf["case"]["title"] = cf["case"].get("title") or c["title"]
    cf = _sync_material_map(cid, cf)
    with open(os.path.join(_case_dir(cid), "casefile.json"), "w", encoding="utf-8") as fh:
        json.dump(cf, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    if billed == "local":
        _charge(u, credits, f"抽取 · {m['name']}", f"case:{cid}")
    else:
        con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                    (u["id"], 0, f"扣费 · {m['name']}", f"case:{cid}", db.now()))
        con.commit()
    con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,prompt_tokens,completion_tokens,credits,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, user["id"], "extract", m["name"], pt, ct, credits, "ok", db.now()))
    con.execute("UPDATE cases SET updated_at=? WHERE id=?", (db.now(), cid))
    con.commit()
    vstat = _vectors_rebuild(cid, cf)
    out = {"ok": True, "facts": len(cf.get("facts", [])), "credits": round(credits, 4),
           "prompt_tokens": pt, "completion_tokens": ct, "billed": billed,
           "chunks": (vinfo or {}).get("chunks", 1), "verify": {"unverified": (vinfo or {}).get("unverified", 0),
                                                                "problems": (vinfo or {}).get("problems", 0)},
           "vectors": vstat}
    if billed == "easyai":
        info = _easyai_me(easytok)
        if info:
            out["easyai_balance"] = info.get("balance")
    return out


@app.post("/api/cases/{cid}/analyze")
def analyze_case(cid: int, body: dict, user=Depends(_auth)):
    """对已有底稿做二次推理：补全 claims / issues / relations（同样按模型 token 计费）。"""
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    cfp = os.path.join(_case_dir(cid), "casefile.json")
    if not os.path.exists(cfp):
        raise HTTPException(400, "先做事实抽取或保存底稿")
    cf = json.load(open(cfp, encoding="utf-8-sig"))
    if not (cf.get("facts") or []):
        raise HTTPException(400, "底稿里没有事实，先抽取事实")
    m, base_url, api_key, billed, up_model = _resolve_llm(user, body)
    easytok = user.get("easyai_token") if billed == "easyai" else ""
    hints = _vector_hints(cid, cf, ecfg=usercfg.embed_cfg(user["id"]))
    try:
        data, pt, ct, ainfo = llm.analyze_casefile(base_url, api_key, up_model, cf, hints=hints)
    except Exception as e:
        con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,status,note,created_at) VALUES(?,?,?,?,?,?,?)",
                    (cid, user["id"], "analyze", m["name"], "error", str(e)[:300], db.now()))
        con.commit()
        raise HTTPException(502, f"模型分析失败：{e}")
    credits = 0.0 if billed == "byok" else (float((ainfo or {}).get("credits") or 0) or (pt * m["price_in"] + ct * m["price_out"]) / 1e6 * 100)
    if billed == "local" and (user.get("credits") or 0) < credits:
        raise HTTPException(402, f"算力不足：本次约需 {credits:.2f}，余额 {user.get('credits', 0):.2f}")
    cf["claims"] = data.get("claims") or []
    cf["issues"] = data.get("issues") or []
    cf["relations"] = data.get("relations") or []
    _mrows = con.execute("SELECT name,text FROM materials WHERE case_id=? ORDER BY id", (cid,)).fetchall()
    _mats4filter = [{"name": r["name"], "text": r["text"]} for r in _mrows]
    _th = llm._find_theme_material(_mats4filter)
    if _th and _th[0] == 0 and _th[1] < len(_mats4filter):
        llm.filter_claims_by_theme(cf, str(_mats4filter[_th[1]]["text"] or ""))
    for p in (ainfo or {}).get("problems_list") or []:
        cf.setdefault("uncertainties", [])
        if p not in cf["uncertainties"]:
            cf["uncertainties"].append(p)
    if data.get("note"):
        cf.setdefault("uncertainties", [])
        note = "（争点分析）" + str(data["note"])
        if note not in cf["uncertainties"]:
            cf["uncertainties"].append(note)
    cf = _sync_material_map(cid, cf)
    with open(cfp, "w", encoding="utf-8") as fh:
        json.dump(cf, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    if billed == "local":
        _charge(dict(user), credits, f"争点分析 · {m['name']}", f"case:{cid}")
    else:
        con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                    (user["id"], 0, f"扣费 · 争点分析 · {m['name']}", f"case:{cid}", db.now()))
        con.commit()
    con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,prompt_tokens,completion_tokens,credits,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, user["id"], "analyze", m["name"], pt, ct, credits, "ok", db.now()))
    con.execute("UPDATE cases SET updated_at=? WHERE id=?", (db.now(), cid))
    con.commit()
    out = {"ok": True, "claims": len(cf["claims"]), "issues": len(cf["issues"]), "relations": len(cf["relations"]),
           "hints": len(hints),
           "credits": round(credits, 4), "prompt_tokens": pt, "completion_tokens": ct, "billed": billed,
           "note": data.get("note") or "", "verify": {"problems": (ainfo or {}).get("problems", 0)}}
    if billed == "easyai":
        info = _easyai_me(easytok)
        if info:
            out["easyai_balance"] = info.get("balance")
    return out


# ---------- AI 对话修订底稿 ----------

def _chat_file(cid):
    return os.path.join(_case_dir(cid), "chat.json")


def _chat_load(cid):
    p = _chat_file(cid)
    if not os.path.exists(p):
        return []
    try:
        v = json.load(open(p, encoding="utf-8"))
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _chat_save(cid, msgs):
    with open(_chat_file(cid), "w", encoding="utf-8") as fh:
        json.dump(msgs[-200:], fh, ensure_ascii=False, indent=2)
        fh.write("\n")


@app.get("/api/cases/{cid}/chat")
def get_chat(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    return {"messages": _chat_load(cid)}


@app.delete("/api/cases/{cid}/chat")
def clear_chat(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    _chat_save(cid, [])
    return {"ok": True}


@app.post("/api/cases/{cid}/chat")
def send_chat(cid: int, body: dict, user=Depends(_auth)):
    """AI 对话修订底稿：模型只回 {reply, ops}，服务端校验 ops 后落盘（与抽取/分析同一套计费）。"""
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    cfp = os.path.join(_case_dir(cid), "casefile.json")
    if not os.path.exists(cfp):
        raise HTTPException(400, "先做事实抽取或保存底稿")
    cf = json.load(open(cfp, encoding="utf-8-sig"))
    msg = str((body or {}).get("message") or "").strip()
    if not msg:
        raise HTTPException(400, "先说一句要改什么")
    m, base_url, api_key, billed, up_model = _resolve_llm(user, body)
    easytok = user.get("easyai_token") if billed == "easyai" else ""
    history = _chat_load(cid)
    try:
        data, pt, ct, cr = llm.edit_casefile(base_url, api_key, up_model, cf, history, msg)
    except Exception as e:  # noqa: BLE001
        con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,status,note,created_at) VALUES(?,?,?,?,?,?,?)",
                    (cid, user["id"], "chat", m["name"], "error", str(e)[:300], db.now()))
        con.commit()
        raise HTTPException(502, f"模型修订失败：{e}")
    credits = 0.0 if billed == "byok" else (float(cr or 0) or (pt * m["price_in"] + ct * m["price_out"]) / 1e6 * 100)
    if billed == "local" and (user.get("credits") or 0) < credits:
        raise HTTPException(402, f"算力不足：本次约需 {credits:.2f}，余额 {user.get('credits', 0):.2f}")
    applied, skipped, touched = llm.apply_ops(cf, data.get("ops") or [])
    if touched:
        mats = con.execute("SELECT name,text FROM materials WHERE case_id=? ORDER BY id", (cid,)).fetchall()
        probs = llm.verify_casefile(cf, [{"name": x["name"], "text": x["text"]} for x in mats], check_quotes=True)
        cf.setdefault("uncertainties", [])
        for p in probs:
            if p not in cf["uncertainties"]:
                cf["uncertainties"].append(p)
    cf = _sync_material_map(cid, cf)
    with open(cfp, "w", encoding="utf-8") as fh:
        json.dump(cf, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    if billed == "local":
        _charge(dict(user), credits, f"AI 修订 · {m['name']}", f"case:{cid}")
    else:
        con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                    (user["id"], 0, f"扣费 · AI 修订 · {m['name']}", f"case:{cid}", db.now()))
        con.commit()
    con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,prompt_tokens,completion_tokens,credits,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, user["id"], "chat", m["name"], pt, ct, credits, "ok", db.now()))
    con.execute("UPDATE cases SET updated_at=? WHERE id=?", (db.now(), cid))
    con.commit()
    reply = str(data.get("reply") or "").strip() or "（模型没有说明改了什么）"
    now = db.now()
    history.append({"role": "user", "content": msg, "ts": now})
    history.append({"role": "assistant", "content": reply, "ts": now, "applied": applied, "skipped": skipped})
    _chat_save(cid, history)
    out = {"reply": reply, "applied": applied, "skipped": skipped, "credits": round(credits, 4),
           "prompt_tokens": pt, "completion_tokens": ct, "billed": billed, "casefile": cf}
    if billed == "easyai":
        info = _easyai_me(easytok)
        if info:
            out["easyai_balance"] = info.get("balance")
    return out


@app.put("/api/cases/{cid}/casefile")
def put_casefile(cid: int, body: dict, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    cf = body.get("casefile") or {}
    if not isinstance(cf.get("facts"), list):
        raise HTTPException(400, "casefile.facts 必须是数组")
    cf = _sync_material_map(cid, cf)
    with open(os.path.join(_case_dir(cid), "casefile.json"), "w", encoding="utf-8") as fh:
        json.dump(cf, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    _vectors_rebuild(cid, cf)
    return {"ok": True, "facts": len(cf["facts"])}


# ---------- 生成 ----------

@app.get("/api/cases/{cid}/decisions")
def get_decisions(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    p = os.path.join(_case_dir(cid), "decisions.json")
    try:
        return {"decisions": json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}}
    except Exception:
        return {"decisions": {}}


@app.post("/api/cases/{cid}/decisions")
def post_decision(cid: int, body: dict, user=Depends(_auth)):
    """看板「待审」裁决落库：key=事实号#待审类型，value=确认|存疑|待补（空值=撤销）。"""
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    k = str(body.get("key") or "").strip()[:200]
    v = str(body.get("value") or "").strip()[:20]
    if not k:
        raise HTTPException(400, "缺少 key")
    p = os.path.join(_case_dir(cid), "decisions.json")
    data = {}
    if os.path.exists(p):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            data = {}
    if v:
        data[k] = v
    else:
        data.pop(k, None)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    return {"ok": True, "count": len(data)}


@app.get("/api/cases/{cid}/default_docs")
def default_docs(cid: int, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    return {"docs": docgen.DOMAINS[c["domain"]]["docs"]}


@app.post("/api/cases/{cid}/build")
def build_docs(cid: int, body: dict, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    cfp = os.path.join(_case_dir(cid), "casefile.json")
    if not os.path.exists(cfp):
        raise HTTPException(400, "先做事实抽取，或手工保存事实底稿")
    docs = list(body.get("docs") or docgen.DOMAINS[c["domain"]]["docs"])
    # 看板里的「时间轴图」读同目录的 时间轴-摘要.png / 时间轴-溯源索引.docx，生成看板时连带出
    if "board" in docs and "timeline_summary" not in docs:
        docs.append("timeline_summary")
    try:
        _cf_now = json.load(open(cfp, encoding="utf-8-sig"))
        _before = json.dumps(_cf_now, ensure_ascii=False, sort_keys=True)
        _cf_now = _sync_material_map(cid, _cf_now)
        if json.dumps(_cf_now, ensure_ascii=False, sort_keys=True) != _before:
            with open(cfp, "w", encoding="utf-8") as fh:
                json.dump(_cf_now, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
    except Exception:
        pass
    # 重新归一化输入，保证 digest 可复现
    tmp = os.path.join(_case_dir(cid), ".build-tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    try:
        os.remove(os.path.join(_case_dir(cid), "casefile.json.norm"))
    except OSError:
        pass
    files, warns = docgen.build(_case_dir(cid), c["domain"], docs, tmp)
    for fn in files:
        if fn.endswith((".docx", ".xlsx", ".pptx")):
            normalize_ooxml(os.path.join(tmp, fn), 1767225600)
    material = {"case_id": cid, "domain": c["domain"], "docs": docs,
                "files": [{"path": f, "sha256": _sha256(os.path.join(tmp, f))} for f in sorted(files)],
                "casefile_sha256": _sha256(cfp)}
    digest = hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    bdir = os.path.join(_case_dir(cid), "build", f"case{cid}-{digest[:12]}")
    shutil.rmtree(bdir, ignore_errors=True)
    os.makedirs(bdir, exist_ok=True)
    for fn in files:
        shutil.move(os.path.join(tmp, fn), os.path.join(bdir, fn))
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"digest": digest, "domain": c["domain"], "docs": docs,
                   "outputs": material["files"], "warnings": warns}, fh, ensure_ascii=False, indent=2)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"ok": True, "digest": digest, "dir": os.path.basename(bdir), "files": files, "warnings": warns}


# ---------- AI 任务（后台进度面板） ----------
# 前端点「抽取 / 提炼 / 生成」→ POST /api/cases/{cid}/tasks 拿 task_id → 轮询 /api/tasks/{tid}。
# 只给「大概百分比 + 当前在做什么」，不给内部细节；LLM 期间按时间估算，生成文书按件推进。

TASK_TITLES = {"extract": "智能抽取事实", "analyze": "提炼争点与关系", "build": "生成文书"}
_LLM_STEPS = {
    "extract": [(0, "正在通读材料…"), (14, "模型正在抽取事实…"), (62, "模型还在整理结果…"), (86, "正在写入底稿…")],
    "analyze": [(0, "正在通读底稿…"), (14, "模型正在提炼争点…"), (62, "模型还在整理结果…"), (86, "正在写入底稿…")],
}


_CHUNK_PROG = {}   # tid -> (done, total)：多块抽取时按真实块数推进（ticker 只做单块时的时间估算）


def _extract_hook(tid):
    def cb(done, total, label):
        _CHUNK_PROG[tid] = (done, total)
        if total > 1:
            pct = 5 + 80 * (done / max(total, 1))
            step = (f"正在抽取第 {done}/{total} 段材料…" if done else f"正在通读 {total} 段材料…")
            taskstore.update(tid, pct=round(pct, 1), step=step)
    return cb


def _llm_ticker(tid, kind):
    """LLM 单次调用期间：按时间估算推进（封顶 85%），并把 step 换成含糊的一句。
    多块抽取（total>1）时改用真实块进度，不做时间估算。"""
    t0 = time.time()
    steps = _LLM_STEPS.get(kind, [(0, "模型正在处理…")])
    while True:
        t = taskstore.get(tid)
        if not t or t["status"] != "running" or t.get("cancel"):
            return
        prog = _CHUNK_PROG.get(tid)
        if prog and prog[1] > 1:
            done, total = prog
            taskstore.update(tid, pct=round(5 + 80 * (done / total), 1),
                             step=(f"正在抽取第 {max(done, 1)}/{total} 段材料…" if done else f"正在通读 {total} 段材料…"))
            time.sleep(0.8)
            continue
        el = time.time() - t0
        pct = 8 + 77 * (1 - math.exp(-el / 22.0))
        step = steps[0][1]
        for th, txt in steps:
            if pct >= th:
                step = txt
        taskstore.update(tid, pct=round(pct, 1), step=step)
        time.sleep(0.8)


def _build_hook(tid):
    def cb(done, total, label):
        if taskstore.is_cancelled(tid):
            raise docgen.BuildCancelled()
        pct = 4 + 88 * (done / max(total, 1))
        taskstore.update(tid, pct=round(pct, 1), step=f"正在生成：{label}…")
    return cb


def _spawn_task(cid, kind, user, fn):
    tid = taskstore.create(kind, TASK_TITLES[kind], cid, user["id"])

    def run():
        try:
            if kind == "build":
                docgen.set_progress_hook(_build_hook(tid))
            else:
                if kind == "extract":
                    llm.set_progress_hook(_extract_hook(tid))
                threading.Thread(target=_llm_ticker, args=(tid, kind), daemon=True).start()
            out = fn()
            if taskstore.is_cancelled(tid):
                note = "已停止等待（模型返回后底稿已照常写入）" if kind != "build" else "已停止"
                taskstore.finish(tid, cancelled=True, note=note)
            else:
                taskstore.finish(tid, result=out)
        except docgen.BuildCancelled:
            taskstore.finish(tid, cancelled=True, note="已停止（已生成的文书不落盘）")
        except HTTPException as e:
            taskstore.finish(tid, error=e.detail)
        except Exception as e:  # noqa: BLE001
            taskstore.finish(tid, error=str(e))
        finally:
            docgen.set_progress_hook(None)
            llm.set_progress_hook(None)
            _CHUNK_PROG.pop(tid, None)

    threading.Thread(target=run, daemon=True).start()
    return tid


@app.post("/api/cases/{cid}/tasks")
def create_task(cid: int, body: dict, user=Depends(_auth)):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    kind = (body or {}).get("kind")
    if kind not in TASK_TITLES:
        raise HTTPException(400, "kind 只能是 extract / analyze / build")
    u = dict(user)
    if kind == "extract":
        fn = lambda: extract(cid, body, user=u)            # noqa: E731
    elif kind == "analyze":
        fn = lambda: analyze_case(cid, body, user=u)       # noqa: E731
    else:
        fn = lambda: build_docs(cid, body, user=u)         # noqa: E731
    tid = _spawn_task(cid, kind, u, fn)
    return taskstore.snapshot(tid)


@app.get("/api/tasks/{tid}")
def get_task(tid: str, user=Depends(_auth)):
    t = taskstore.get(tid)
    if not t:
        raise HTTPException(404, "任务不存在或已过期")
    if t["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(403, "不是你的任务")
    return taskstore.snapshot(tid)


@app.post("/api/tasks/{tid}/cancel")
def cancel_task(tid: str, user=Depends(_auth)):
    t = taskstore.get(tid)
    if not t:
        raise HTTPException(404, "任务不存在或已过期")
    if t["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(403, "不是你的任务")
    taskstore.cancel(tid)
    return taskstore.snapshot(tid)


def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


@app.get("/api/cases/{cid}/download/{bdir}/{fname}")
def download(cid: int, bdir: str, fname: str, inline: int = 0, user=Depends(_auth)):
    _case_owned(cid, user)
    p = os.path.join(_case_dir(cid), "build", os.path.basename(bdir), os.path.basename(fname))
    if not os.path.exists(p):
        raise HTTPException(404, "文件不存在")
    if inline:
        # 内嵌预览（看板 HTML）：不要 Content-Disposition: attachment，否则 iframe 不渲染
        mt = "text/html; charset=utf-8" if fname.lower().endswith((".html", ".htm")) else None
        return FileResponse(p, media_type=mt)
    return FileResponse(p, filename=fname)


@app.get("/api/cases/{cid}/preview/{bdir}/{fname}", response_class=HTMLResponse)
def preview_file(cid: int, bdir: str, fname: str, request: Request, token: Optional[str] = Query(None),
                 user=Depends(_auth)):
    """产物预览页（docx/xlsx/pptx/svg/png/html/json）：现场读产物转 HTML，不改文件。"""
    _case_owned(cid, user)
    p = os.path.join(_case_dir(cid), "build", os.path.basename(bdir), os.path.basename(fname))
    if not os.path.exists(p):
        raise HTTPException(404, "文件不存在")
    # 预览页在 /api/cases/{cid}/preview/{bdir}/{fname}，下载在 /api/cases/{cid}/download/{bdir}/{fname}：
    # 用相对路径（../../download/...），前面挂不挂 /lawdoc 前缀都能解析（nginx 会把前缀剥掉）
    bb, fn = os.path.basename(bdir), os.path.basename(fname)
    tok = quote(token or "")

    def _dl(name):
        return f"../../download/{quote(bb)}/{quote(name)}?token={tok}"

    rel = _dl(fn)
    # 同目录同名兄弟文件（.svg / .png）：drawio、vsdx、图片型 pptx 这类不能直接渲染的用它兜底
    # 两种找法：同名加后缀（时间轴-摘要.drawio → 时间轴-摘要.drawio.svg）与同 stem 换后缀（…pptx → …png）
    stem = os.path.splitext(fn)[0]
    sib = {}
    for suf in (".svg", ".png"):
        for cand in (fn + suf, stem + suf):
            if os.path.exists(os.path.join(os.path.dirname(p), cand)):
                sib[suf] = _dl(cand)
                break
    import preview as _preview
    return HTMLResponse(_preview.render(p, fn, rel, rel + "&inline=1", sibling=sib))


@app.get("/api/cases/{cid}/download_all/{bdir}")
def download_all(cid: int, bdir: str, user=Depends(_auth)):
    _case_owned(cid, user)
    d = os.path.join(_case_dir(cid), "build", os.path.basename(bdir))
    if not os.path.isdir(d):
        raise HTTPException(404, "不存在")
    zp = os.path.join(_case_dir(cid), f".download-{os.path.basename(bdir)}.zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in sorted(os.listdir(d)):
            if fn in ("manifest.json",):
                continue
            z.write(os.path.join(d, fn), fn)
    return FileResponse(zp, filename=f"{bdir}.zip", media_type="application/zip")


# ---------- 算力 / 用量 ----------

# ---------- 向量侧车：候选召回（只提示，不改底稿） ----------

def _case_owned(cid, user):
    c = con.execute("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"])).fetchone()
    if not c:
        raise HTTPException(404, "案件不存在")
    return c


def _casefile_of(cid):
    p = os.path.join(_case_dir(cid), "casefile.json")
    if not os.path.exists(p):
        raise HTTPException(400, "先做事实抽取或保存底稿")
    return json.load(open(p, encoding="utf-8-sig"))


@app.get("/api/cases/{cid}/vectors")
def vectors_status(cid: int, user=Depends(_auth)):
    _case_owned(cid, user)
    return vectors.status(cid, ecfg=_embed_cfg_for_case(cid))


@app.post("/api/cases/{cid}/vectors")
def vectors_rebuild(cid: int, user=Depends(_auth)):
    _case_owned(cid, user)
    cf = _casefile_of(cid)
    return _vectors_rebuild(cid, cf)


@app.get("/api/cases/{cid}/vectors/locate/{fid}")
def vectors_locate(cid: int, fid: str, k: int = 3, user=Depends(_auth)):
    """事实 → 最像的材料片段（原文定位候选，人工确认）。"""
    _case_owned(cid, user)
    return {"fid": fid, "candidates": vectors.locate(cid, fid, k=k, ecfg=_embed_cfg_for_case(cid))}


@app.get("/api/cases/{cid}/vectors/similar/{fid}")
def vectors_similar(cid: int, fid: str, k: int = 5, user=Depends(_auth)):
    """事实 → 相似事实（重复/同源候选，不自动合并）。"""
    _case_owned(cid, user)
    return {"fid": fid, "candidates": vectors.similar(cid, fid, k=k, ecfg=_embed_cfg_for_case(cid))}


@app.get("/api/cases/{cid}/vectors/dups")
def vectors_dups(cid: int, thr: float = 0.80, user=Depends(_auth)):
    """疑似重复的事实对（同一件事在不同材料里各抽了一条），只列出来给人工确认。"""
    _case_owned(cid, user)
    cf = _casefile_of(cid)
    fm = {f.get("fid"): f for f in (cf.get("facts") or [])}
    judged = {}
    vpath = os.path.join(_case_dir(cid), "vectors.json")
    if os.path.exists(vpath):
        try:
            judged = (json.load(open(vpath, encoding="utf-8")).get("judged") or {})
        except Exception:
            judged = {}
    pairs = []
    for p in vectors.dups(cid, thr=thr, ecfg=_embed_cfg_for_case(cid)):
        fa, fb = fm.get(p["a"]) or {}, fm.get(p["b"]) or {}
        if not fa or not fb:
            continue
        j = judged.get(f"{p['a']}|{p['b']}") or {}
        p = {**p, "same": j.get("same"), "why": j.get("why") or ""}
        pairs.append({**p,
                      "a_item": fa.get("item") or "", "a_date": fa.get("date") or "", "a_mid": fa.get("mid") or "",
                      "a_content": (fa.get("content") or "")[:200],
                      "b_item": fb.get("item") or "", "b_date": fb.get("date") or "", "b_mid": fb.get("mid") or "",
                      "b_content": (fb.get("content") or "")[:200]})
    return {"thr": thr, "pairs": pairs}


@app.post("/api/cases/{cid}/vectors/dups/judge")
def vectors_dups_judge(cid: int, body: dict, user=Depends(_auth)):
    """让模型逐对判定疑似重复（宁缺勿滥：拿不准判不同）。结果写进 vectors.json 的 judged，
    看板据此只给「同一事实」的合并按钮。按模型 token 计费（走 EasyAI 登录态则扣 EasyAI 余额）。"""
    _case_owned(cid, user)
    m, base_url, api_key, billed, up_model = _resolve_llm(user, body)
    easytok = user.get("easyai_token") if billed == "easyai" else ""
    cf = _casefile_of(cid)
    ecfg = usercfg.embed_cfg(user["id"])
    thr = float(body.get("thr") or 0.80)
    pairs = vectors.dups(cid, thr=thr, ecfg=ecfg)
    if not pairs:
        return {"ok": True, "judged": 0, "same": 0, "different": 0, "credits": 0}
    # 已判过且内容没变的对不再花钱（内容指纹变了才重判；force=true 可强制全判）
    vpath0 = os.path.join(_case_dir(cid), "vectors.json")
    old_judged = {}
    if os.path.exists(vpath0):
        try:
            old_judged = (json.load(open(vpath0, encoding="utf-8")).get("judged") or {})
        except Exception:
            old_judged = {}
    fm = {f.get("fid"): f for f in (cf.get("facts") or [])}
    todo = []
    for p in pairs:
        sig = vectors.pair_sig(fm.get(p["a"]) or {}, fm.get(p["b"]) or {})
        j = old_judged.get(f"{p['a']}|{p['b']}")
        if j and j.get("sig") == sig and not body.get("force"):
            continue
        todo.append(p)
    if not todo:
        return {"ok": True, "judged": 0, "same": 0, "different": 0, "cached": len(pairs), "credits": 0}
    try:
        res, pt, ct, cr = vectors.judge_dups(cid, cf, base_url, api_key, up_model, pairs=todo, ecfg=ecfg)
    except Exception as e:
        raise HTTPException(502, f"模型判定失败：{e}")
    credits = 0.0 if billed == "byok" else (float(cr or 0) or (pt * m["price_in"] + ct * m["price_out"]) / 1e6 * 100)
    if billed == "local" and (user.get("credits") or 0) < credits:
        raise HTTPException(402, f"算力不足：本次约需 {credits:.2f}，余额 {user.get('credits', 0):.2f}")
    vpath = os.path.join(_case_dir(cid), "vectors.json")
    side = {}
    if os.path.exists(vpath):
        try:
            side = json.load(open(vpath, encoding="utf-8"))
        except Exception:
            side = {}
    judged = side.get("judged") or {}
    for x in res:
        judged[f"{x['a']}|{x['b']}"] = {"same": x["same"], "why": x["why"] or "", "at": db.now(),
                                         "sig": vectors.pair_sig(fm.get(x["a"]) or {}, fm.get(x["b"]) or {})}
    side["judged"] = judged
    side["judged_at"] = db.now()
    for p in side.get("dups") or []:
        j = judged.get(f"{p['a']}|{p['b']}")
        if j:
            p["same"], p["why"] = j.get("same"), j.get("why") or ""
    with open(vpath, "w", encoding="utf-8") as fh:
        json.dump(side, fh, ensure_ascii=False, indent=1)
    if billed == "local":
        _charge(dict(user), credits, f"疑似重复判定 · {m['name']}", f"case:{cid}")
    else:
        con.execute("INSERT INTO ledger(user_id,delta,reason,ref,created_at) VALUES(?,?,?,?,?)",
                    (user["id"], 0, f"扣费 · 疑似重复判定 · {m['name']}", f"case:{cid}", db.now()))
        con.commit()
    con.execute("INSERT INTO runs(case_id,user_id,kind,model_name,prompt_tokens,completion_tokens,credits,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, user["id"], "dups_judge", m["name"], pt, ct, credits, "ok", db.now()))
    con.execute("UPDATE cases SET updated_at=? WHERE id=?", (db.now(), cid))
    con.commit()
    out = {"ok": True, "judged": len(res), "cached": len(pairs) - len(todo),
           "same": sum(1 for x in res if x.get("same") is True),
           "different": sum(1 for x in res if x.get("same") is False),
           "unknown": sum(1 for x in res if x.get("same") is None),
           "credits": round(credits, 4), "prompt_tokens": pt, "completion_tokens": ct, "billed": billed}
    if billed == "easyai":
        info = _easyai_me(easytok)
        if info:
            out["easyai_balance"] = info.get("balance")
    return out


@app.post("/api/cases/{cid}/vectors/merge")
def vectors_merge(cid: int, body: dict, user=Depends(_auth)):
    """人工确认的重复合并：把 drop 并入 keep。
    drop 的原文整条挪到 keep.merged（照录不丢），争点/关系的引用改指 keep，记一条 uncertainty。"""
    _case_owned(cid, user)
    keep, drop = (body.get("keep") or "").strip(), (body.get("drop") or "").strip()
    if not keep or not drop or keep == drop:
        raise HTTPException(400, "keep / drop 不合法")
    cfp = os.path.join(_case_dir(cid), "casefile.json")
    if not os.path.exists(cfp):
        raise HTTPException(400, "先做事实抽取或保存底稿")
    cf = json.load(open(cfp, encoding="utf-8-sig"))
    facts = cf.get("facts") or []
    fm = {f.get("fid"): f for f in facts}
    if keep not in fm or drop not in fm:
        raise HTTPException(404, "事实编号不存在")
    kf, df = fm[keep], fm[drop]
    _guard_merge_pair(kf, df)
    kf.setdefault("merged", []).append({k: df.get(k) for k in
                                        ("fid", "date", "item", "content", "mid", "locator", "evidence_no", "evidence_status")})
    cf["facts"] = [f for f in facts if f.get("fid") != drop]
    for it in (cf.get("issues") or []):
        seen = []
        for x in (it.get("fact_fids") or []):
            x = keep if x == drop else x
            if x not in seen:
                seen.append(x)
        if it.get("fact_fids") is not None:
            it["fact_fids"] = seen
    for r in (cf.get("relations") or []):
        if not isinstance(r, dict):
            continue
        for k, v in list(r.items()):
            if isinstance(v, list):
                r[k] = [keep if x == drop else x for x in v]
            elif v == drop:
                r[k] = keep
    note = f"［合并］{drop} 并入 {keep}（疑似重复，人工确认；原文留在 {keep}.merged）"
    cf.setdefault("uncertainties", [])
    if note not in cf["uncertainties"]:
        cf["uncertainties"].append(note)
    with open(cfp, "w", encoding="utf-8") as fh:
        json.dump(cf, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    _vectors_rebuild(cid, cf)
    return {"ok": True, "keep": keep, "drop": drop, "facts": len(cf["facts"])}


@app.get("/api/cases/{cid}/vectors/issue/{iid}")
def vectors_issue(cid: int, iid: str, k: int = 8, user=Depends(_auth)):
    """争点 → 候选事实（带召回理由）。"""
    _case_owned(cid, user)
    cf = _casefile_of(cid)
    it = next((x for x in (cf.get("issues") or []) if x.get("iid") == iid), None)
    if not it:
        raise HTTPException(404, "没有这个争点")
    return {"iid": iid, "candidates": vectors.issue_candidates(cid, it, k=k, cf=cf, ecfg=_embed_cfg_for_case(cid))}


@app.get("/api/credits")
def credits(user=Depends(_auth)):
    u = con.execute("SELECT credits FROM users WHERE id=?", (user["id"],)).fetchone()
    led = [dict(r) for r in con.execute("SELECT * FROM ledger WHERE user_id=? ORDER BY id DESC LIMIT 50", (user["id"],))]
    runs = [dict(r) for r in con.execute("SELECT * FROM runs WHERE user_id=? ORDER BY id DESC LIMIT 20", (user["id"],))]
    return {"credits": u["credits"], "ledger": led, "runs": runs,
            "price_note": "算力：1 算力 = ¥0.01；按所选模型输入/输出 token × 单价计费（单价单位 ¥/百万 token）"}


@app.post("/api/credits/topup")
def topup(body: dict, user=Depends(_auth)):
    """管理员加算力；或用户用兑换码（支持 'REDEEM:<code>' 简单机制）。"""
    amount = float(body.get("amount", 0))
    if amount <= 0:
        raise HTTPException(400, "amount 必须为正")
    target = body.get("username")
    if target:
        if user["role"] != "admin":
            raise HTTPException(403, "需要管理员")
        u = con.execute("SELECT * FROM users WHERE username=?", (target,)).fetchone()
        if not u:
            raise HTTPException(404, "用户不存在")
        con.execute("UPDATE users SET credits=credits+? WHERE id=?", (amount, u["id"]))
        con.execute("INSERT INTO ledger(user_id,delta,reason,created_at) VALUES(?,?,?,?)",
                    (u["id"], amount, "管理员充值", db.now()))
        con.commit()
        return {"ok": True, "username": target, "credits": u["credits"] + amount}
    raise HTTPException(400, "不支持自助充值，请联系管理员为账号充值算力")


@app.post("/api/admin/set_role")
def set_role(body: dict, user=Depends(_auth)):
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员")
    con.execute("UPDATE users SET role=? WHERE username=?", (body.get("role", "user"), body.get("username")))
    con.commit()
    return {"ok": True}
