#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文本嵌入：本地 ONNX（默认，离线）+ 远程 OpenAI 兼容 /v1/embeddings（用户可配置）。

本地契约：encode(texts, query=False, batch=16) -> (n, 512) float32，L2 归一化。
- query=True 时给查询加 bge 的中文检索指令前缀（文档侧不加）。
- 模型目录默认 studio/models/bge-small-zh/，可用 LAWDOC_EMBED_DIR 覆盖。
- 模型不存在或依赖缺失时 available() 返回 False，调用方自行降级，不许抛到主流程。

统一入口：encode_for(ecfg, texts, query=False)
  ecfg = {"mode": "local"}  或  {"mode": "remote", "base_url": "...", "api_key": "...", "model": "...", "dim": 1024}
向量空间标签：tag_for(ecfg) —— 不同 base_url / 模型 / 维度的向量绝不混算。
"""
import hashlib
import os
import threading

import numpy as np

ROOT = os.path.dirname(os.path.realpath(__file__))
MODEL_DIR = os.environ.get("LAWDOC_EMBED_DIR", os.path.join(ROOT, "models", "bge-small-zh"))
MODEL_NAME = "bge-small-zh-v1.5-onnx-q"
DIM = 512
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
MAX_LEN = 512
MAX_CHARS = 4000  # 单条文本截断，防止超长

_lock = threading.Lock()
_state = {}


def _paths():
    return (os.path.join(MODEL_DIR, "model_quantized.onnx"),
            os.path.join(MODEL_DIR, "tokenizer.json"))


def is_local(ecfg=None):
    return not ecfg or ecfg.get("mode") in (None, "local")


def tag_for(ecfg=None):
    if is_local(ecfg):
        return f"local:{MODEL_NAME}:{DIM}"
    from urllib.parse import urlparse
    base = (ecfg.get("base_url") or "").rstrip("/")
    host = urlparse(base).netloc or base
    return f"remote:{host}:{ecfg.get('model') or ''}:{int(ecfg.get('dim') or 0)}:{hashlib.sha1(base.encode()).hexdigest()[:6]}"


def model_name_for(ecfg=None):
    return MODEL_NAME if is_local(ecfg) else f"{ecfg.get('model')}@{ecfg.get('dim') or 'auto'}"


def available_for(ecfg=None):
    if is_local(ecfg):
        return available()
    return bool(ecfg.get("base_url") and ecfg.get("model"))


def available():
    m, t = _paths()
    if not (os.path.exists(m) and os.path.exists(t)):
        return False
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:
        return False
    return True


def _load():
    with _lock:
        if "sess" in _state:
            return _state
        import onnxruntime as ort
        from tokenizers import Tokenizer

        m, t = _paths()
        tk = Tokenizer.from_file(t)
        tk.enable_truncation(max_length=MAX_LEN)
        tk.enable_padding(pad_id=0, pad_token="[PAD]")
        so = ort.SessionOptions()
        so.intra_op_num_threads = int(os.environ.get("LAWDOC_EMBED_THREADS", "4"))
        so.inter_op_num_threads = 1
        sess = ort.InferenceSession(m, so, providers=["CPUExecutionProvider"])
        _state.update(sess=sess, tk=tk, names=[i.name for i in sess.get_inputs()])
        return _state


def encode(texts, query=False, batch=16):
    """本地模型编码 → (n, 512) float32 归一化向量。空输入返回 shape (0, 512)。"""
    texts = [str(x or "") for x in texts]
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)
    st = _load()
    out = []
    for i in range(0, len(texts), batch):
        chunk = [x[:MAX_CHARS] for x in texts[i:i + batch]]
        if query:
            chunk = [QUERY_PREFIX + x for x in chunk]
        enc = st["tk"].encode_batch(chunk)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in st["names"]:
            feed["token_type_ids"] = np.zeros_like(ids)
        v = st["sess"].run(None, feed)[0][:, 0]  # CLS pooling
        v = v / np.linalg.norm(v, axis=1, keepdims=True)
        out.append(v.astype(np.float32))
    return np.vstack(out)


def encode_remote(ecfg, texts, query=False, batch=16, timeout=60):
    """远程 OpenAI 兼容 /embeddings（query 不擅自加本地 bge 前缀，由所选模型服务端处理）。"""
    import httpx

    texts = [str(x or "")[:MAX_CHARS] for x in texts]
    if not texts:
        return np.zeros((0, int(ecfg.get("dim") or 0)), dtype=np.float32)
    base = (ecfg.get("base_url") or "").rstrip("/")
    url = base + "/embeddings"
    headers = {"Content-Type": "application/json"}
    if ecfg.get("api_key"):
        headers["Authorization"] = "Bearer " + ecfg["api_key"]
    out = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        body = {"model": ecfg["model"], "input": chunk}
        if int(ecfg.get("dim") or 0) > 0:
            body["dimensions"] = int(ecfg["dim"])
        try:
            import usercfg as _uc
            _uc.guard_request_url(url)
        except ImportError:
            pass
        with httpx.Client(timeout=timeout) as cli:
            r = cli.post(url, headers=headers, json=body)
        if r.status_code != 200:
            raise RuntimeError(f"远程向量接口 HTTP {r.status_code}：{r.text[:200]}")
        data = (r.json().get("data") or [])
        if len(data) != len(chunk):
            raise RuntimeError(f"远程向量接口返回条数不符（{len(data)} != {len(chunk)}）")
        data = sorted(data, key=lambda x: x.get("index", 0))
        v = np.array([x["embedding"] for x in data], dtype=np.float32)
        norm = np.linalg.norm(v, axis=1, keepdims=True)
        norm[norm == 0] = 1.0
        out.append(v / norm)
    return np.vstack(out)


def encode_for(ecfg, texts, query=False, batch=16):
    if is_local(ecfg):
        return encode(texts, query=query, batch=batch)
    return encode_remote(ecfg, texts, query=query, batch=batch)


def cos(a, b):
    """两个（或两组）已归一化向量的余弦。"""
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    return a @ b.T
