#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""案件向量侧车：材料切块 + 事实向量 + 候选召回（只出提示，不自动改底稿）。

用法（都是「可失败」的辅助路径，调用方 try/except 兜住）：
    vectors.build(cid, cf, materials)       # materials: {mid: text}
    vectors.issue_candidates(cid, issue)    # 争点 → 候选事实（带召回理由）
    vectors.locate(cid, fid)                # 事实 → 最像的材料片段（原文定位）
    vectors.similar(cid, fid)               # 事实 → 相似事实（重复/同源候选）

存储：SQLite 表 case_vec(case_id, kind, ref, dim, vec BLOB, meta JSON)。
kind = 'chunk'（材料片段）| 'fact'（事实）。
"""
import json
import os
import re
import time

import numpy as np
import sys as _sys
if os.path.dirname(os.path.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clause_diff  # noqa: E402

import db
import embed

CHUNK_CHARS = int(os.environ.get("LAWDOC_VEC_CHUNK", "600"))
CHUNK_OVERLAP = int(os.environ.get("LAWDOC_VEC_OVERLAP", "100"))

_DDL = """CREATE TABLE IF NOT EXISTS case_vec (
  case_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  ref TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vec BLOB NOT NULL,
  meta TEXT NOT NULL DEFAULT '',
  updated_at INTEGER NOT NULL,
  tag TEXT NOT NULL DEFAULT 'local',
  PRIMARY KEY (case_id, kind, ref)
)"""


_MIGRATED = False


def _con():
    global _MIGRATED
    c = db.connect()
    c.execute(_DDL)
    if not _MIGRATED:
        cols = {r[1] for r in c.execute("PRAGMA table_info(case_vec)").fetchall()}
        if "tag" not in cols:
            c.execute("ALTER TABLE case_vec ADD COLUMN tag TEXT NOT NULL DEFAULT 'local'")
            c.commit()
        _MIGRATED = True
    return c


def _norm(s):
    return re.sub(r"[\s\u3000]+", "", s or "")


def chunks_of(text, size=CHUNK_CHARS, overlap=CHUNK_OVERLAP):
    """把一段材料文本切成定长窗口（按字符，带重叠），跳过过短的碎片。"""
    t = (text or "").strip()
    if not t:
        return []
    step = max(1, size - overlap)
    out = []
    for i in range(0, len(t), step):
        seg = t[i:i + size].strip()
        if len(_norm(seg)) < 40:
            continue
        out.append({"start": i, "text": seg})
        if i + size >= len(t):
            break
    return out


def fact_text(f):
    """事实用于嵌入/检索的文本：日期 + 事项 + 内容。"""
    parts = [f.get("date") or "", f.get("item") or "", f.get("content") or ""]
    return " ".join(x for x in parts if x).strip()


def _store(cid, kind, items, tag=None):
    """items: [(ref, vec(np.float32 1D), meta dict)]。某类向量只保留当前 tag 的一份（换模型重算即覆盖旧的）。
    失败必须 rollback，不能把未提交写事务留在连接上（否则锁死其它线程写库）。"""
    tag = tag or embed.tag_for(None)
    con = _con()
    now = db.now()
    rows = [(cid, kind, ref, int(len(v)), np.asarray(v, dtype=np.float32).tobytes(),
             json.dumps(meta, ensure_ascii=False), now, tag) for ref, v, meta in items]
    try:
        con.execute("DELETE FROM case_vec WHERE case_id=? AND kind=?", (cid, kind))
        con.executemany("INSERT INTO case_vec(case_id,kind,ref,dim,vec,meta,updated_at,tag) VALUES(?,?,?,?,?,?,?,?)", rows)
        con.commit()
    except Exception:
        con.rollback()
        raise
    return len(rows)


def _load(cid, kind, tag=None):
    if tag:
        rows = _con().execute("SELECT ref, dim, vec, meta FROM case_vec WHERE case_id=? AND kind=? AND tag=?",
                              (cid, kind, tag)).fetchall()
    else:
        rows = _con().execute("SELECT ref, dim, vec, meta FROM case_vec WHERE case_id=? AND kind=?", (cid, kind)).fetchall()
    if not rows:
        return [], np.zeros((0, embed.DIM), dtype=np.float32), []
    refs = [r["ref"] for r in rows]
    dim = int(rows[0]["dim"])
    V = np.vstack([np.frombuffer(r["vec"], dtype=np.float32).reshape(dim) for r in rows])
    metas = [json.loads(r["meta"] or "{}") for r in rows]
    return refs, V, metas


def build(cid, cf, materials, ecfg=None):
    """重建本案向量（材料片段 + 事实）写入当前 ecfg 对应的向量空间（不删其它 tag 的向量）。"""
    if not embed.available_for(ecfg):
        return {"ok": False, "reason": "embed 不可用（模型或依赖缺失）"}
    t0 = time.time()
    tag = embed.tag_for(ecfg)
    chunks = []
    for mid, text in (materials or {}).items():
        for i, seg in enumerate(chunks_of(text)):
            chunks.append((f"{mid}#{i}", seg["text"], {"mid": mid, "i": i, "start": seg["start"],
                                                      "snippet": seg["text"][:200]}))
    n_chunk = 0
    if chunks:
        vecs = embed.encode_for(ecfg, [c[1] for c in chunks])
        n_chunk = _store(cid, "chunk", [(c[0], vecs[i], c[2]) for i, c in enumerate(chunks)], tag)
    facts = cf.get("facts") or []
    n_fact = 0
    if facts:
        fvecs = embed.encode_for(ecfg, [fact_text(f) for f in facts])
        n_fact = _store(cid, "fact", [(f["fid"], fvecs[i], {"fid": f["fid"], "item": f.get("item") or "",
                                                           "mid": f.get("mid") or "",
                                                           "locator": f.get("locator") or "",
                                                           "date": f.get("date") or "",
                                                           "nums": _nums(f.get("content") or ""),
                                                           "txt": fact_text(f)[:900]})
                                      for i, f in enumerate(facts)], tag)
    real_dim = embed.DIM if embed.is_local(ecfg) else int(ecfg.get("dim") or 0)
    return {"ok": True, "chunks": n_chunk, "facts": n_fact, "ms": int((time.time() - t0) * 1000),
            "model": embed.model_name_for(ecfg), "dim": real_dim, "tag": tag}


def has_index(cid, ecfg=None):
    tag = embed.tag_for(ecfg)
    r = _con().execute("SELECT COUNT(*) n FROM case_vec WHERE case_id=? AND kind='fact' AND tag=?", (cid, tag)).fetchone()
    return int(r["n"] or 0) > 0


def status(cid, ecfg=None):
    con = _con()
    tag = embed.tag_for(ecfg)
    out = {"available": embed.available_for(ecfg), "model": embed.model_name_for(ecfg), "tag": tag,
           "dim": embed.DIM if embed.is_local(ecfg) else int(ecfg.get("dim") or 0)}
    for kind in ("chunk", "fact"):
        r = con.execute("SELECT COUNT(*) n, MAX(updated_at) t FROM case_vec WHERE case_id=? AND kind=? AND tag=?",
                        (cid, kind, tag)).fetchone()
        out[kind] = int(r["n"] or 0)
        out[kind + "_at"] = int(r["t"] or 0)
    return out


# ---------- 召回 ----------

def _bigrams(s):
    t = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", s or "")
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))}


def _issue_query(issue):
    return " ".join(x for x in (issue.get("title"), issue.get("claim"), issue.get("counter"),
                                issue.get("focus"), issue.get("requirement")) if x)


def issue_candidates(cid, issue, k=8, cf=None, ecfg=None):
    """争点 → 候选事实（混合打分：语义 + 字面 2-gram + 当事人/证据号命中）。

    返回 [{fid, score, why}]，why 是给人工看的召回理由（命中的关键词/当事人/证据号或「语义相近」）。
    """
    refs, V, metas = _load(cid, "fact", embed.tag_for(ecfg))
    if not refs:
        return []
    q = _issue_query(issue)
    qv = embed.encode_for(ecfg, [q], query=True)[0]
    sem = V @ qv
    qb = _bigrams(q)
    parties = []
    for p in ((cf or {}).get("parties") or []):
        nm = p.get("name") or ""
        if len(nm) >= 2:
            parties.append(nm)
        for a in (p.get("aliases") or []):
            if len(a) >= 2:
                parties.append(a)
    evids = set(re.findall(r"证据[一二三四五六七八九十\d]+|证据\s*\d+", q))
    out = []
    for i, ref in enumerate(refs):
        mt = metas[i]
        txt = (mt.get("item") or "")
        # 字面相似用事实的 item + 片段（meta 里没存全文，这里只用 item；语义由向量负责）
        fb = _bigrams(txt)
        kw = len(qb & fb) / max(1, min(len(qb), len(fb))) if qb and fb else 0.0
        why = []
        boost = 0.0
        hit_party = [p for p in parties if p and p in txt]
        if hit_party:
            boost += 0.08
            why.append("当事人:" + hit_party[0])
        hit_ev = [e for e in evids if e in txt]
        if hit_ev:
            boost += 0.08
            why.append("证据:" + hit_ev[0])
        score = 0.62 * float(sem[i]) + 0.30 * kw + boost
        if kw >= 0.25:
            why.append("字面相近")
        if not why:
            why.append("语义相近")
        out.append({"fid": ref, "score": round(score, 4), "sem": round(float(sem[i]), 4),
                    "kw": round(kw, 4), "why": "、".join(why[:3])})
    out.sort(key=lambda x: -x["score"])
    return out[:k]


def locate(cid, fid, k=3, ecfg=None):
    """事实 → 最像的材料片段（原文定位候选）。返回 [{ref, mid, snippet, score}]。"""
    tag = embed.tag_for(ecfg)
    refs, V, metas = _load(cid, "chunk", tag)
    if not refs:
        return []
    frefs, FV, _ = _load(cid, "fact", tag)
    if fid not in frefs:
        return []
    fv = FV[frefs.index(fid)]
    sim = V @ fv
    order = np.argsort(-sim)[:k]
    return [{"ref": refs[i], "mid": metas[i].get("mid"), "snippet": metas[i].get("snippet") or "",
             "score": round(float(sim[i]), 4)} for i in order]


def _nums(s):
    """抽出数字（金额/日期/条数），用来区分「同类相似」和「真重复」。"""
    return sorted(set(re.findall(r"\d+(?:\.\d+)?", s or "")))


def dups(cid, thr=0.80, limit=50, rule_cap=40, k=None, ecfg=None):
    """疑似重复的事实对（同一件事在不同材料里各抽了一条）。只列出来给人工确认，不自动合并。

    候选生成按**召回优先**：全对余弦 ≥ thr，或字面 2-gram Jaccard ≥ 0.30 也收（短句/改写的重复
    余弦常常只有 0.78–0.85，只靠阈值会漏掉七成）。按 0.6*cos + 0.4*jaccard 排序，取前 limit 对。
    实测（人工标注 174 13 对 / 109 32 对）：thr 0.88 只召回 15%/41%，thr 0.80 达 92%/62%。
    置信分层：`conf` = 'high'（日期相同且数字一致）/ 'mid'（日期一致或一方缺日期）/
    'low'（日期不同或数字不一致）——仅作参考，最终结论看模型判定（judge_dups）。
    """
    refs, V, metas = _load(cid, "fact", embed.tag_for(ecfg))
    if len(refs) < 2:
        return []
    texts = [m.get("txt") or m.get("item") or "" for m in metas]
    grams = [_bigrams(t) for t in texts]
    out = {}
    for i in range(len(refs)):
        sim = V @ V[i]
        gi = grams[i]
        for j in range(i + 1, len(refs)):
            s = float(sim[j])
            gj = grams[j]
            u = len(gi | gj)
            jac = (len(gi & gj) / u) if u else 0.0
            if s < thr and jac < 0.30:
                continue
            out[(i, j)] = (s, jac, "主通道")
    # 补通道：同月 + 字面 Jaccard ≥ 0.15 + cos ≥ 0.70 —— 同一天/同一月的同一文书被不同材料
    # 各写一条时，改写幅度大（如「证据清单的证明对象」vs「履职申请里的转述」），余弦常掉到 0.72–0.80，
    # 主通道进不来。规则对单测召回：109 72%→91%、174 85%→92%（代价：候选多 20–36 对）。
    rule = []
    for i in range(len(refs)):
        di = metas[i].get("date") or ""
        if not di:
            continue
        gi = grams[i]
        for j in range(i + 1, len(refs)):
            if (i, j) in out:
                continue
            dj = metas[j].get("date") or ""
            if not dj or di[:7] != dj[:7]:
                continue
            gj = grams[j]
            u = len(gi | gj)
            jac = (len(gi & gj) / u) if u else 0.0
            if jac < 0.15:
                continue
            s = float(V[i] @ V[j])
            if s < 0.70:
                continue
            rule.append((jac, s, i, j))
    rule.sort(key=lambda x: -x[0])
    for jac, s, i, j in rule[:max(0, int(rule_cap))]:
        out[(i, j)] = (s, jac, "同月+字面")
    res = []
    for (i, j), (s, jac, why) in out.items():
        a, b = sorted((refs[i], refs[j]))
        ma, mb = metas[i], metas[j]
        da, dbb = (ma.get("date") or ""), (mb.get("date") or "")
        na, nb = set(ma.get("nums") or []), set(mb.get("nums") or [])
        date_same = bool(da) and da == dbb
        date_one_empty = (not da) or (not dbb)
        # 数字只算「冲突」：两边都有对方没有的数字（一边更详细不算冲突，比如多写了页码/证据号）
        nums_diff = bool(na - nb) and bool(nb - na)
        if nums_diff:
            conf = "low"
        elif date_same:
            conf = "high"
        elif date_one_empty:
            conf = "mid"
        else:
            conf = "low"
        res.append({"a": a, "b": b, "score": round(s, 4), "jac": round(jac, 4),
                    "mix": round(0.6 * s + 0.4 * jac, 4), "conf": conf, "via": why,
                    "date_same": date_same, "nums_diff": nums_diff})
    main = [r for r in res if r["via"] == "主通道"]
    extra = [r for r in res if r["via"] != "主通道"]
    main.sort(key=lambda x: -x["mix"])
    extra.sort(key=lambda x: -x["jac"])
    out_list = (main[:limit] if limit else main) + extra
    out_list.sort(key=lambda x: -x["mix"])
    return out_list



JUDGE_SYS = (
    "你是法律事实核对助手。给定两条从同一案件材料里抽取的事实记录，判断它们是否指向同一件事实——"
    "同一件事、同一份文书或同一段内容，只是被不同材料重复记录了。\n"
    "判定标准：\n"
    "1) same=true：时间、事件、内容实质相同（措辞或详略不同也算）；两条正文一字不差也算。\n"
    "2) same=false：不同时间、不同文书、不同条款、不同事件，只是主题相似。\n"
    "3) 日期精度不同不算冲突：一方只写到年或月、另一方写到日，只要落在同一区间就不算不同日期。\n"
    "4) 关键数值不同一律不算同一事实：期限天数、月数、金额、比例费率、收款账号等只要数值不同（如 30日 与 90日、5% 与 3%、万分之五与千分之五），即使其余文字几乎一样，也必须判 same=false。\n"
    "5) 拿不准判 false（宁缺勿滥）。\n"
    '只输出 JSON：{"same": true|false, "why": "不超过40字的依据"}'
)


def pair_sig(fa, fb):
    """一对事实的内容指纹：内容没变就不重复花钱判定。"""
    import hashlib
    s = ((fa.get("item") or "") + "|" + (fa.get("content") or "") + "||"
         + (fb.get("item") or "") + "|" + (fb.get("content") or ""))
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def _parse_judge(txt):
    """解析模型判定输出 → (same, why)。解析失败返回 (None, 原文片段)。"""
    m = re.search(r"\{.*\}", txt or "", re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if isinstance(d.get("same"), bool):
                return d["same"], str(d.get("why") or "")[:80]
        except Exception:
            pass
    low = (txt or "").lower()
    if "true" in low and "false" not in low:
        return True, (txt or "")[:80]
    if "false" in low and "true" not in low:
        return False, (txt or "")[:80]
    return None, (txt or "")[:80]


def judge_dups(cid, cf, base_url, api_key, model, pairs=None, thr=0.80, ecfg=None):
    """对疑似重复候选逐对问模型「是否同一事实」（宁缺勿滥）。返回 (results, pt, ct, credits)。

    纯判定、不改底稿；结果由调用方写进 vectors.json 侧车，看板只给 same=true 的合并按钮。
    """
    import llm

    fm = {f.get("fid"): f for f in (cf.get("facts") or [])}
    if pairs is None:
        pairs = dups(cid, thr=thr, ecfg=ecfg)
    out, pt, ct, cr = [], 0, 0, 0.0
    for p in pairs:
        fa, fb = fm.get(p["a"]), fm.get(p["b"])
        if not fa or not fb:
            continue
        a_full = f"{fa.get('item') or ''}。{fa.get('content') or ''}"
        b_full = f"{fb.get('item') or ''}。{fb.get('content') or ''}"
        # 确定性数值护栏：期限/金额/比例/账号数值不相交或具体日期冲突，直接判非同一事实，不调模型
        if clause_diff.param_conflict(a_full, b_full) or clause_diff.date_conflict(fa.get("date"), fb.get("date")):
            out.append({**p, "same": False, "why": "期限/金额/比例/日期关键数值不一致，精确规则判非同一事实", "guarded": True})
            continue
        body = {"a": {k: fa.get(k) for k in ("fid", "date", "item", "content", "mid", "locator", "evidence_no")},
                "b": {k: fb.get(k) for k in ("fid", "date", "item", "content", "mid", "locator", "evidence_no")}}
        content, p_t, c_t, _fr, c_r = llm.chat(base_url, api_key, model,
                                              [{"role": "system", "content": JUDGE_SYS},
                                               {"role": "user", "content": json.dumps(body, ensure_ascii=False)}],
                                              max_tokens=200)
        pt += p_t
        ct += c_t
        cr += c_r
        same, why = _parse_judge(content)
        out.append({**p, "same": same, "why": why})
    return out, pt, ct, cr


def similar(cid, fid, k=5, ecfg=None):
    """事实 → 最相似的其他事实（重复/同源候选，只提示，不自动合并）。"""
    refs, V, metas = _load(cid, "fact", embed.tag_for(ecfg))
    if fid not in refs:
        return []
    i0 = refs.index(fid)
    sim = V @ V[i0]
    order = [i for i in np.argsort(-sim) if refs[i] != fid][:k]
    return [{"fid": refs[i], "score": round(float(sim[i]), 4), "item": metas[i].get("item") or ""}
            for i in order]
