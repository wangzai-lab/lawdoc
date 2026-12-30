#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lawdoc studio 数据层：SQLite，零外部依赖服务。"""
import hashlib
import os
import secrets
import sqlite3
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DATA_ROOT = os.environ.get("LAWDOC_STUDIO_DATA", os.path.join(ROOT, "studio", "data"))
DB_PATH = os.environ.get("LAWDOC_STUDIO_DB", os.path.join(DATA_ROOT, "studio.db"))
CASES_ROOT = os.path.join(DATA_ROOT, "cases")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  credits REAL NOT NULL DEFAULT 0,
  easyai_id TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  easyai_token TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS models (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  upstream_model TEXT NOT NULL,
  api_key TEXT NOT NULL DEFAULT '',
  price_in REAL NOT NULL DEFAULT 0,
  price_out REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  domain TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS materials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  model_name TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  credits REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ok',
  note TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  delta REAL NOT NULL,
  reason TEXT NOT NULL,
  ref TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
-- 一个法墨账号可绑多个易佳智点身份（例：微信扫码登录的 EasyAI 用户绑到 admin 账号）
CREATE TABLE IF NOT EXISTS user_identities (
  easyai_id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
"""


_local = threading.local()


def connect():
    """每个线程一个连接（sqlite 连接/游标不能跨线程共用，否则 InterfaceError）。"""
    con = getattr(_local, "con", None)
    if con is not None:
        return con
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    _local.con = con
    return con


def init_db():
    con = connect()
    con.executescript(SCHEMA)
    # 轻量迁移：老库补列
    def _cols(table):
        return {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
    if "easyai_token" not in _cols("tokens"):
        con.execute("ALTER TABLE tokens ADD COLUMN easyai_token TEXT NOT NULL DEFAULT ''")
    if "easyai_id" not in _cols("users"):
        con.execute("ALTER TABLE users ADD COLUMN easyai_id TEXT NOT NULL DEFAULT ''")
    con.commit()
    return con


def hash_password(pw: str, salt: str = None) -> str:
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2${salt}${h}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, _ = stored.split("$", 2)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(pw, salt), stored)


def now() -> int:
    return int(time.time())


def seed(con):
    """种子：默认模型占位（可换 EasyAI 网关）+ 演示账号用环境变量。"""
    # 默认不预置任何外部模型：大模型由使用者在「模型设置」里自行配置（BYOK）。
    # 部署者如需为全站预置公共模型表，可显式设置 LAWDOC_MODEL_BASE_URL（可选 LAWDOC_MODEL_API_KEY）。
    base = os.environ.get("LAWDOC_MODEL_BASE_URL", "").strip()
    if base and con.execute("SELECT COUNT(*) FROM models").fetchone()[0] == 0:
        key = os.environ.get("LAWDOC_MODEL_API_KEY", "")
        for name, up, pin, pout, note in [
            ("DeepSeek V4.1 · nothink", "deepseek-v4.1-1017-nothink", 2.0, 8.0, "快、省；抽取默认"),
            ("DeepSeek V4.1 · low", "deepseek-v4.1-1017-low", 2.0, 8.0, "轻度思考"),
            ("DeepSeek V4.1 · high", "deepseek-v4.1-1017-high", 2.0, 8.0, "深度思考；推理档按输出价计"),
            ("DeepSeek V4.1 · max", "deepseek-v4.1-1017-max", 2.0, 8.0, "极限思考，单次成本最高"),
        ]:
            con.execute("INSERT INTO models(name,base_url,upstream_model,api_key,price_in,price_out,note) VALUES(?,?,?,?,?,?,?)",
                        (name, base, up, key, pin, pout, note))
    if con.execute("SELECT COUNT(*) FROM settings WHERE key='signup_credits'").fetchone()[0] == 0:
        con.execute("INSERT INTO settings(key,value) VALUES('signup_credits',?)",
                    (os.environ.get("LAWDOC_SIGNUP_CREDITS", "200"),))
    con.commit()
