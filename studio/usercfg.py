#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用户级模型配置（BYOK）与向量（embed）配置。

优先级：
  LLM   ：用户自带模型（user_ai_config.llm_*） > 系统 models 表 / 易佳智点登录态
          —— 通过「模型设置」保存后，模型下拉多出一项「我的大模型」，选中即走用户自己的 key，不扣平台算力。
  embed ：用户 remote embed > 环境变量 LAWDOC_EMBED_*（remote）> 本地 ONNX bge-small-zh（默认、离线）。

安全：
  - api_key 只存服务端 SQLite；对前端一律只回 has_key + masked（如 'sk-***abcd'）。
  - base_url 只走 http(s)，禁带账号密码（userinfo）；默认拦截 127.0.0.0/8、localhost、0.0.0.0、
    169.254.0.0/16（云元数据）、组播/保留地址，以及 metadata.* 等云元数据主机名。
    内网私有地址（192.168/10/172.16 等）默认放行（自托管接内网 vLLM/Ollama 是常见需求）；
    可用环境变量 LAWDOC_MODEL_ALLOW_PRIVATE=0 收紧。127.0.0.1/localhost 用 LAWDOC_MODEL_ALLOW_LOCAL=1 放行。
  - 每次实际发起模型/向量请求前都会重新校验解析出的 IP（防 DNS rebinding）。
"""
import ipaddress
import os
import re
import socket
from urllib.parse import urlparse

import db

_DDL = """CREATE TABLE IF NOT EXISTS user_ai_config (
  user_id INTEGER PRIMARY KEY,
  llm_base_url TEXT NOT NULL DEFAULT '',
  llm_api_key TEXT NOT NULL DEFAULT '',
  llm_model TEXT NOT NULL DEFAULT '',
  embed_mode TEXT NOT NULL DEFAULT 'local',
  embed_base_url TEXT NOT NULL DEFAULT '',
  embed_api_key TEXT NOT NULL DEFAULT '',
  embed_model TEXT NOT NULL DEFAULT '',
  embed_dim INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
)"""

_META_HOSTS = ("metadata.google.internal", "metadata.goog", "metadata", "metadata.tencentyun.com")


def init_db():
    db.connect().executescript(_DDL)
    db.connect().commit()


def mask_key(k):
    k = k or ""
    if not k:
        return ""
    if len(k) <= 6:
        return "*" * len(k)
    if len(k) <= 12:
        return k[:2] + "***" + k[-2:]
    return k[:4] + "***" + k[-4:]


class ConfigError(ValueError):
    pass


def _flag(name, default):
    v = os.environ.get(name)
    return default if v is None else str(v).strip().lower() in ("1", "true", "yes", "on")


def check_base_url(url, field="base_url"):
    """校验并规范化 base_url；不通过抛 ConfigError。返回规范化后的 URL（不带末尾 /）。"""
    url = (url or "").strip()
    if not url:
        return ""
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) and not re.match(r"^https?://", url, re.I):
        raise ConfigError(f"{field} 只支持 http/https 协议")
    u = urlparse(url if re.match(r"^https?://", url, re.I) else "https://" + url)
    if u.scheme not in ("http", "https"):
        raise ConfigError(f"{field} 只支持 http/https")
    if u.username or u.password:
        raise ConfigError(f"{field} 不要带账号密码（请用 API Key 字段）")
    if not u.hostname:
        raise ConfigError(f"{field} 缺少主机名")
    host = u.hostname.lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain", "host.docker.internal", * _META_HOSTS) or host.endswith(".internal"):
        if host in ("localhost", "host.docker.internal") and _flag("LAWDOC_MODEL_ALLOW_LOCAL", False):
            pass
        elif host == "host.docker.internal":
            raise ConfigError(f"{field} 指向宿主机网关（{host}）；Docker 部署连接宿主机 Ollama 等模型时，请在 .env 设置 LAWDOC_MODEL_ALLOW_LOCAL=1 后重试")
        else:
            raise ConfigError(f"{field} 指向本机或元数据服务（{host}），出于安全已拦截")

    def check_ip(ip_s):
        try:
            ip = ipaddress.ip_address(ip_s)
        except ValueError:
            return
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            raise ConfigError(f"{field} 指向非法/保留地址 {ip_s}")
        if ip.is_loopback:
            if not _flag("LAWDOC_MODEL_ALLOW_LOCAL", False):
                raise ConfigError(f"{field} 指向本机回环地址 {ip_s}（如确需连本机模型服务，请设置 LAWDOC_MODEL_ALLOW_LOCAL=1）")
        elif ip.is_link_local or (ip in ipaddress.ip_network("100.100.100.0/24")):
            raise ConfigError(f"{field} 指向链路本地/云元数据地址 {ip_s}（169.254.x.x 云元数据严禁访问）")
        elif ip.is_private:
            if not _flag("LAWDOC_MODEL_ALLOW_PRIVATE", True):
                raise ConfigError(f"{field} 指向内网地址 {ip_s}，当前配置不允许（LAWDOC_MODEL_ALLOW_PRIVATE=1 可放开）")

    if _is_ip(host):
        check_ip(host)
    else:
        # 域名：立即解析一次做 SSRF 检查（离线环境解析失败只在发起请求时报错，保存允许）
        try:
            infos = socket.getaddrinfo(host, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
            ips = {x[4][0] for x in infos}
        except socket.gaierror:
            ips = set()
        for ip_s in ips:
            check_ip(ip_s)

    path = (u.path or "").rstrip("/")
    # 用户手快填了完整端点路径时剥掉，统一存到 .../v1 这一层
    for suffix in ("/chat/completions", "/embeddings"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    clean = f"{u.scheme}://{host}{(':' + str(u.port)) if u.port else ''}{path}"
    if not re.search(r"/v\d+$", path):
        clean += "/v1"
    return clean


def _is_ip(h):
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return False


def guard_request_url(url):
    """每次真正发 HTTP 请求前调用：解析全部 IP 校验（防 DNS rebinding）。"""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if not host:
        raise ConfigError("base_url 缺少主机名")
    if _is_ip(host):
        ip_list = [host]
    else:
        try:
            ip_list = list({x[4][0] for x in socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)})
        except socket.gaierror as e:
            raise ConfigError(f"模型接口域名无法解析：{host}（{e}）")
    for ip_s in ip_list:
        ip = ipaddress.ip_address(ip_s)
        if ip.is_loopback and _flag("LAWDOC_MODEL_ALLOW_LOCAL", False):
            continue
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise ConfigError(f"安全拦截：目标地址解析到受限 IP {ip_s}")


def row(user_id):
    init_db()
    r = db.connect().execute("SELECT * FROM user_ai_config WHERE user_id=?", (user_id,)).fetchone()
    return dict(r) if r else None


def llm_ready(user_id):
    r = row(user_id)
    return bool(r and r["llm_base_url"] and r["llm_model"])


def llm_cfg(user_id):
    """返回 {'base_url','api_key','model'}；未配齐返回 None。"""
    r = row(user_id)
    if not (r and r["llm_base_url"] and r["llm_model"]):
        return None
    return {"base_url": check_base_url(r["llm_base_url"], "大模型接口地址"),
            "api_key": r["llm_api_key"] or "", "model": r["llm_model"]}


def embed_cfg(user_id):
    """当前用户生效的向量配置：remote（用户填了）> env 远程配置 > local。"""
    r = row(user_id)
    if r and r["embed_mode"] == "remote" and r["embed_model"]:
        base = r["embed_base_url"] or os.environ.get("LAWDOC_EMBED_BASE_URL", "")
        if base:
            return {"mode": "remote", "base_url": check_base_url(base, "向量接口地址"),
                    "api_key": r["embed_api_key"] or "", "model": r["embed_model"],
                    "dim": int(r["embed_dim"] or 0)}
    env_mode = (os.environ.get("LAWDOC_EMBED_MODE") or "local").strip().lower()
    if env_mode == "remote" and os.environ.get("LAWDOC_EMBED_MODEL") and os.environ.get("LAWDOC_EMBED_BASE_URL"):
        return {"mode": "remote", "base_url": check_base_url(os.environ["LAWDOC_EMBED_BASE_URL"], "向量接口地址"),
                "api_key": os.environ.get("LAWDOC_EMBED_API_KEY", ""), "model": os.environ["LAWDOC_EMBED_MODEL"],
                "dim": int(os.environ.get("LAWDOC_EMBED_DIM") or 0)}
    return {"mode": "local"}


def save(user_id, body):
    """按字段更新（缺省不改；key 传 '' 表示清除，传与当前掩码相同的串表示不变）。"""
    init_db()
    cur = row(user_id) or {}
    fields = {}
    body = body or {}

    def get_str(key, max_len=500):
        if key not in body:
            return None
        v = str(body[key] or "").strip()
        return v[:max_len]

    v = get_str("llm_base_url")
    if v is not None:
        fields["llm_base_url"] = check_base_url(v, "大模型接口地址") if v else ""
    v = get_str("llm_api_key")
    if v is not None and "*" not in v:
        fields["llm_api_key"] = "" if not v else v[:200]
    v = get_str("llm_model", 200)
    if v is not None:
        fields["llm_model"] = v

    v = get_str("embed_mode", 20)
    if v is not None:
        if v not in ("local", "remote"):
            raise ConfigError("向量模式只能是 local 或 remote")
        fields["embed_mode"] = v
    v = get_str("embed_base_url")
    if v is not None:
        fields["embed_base_url"] = check_base_url(v, "向量接口地址") if v else ""
    v = get_str("embed_api_key")
    if v is not None and "*" not in v:
        fields["embed_api_key"] = "" if not v else v[:200]
    v = get_str("embed_model", 200)
    if v is not None:
        fields["embed_model"] = v
    if "embed_dim" in body:
        try:
            d = int(body["embed_dim"] or 0)
        except (TypeError, ValueError):
            raise ConfigError("向量维度必须是整数（留空为自动）")
        if d < 0 or d > 65536:
            raise ConfigError("向量维度不合法")
        fields["embed_dim"] = d

    # 若大模型部分被填，要求 base_url 与 model 配对完整（不全则视为清空 LLM 配置由用户重填）
    merged = {**cur, **fields}
    if merged.get("llm_base_url") and not merged.get("llm_model"):
        raise ConfigError("已填大模型接口地址，请同时填模型名称")
    if merged.get("llm_model") and not merged.get("llm_base_url"):
        raise ConfigError("已填模型名称，请同时填大模型接口地址（如 https://api.deepseek.com/v1）")
    if fields.get("embed_mode") == "remote" or ("embed_model" in fields and merged.get("embed_mode") == "remote"):
        if merged.get("embed_mode") == "remote" and not merged.get("embed_model"):
            raise ConfigError("远程向量模式请填写向量模型名称")

    fields["updated_at"] = db.now()
    con = db.connect()
    try:
        if cur:
            cols = ", ".join(f"{k}=?" for k in fields)
            con.execute(f"UPDATE user_ai_config SET {cols} WHERE user_id=?", (*fields.values(), user_id))
        else:
            cols = ", ".join(["user_id"] + list(fields.keys()))
            qs = ", ".join(["?"] * (1 + len(fields)))
            con.execute(f"INSERT INTO user_ai_config({cols}) VALUES({qs})", (user_id, *fields.values()))
        con.commit()
    except Exception:
        con.rollback()
        raise


def public_view(user_id):
    r = row(user_id) or {}
    ecfg = embed_cfg(user_id)
    return {
        "llm": {"base_url": r.get("llm_base_url") or "", "model": r.get("llm_model") or "",
                "has_key": bool(r.get("llm_api_key")), "api_key_masked": mask_key(r.get("llm_api_key") or ""),
                "ready": llm_ready(user_id)},
        "embed": {"mode": ecfg["mode"], "configured_mode": r.get("embed_mode") or "local",
                  "base_url": r.get("embed_base_url") or "", "model": r.get("embed_model") or "",
                  "dim": int(r.get("embed_dim") or 0),
                  "has_key": bool(r.get("embed_api_key")), "api_key_masked": mask_key(r.get("embed_api_key") or ""),
                  "effective_model_tag": _tag_of(ecfg)},
        "security": {"allow_local": _flag("LAWDOC_MODEL_ALLOW_LOCAL", False),
                     "allow_private": _flag("LAWDOC_MODEL_ALLOW_PRIVATE", True)},
    }


def _tag_of(ecfg):
    import embed as _e
    return _e.tag_for(ecfg)
