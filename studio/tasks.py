#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 任务进度表（进程内，轻量）。

给前端「AI 任务」面板提供**大概**进度与「当前在做什么」的一句话：
- 抽取 / 提炼争点：模型是单次阻塞调用，期间只能按时间估算推进（封顶 85%，真实返回才到 100%）；
- 生成文书：docgen.build 每件文书回调一次，是真实分步进度；
- 停止：build 在文书之间真的会停（抛 BuildCancelled）；LLM 任务只能「停止等待」——
  调用已经发出，返回后底稿照常落盘，所以 step 里如实写「已停止等待」。
"""
import threading
import time
import uuid

_LOCK = threading.Lock()
_TASKS = {}
_KEEP_SECONDS = 900


def _gc():
    now = time.time()
    for tid in [k for k, v in _TASKS.items() if v.get("finished") and now - v["finished"] > _KEEP_SECONDS]:
        _TASKS.pop(tid, None)


def create(kind, title, case_id=None, user_id=None):
    tid = uuid.uuid4().hex[:12]
    t = {"id": tid, "kind": kind, "title": title, "case_id": case_id, "user_id": user_id,
         "status": "running", "pct": 3.0, "step": "准备中…", "started": time.time(), "finished": None,
         "result": None, "error": None, "cancel": False, "note": ""}
    with _LOCK:
        _gc()
        _TASKS[tid] = t
    return tid


def get(tid):
    return _TASKS.get(tid)


def update(tid, pct=None, step=None, note=None):
    t = _TASKS.get(tid)
    if not t:
        return
    with _LOCK:
        if t["status"] != "running":
            return
        if pct is not None:
            t["pct"] = max(t["pct"], min(99.0, float(pct)))
        if step:
            t["step"] = step
        if note is not None:
            t["note"] = note


def finish(tid, result=None, error=None, cancelled=False, note=None):
    t = _TASKS.get(tid)
    if not t:
        return
    with _LOCK:
        t["finished"] = time.time()
        if error:
            t["status"] = "error"
            t["error"] = str(error)[:500]
            t["step"] = "出错了"
            t["pct"] = 100.0
        elif cancelled:
            t["status"] = "cancelled"
            t["step"] = note or t.get("note") or "已停止"
            t["pct"] = 100.0
        else:
            t["status"] = "done"
            t["step"] = "完成"
            t["pct"] = 100.0
            t["result"] = result


def cancel(tid):
    t = _TASKS.get(tid)
    if not t:
        return False
    with _LOCK:
        t["cancel"] = True
        if t["status"] == "running":
            t["step"] = "正在停止…"
    return True


def is_cancelled(tid):
    t = _TASKS.get(tid)
    return bool(t and t.get("cancel"))


def snapshot(tid):
    t = _TASKS.get(tid)
    if not t:
        return None
    now = time.time()
    out = {k: t[k] for k in ("id", "kind", "title", "case_id", "status", "pct", "step", "error", "note")}
    out["pct"] = round(float(t["pct"]), 0)
    out["elapsed"] = round((t["finished"] or now) - t["started"], 1)
    if t["status"] == "done":
        out["result"] = t["result"]
    return out
