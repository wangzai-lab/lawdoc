#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信服务号扫码登录（走易佳智点的 wechatauth 通道）。

流程（与易佳智点登录页的「微信公众号登录」同一套）：
1. GET  {EASYAI_API}/wechatauth/getQrcodeTicket → {ticket, scene_str}
2. 前端展示 https://mp.weixin.qq.com/cgi-bin/showqrcode?ticket=...，用户微信扫码并关注服务号
3. 后台用原始 WebSocket 连 {EASYAI_WS}?channel=login&client_id=<scene_str>：
   session.challenge → 发 {"type":"session.initialize"} → session.ready → 等 {"type":"login_success","data":{scene_str, login_ticket}}
4. POST {EASYAI_API}/wechatauth/ticket/exchange {ticket: login_ticket, scene_str} → EasyAI 登录 token
5. 法墨再用该 token 走 /api/auth/sso 换自己的 token（main.py 里做）
"""
import json
import os
import threading
import time
import uuid

import httpx

import re
from urllib.parse import urlparse

EASYAI_API = os.environ.get("LAWDOC_EASYAI_API", "").rstrip("/")


def _origin() -> str:
    if not EASYAI_API:
        return ""
    u = urlparse(EASYAI_API)
    return f"{u.scheme}://{u.netloc}" if u.netloc else EASYAI_API


def _ws_url() -> str:
    if os.environ.get("LAWDOC_EASYAI_WS"):
        return os.environ["LAWDOC_EASYAI_WS"].rstrip("/")
    o = _origin()
    if not o:
        return ""
    o = re.sub(r"^https://", "wss://", o)
    o = re.sub(r"^http://", "ws://", o)
    return o + "/socket.io"

_SESSIONS = {}
_LOCK = threading.Lock()
TTL = 300        # 二维码有效期（前端按 5 分钟提示）
KEEP = 900       # 会话保留时长（GC）


def _gc():
    now = time.time()
    for k in [k for k, v in _SESSIONS.items() if now - v["created"] > KEEP]:
        _SESSIONS.pop(k, None)


def _headers(device_id):
    """易佳智点把「微信登录尝试」绑在浏览器设备号上（X-Device-Id），出票与换票必须同一个号。"""
    return {"X-Device-Id": device_id,
            "X-Browser-Fingerprint": device_id.replace("-", ""),
            "Origin": _origin(),
            "Referer": _origin() + "/login"}


def create_session():
    """要一张新的服务号二维码票据，并在后台开 WS 等扫码事件。返回 session dict。"""
    if not EASYAI_API:
        raise RuntimeError("未配置外部登录网关（LAWDOC_EASYAI_API 为空）")
    device_id = str(uuid.uuid4())
    r = httpx.get(EASYAI_API + "/wechatauth/getQrcodeTicket", timeout=15, headers=_headers(device_id))
    r.raise_for_status()
    j = r.json()
    ticket = j.get("ticket") or ""
    scene = j.get("scene_str") or ""
    if not ticket or not scene:
        raise RuntimeError("易佳智点没返回二维码票据")
    sess = {"scene": scene,
            "qr": "https://mp.weixin.qq.com/cgi-bin/showqrcode?ticket=" + ticket,
            "status": "waiting", "created": time.time(), "error": None,
            "easyai_token": None, "device_id": device_id}
    with _LOCK:
        _gc()
        _SESSIONS[scene] = sess
    threading.Thread(target=_watch, args=(scene,), daemon=True).start()
    return sess


def _watch(scene):
    sess = _SESSIONS.get(scene)
    if not sess:
        return
    try:
        from websockets.sync.client import connect
    except Exception as e:  # pragma: no cover
        sess["status"] = "error"
        sess["error"] = f"服务端缺 websockets 依赖：{e}"
        return
    url = f"{_ws_url()}?channel=login&client_id={scene}"
    try:
        with connect(url, open_timeout=15, close_timeout=2) as ws:
            deadline = time.time() + TTL
            while time.time() < deadline and sess["status"] == "waiting":
                try:
                    msg = ws.recv(timeout=1.5)
                except TimeoutError:
                    continue
                except Exception:
                    break
                try:
                    j = json.loads(msg)
                except Exception:
                    continue
                t = j.get("type")
                if t == "session.challenge":
                    ws.send(json.dumps({"type": "session.initialize"}))
                elif t == "session.initialized":
                    if j.get("authRequired"):
                        ws.send(json.dumps({"type": "session.authenticate", "method": "none", "credential": ""}))
                elif t == "login_success":
                    data = j.get("data") or {}
                    if data.get("scene_str") and data.get("scene_str") != scene:
                        continue
                    _exchange(scene, data.get("login_ticket") or "")
                    return
        if sess["status"] == "waiting":
            sess["status"] = "expired"
    except Exception as e:  # noqa: BLE001
        if sess["status"] == "waiting":
            sess["status"] = "error"
            sess["error"] = f"等待微信扫码出错：{e}"


def _exchange(scene, login_ticket):
    sess = _SESSIONS.get(scene)
    if not sess:
        return
    if not login_ticket:
        sess["status"] = "error"
        sess["error"] = "扫码事件里没有票据"
        return
    try:
        r = httpx.post(EASYAI_API + "/wechatauth/ticket/exchange",
                       json={"ticket": login_ticket, "scene_str": scene}, timeout=20,
                       headers=_headers(sess.get("device_id") or ""))
        try:
            j = r.json()
        except Exception:
            j = {}
        if r.status_code >= 400 or j.get("status") != "success":
            raise RuntimeError((j.get("message") or f"HTTP {r.status_code}") + f"（{r.text[:160]}）")
        d = j.get("data") or {}
        tok = (d.get("token") or d.get("access_token") or d.get("refresh_token")
               or ((d.get("user") or {}).get("token") if isinstance(d.get("user"), dict) else "") or "")
        if not tok:
            raise RuntimeError("换票成功但没拿到登录 token")
        sess["easyai_token"] = tok
        sess["status"] = "ok"
    except Exception as e:  # noqa: BLE001
        sess["status"] = "error"
        sess["error"] = f"换取登录态失败：{e}"


def get_session(scene):
    return _SESSIONS.get(scene)


def pop_session(scene):
    with _LOCK:
        return _SESSIONS.pop(scene, None)
