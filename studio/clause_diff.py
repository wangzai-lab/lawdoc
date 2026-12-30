#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确定性条款精确比对与关键数字核对（零大模型、零网络、纯标准库）。

设计原则（针对「30日改成90日没发现」这类反馈）：
1. 条款级比对：优先按条款编号（第八条↔8. / 第八条 / X.Y）稳定对齐，再对未配对段落做顺序内相似对齐。
2. 字符级 diff：只忽略换行/空白排版差异，其余字符（含数字、标点、中文大小写）逐字比对（autojunk=False）。
3. 关键参数强校验：期限（天/工作日/月/年）、金额、比例费率、具体日期、长编号/收款账号单独提取比对，
   中文数字与阿拉伯数字统一归一（三十日 == 30日，四万五千元 == 45,000元），数值真变了才进参数变动表。
4. 无损自检：任何 diff 片段拼回原文必须与原文本逐字符相等；参数原值必须能在原文中精确找到。
"""
import difflib
import html
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

_KIND_LABELS = {
    "days": "期限（天/日）",
    "months": "期限（月）",
    "years": "期限（年）",
    "amounts": "金额（元）",
    "ratios": "比例/费率",
    "dates": "日期",
    "longnums": "长编号/账号",
}
PARAM_KIND_ORDER = ("days", "months", "years", "amounts", "ratios", "dates", "longnums")

_CN_D = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
         "六": 6, "七": 7, "八": 8, "九": 9}
_CN_U = {"十": 10, "百": 100, "千": 1000}
_CN_CHARS = "零〇一二两三四五六七八九十百千万亿"


def cn_to_int(s):
    """解析整数中文数字（支持到亿，如 三十->30、一百二十->120、四万五千->45000）；失败返回 None。"""
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, section, current = 0, 0, 0
    for ch in s:
        if ch in _CN_D:
            current = _CN_D[ch]
        elif ch in _CN_U:
            section += (current or 1) * _CN_U[ch]
            current = 0
        elif ch == "万":
            section += current
            if section == 0:
                section = 1
            total += section * 10000
            section, current = 0, 0
        elif ch == "亿":
            section += current
            total = (total + section) * 100000000
            section, current = 0, 0
        else:
            return None
    return total + section + current


def _dec_norm(d):
    """Decimal 规范化字符串（不带科学计数法）：45000 与 45000.0 归一为 '45000'。"""
    s = format(d.normalize(), "f")
    return s


def _cn_or_arab_num(s):
    """十进制数字字符串解析（支持中文小数如 三点五，以及整数中文）。"""
    s = s.strip()
    if "点" in s and not re.match(r"^\d+\.\d+$", s):
        ip, fp = s.split("点", 1)
        n = cn_to_int(ip)
        if n is None:
            return None
        frac = "".join(str(_CN_D.get(c, "")) for c in fp)
        if not frac or any(c not in _CN_D for c in fp):
            return None
        return Decimal(f"{n}.{frac}")
    try:
        return Decimal(s)
    except InvalidOperation:
        pass
    n = cn_to_int(s)
    return Decimal(n) if n is not None else None


_DATE_RES = [
    re.compile(r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?"),
    re.compile(r"([零〇一二三四五六七八九十]{2,4})\s*年\s*([正一二三四五六七八九十]{1,3})\s*月\s*([一二三四五六七八九十]{1,3})\s*日"),
]


def _extract_dates(text):
    out = []
    for m in _DATE_RES[0].finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((f"{y:04d}-{mo:02d}-{d:02d}", m.group(0).strip(), m.start(), m.end()))
    for m in _DATE_RES[1].finditer(text):
        ys = m.group(1).replace("〇", "零").replace("○", "零")
        # 年份按逐位数字读（如 二〇二六）
        y_digits = "".join(str(_CN_D.get(c, "")) for c in m.group(1))
        if not y_digits:
            continue
        y = int(y_digits)
        mo = 1 if m.group(2) == "正" else cn_to_int(m.group(2))
        d = cn_to_int(m.group(3))
        if mo and d and 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((f"{y:04d}-{mo:02d}-{d:02d}", m.group(0).strip(), m.start(), m.end()))
    return out


def _mask_ranges(text, ranges):
    chars = list(text)
    for s, e in ranges:
        for i in range(s, e):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def extract_params(text):
    """提取文本中的关键参数，按 kind 返回 [{norm, raw, pos}]，norm 为类型内统一归一键。"""
    text = text or ""
    res = {k: [] for k in PARAM_KIND_ORDER}

    dates = _extract_dates(text)
    for norm, raw, s, _e in dates:
        res["dates"].append({"norm": norm, "raw": raw, "pos": s})
    # 屏蔽具体日期，避免把 2026年1月15日 的「15日」「1月」「2026年」误当期限
    masked = _mask_ranges(text, [(s, e) for _n, _r, s, e in dates])

    # 期限：天数 / 工作日
    day_re = re.compile(r"(\d+(?:\.\d+)?)\s*(?:个)?\s*(自然日|工作日|日历天|日历日|天|日)|(?<![统节假同次])([" + _CN_CHARS + r"]{1,7})\s*(?:个)?\s*(自然日|工作日|日历天|日历日|天|日)")
    for m in day_re.finditer(masked):
        raw_num, unit = m.group(1), m.group(2)
        if raw_num is None:
            raw_num, unit = m.group(3), m.group(4)
        val = _cn_or_arab_num(raw_num)
        if val is None:
            continue
        uk = "workday" if unit == "工作日" else "day"
        vnum = _dec_norm(val)
        ulabel = "工作日" if uk == "workday" else "日"
        res["days"].append({"norm": f"{vnum}|{uk}", "raw": m.group(0).strip(), "pos": m.start(),
                            "display": f"{vnum} {ulabel}"})

    # 期限：月、年（屏蔽日期后，「1月」指期限月份）
    mon_re = re.compile(r"(\d+(?:\.\d+)?|[零〇一二两三四五六七八九十]{1,4})\s*个?\s*月")
    for m in mon_re.finditer(masked):
        val = _cn_or_arab_num(m.group(1))
        if val is not None and Decimal(0) < val <= Decimal(120):
            res["months"].append({"norm": _dec_norm(val), "raw": m.group(0).strip(), "pos": m.start()})

    yr_re = re.compile(r"(\d+(?:\.\d+)?|[零〇一二两三四五六七八九十]{1,3})\s*个?\s*年")
    for m in yr_re.finditer(masked):
        val = _cn_or_arab_num(m.group(1))
        if val is not None and Decimal(0) < val <= Decimal(100):
            res["years"].append({"norm": _dec_norm(val), "raw": m.group(0).strip(), "pos": m.start()})

    # 金额（统一折算为「元」）
    amt_re = re.compile(r"(?:[¥￥]\s*[\d,]+(?:\.\d+)?|[\d,]+(?:\.\d+)?\s*(?:万|亿)?\s*(?:元|块钱?)|[" + _CN_CHARS + r"]{1,14}\s*(?:万|亿)?\s*(?:元|块钱?))")
    for m in amt_re.finditer(masked):
        raw = m.group(0).strip()
        body = re.sub(r"^人民币", "", raw).replace("人民币", "").replace("块钱", "元").replace("块", "元")
        body = re.sub(r"^[¥￥]\s*", "", body).strip()
        mult = Decimal(1)
        if body.endswith("亿元") or body.endswith("亿元"):
            pass
        # 去掉单位后缀
        for suf, mult_v in (("亿元", Decimal(100000000)), ("万元", Decimal(10000)), ("亿", Decimal(100000000)),
                            ("万", Decimal(10000)), ("元", Decimal(1))):
            if body.endswith(suf):
                num_part = body[:-len(suf)]
                mult = mult_v
                break
        else:
            num_part = body
        num_part = num_part.replace(",", "").strip()
        d = _cn_or_arab_num(num_part)
        if d is None:
            continue
        yuan = d * mult
        res["amounts"].append({"norm": _dec_norm(yuan), "raw": raw, "pos": m.start()})

    # 比例 / 费率（统一折算为小数，如 5% == 百分之五 -> 0.05）
    rat_re = re.compile(r"(\d+(?:\.\d+)?)\s*%|(百分之|千分之|万分之)\s*(\d+(?:\.\d+)?|[" + _CN_CHARS + r"点]{1,12})")
    for m in rat_re.finditer(masked):
        if m.group(1) is not None:
            pct = Decimal(m.group(1))
            val = pct / Decimal(100)
            disp = m.group(1) + "%"
        else:
            word, ns = m.group(2), m.group(3)
            base = {"百分之": Decimal(100), "千分之": Decimal(1000), "万分之": Decimal(10000)}[word]
            nv = _cn_or_arab_num(ns)
            if nv is None:
                continue
            val = nv / base
            disp = m.group(0).strip()
        res["ratios"].append({"norm": _dec_norm(val), "raw": m.group(0).strip(), "pos": m.start(), "display": disp})

    # 长编号/账号（≥8 位连续数字）
    acc_re = re.compile(r"\d{8,}")
    for m in acc_re.finditer(masked):
        res["longnums"].append({"norm": m.group(0), "raw": m.group(0), "pos": m.start()})

    # 同 kind 内按出现位置排序，返回纯 dict 列表
    for k in PARAM_KIND_ORDER:
        res[k].sort(key=lambda x: x["pos"])
    return res


def param_diff(a_text, b_text):
    """比较两段文本的参数差异（按数值归一比较，45,000元 vs 四万五千元 不算金额变动）。

    返回 [{kind, label, old, new, old_norm, new_norm}]，未配对的新增/删除以占位串标注。
    """
    pa, pb = extract_params(a_text), extract_params(b_text)
    changes = []
    for kind in PARAM_KIND_ORDER:
        ca = Counter(p["norm"] for p in pa[kind])
        cb = Counter(p["norm"] for p in pb[kind])
        # 按首次出现顺序收集净减少/净增加项（保留各自的原始写法用于展示）
        rem_norms, add_norms = [], []
        ccb = Counter(cb)
        for p in pa[kind]:
            if ccb[p["norm"]] > 0:
                ccb[p["norm"]] -= 1
            else:
                rem_norms.append(p)
        cca = Counter(ca)
        for p in pb[kind]:
            if cca[p["norm"]] > 0:
                cca[p["norm"]] -= 1
            else:
                add_norms.append(p)
        if not rem_norms and not add_norms:
            continue
        n = max(len(rem_norms), len(add_norms))
        for i in range(n):
            ra = rem_norms[i] if i < len(rem_norms) else None
            rb = add_norms[i] if i < len(add_norms) else None
            changes.append({
                "kind": kind,
                "label": _KIND_LABELS[kind],
                "old": ra["raw"] if ra else "—（原文无）",
                "new": rb["raw"] if rb else "—（已删除）",
                "old_norm": ra["norm"] if ra else "",
                "new_norm": rb["norm"] if rb else "",
            })
    return changes


def param_conflict(a_text, b_text):
    """判断是否构成「关键参数冲突」（用于禁止当作重复合并）：
    同一类别两边都有值且数值集合完全不相交（如 30日 vs 90日、5% vs 3%）。
    一边信息更全（如都有30日、另一边多写了7日宽限期）不算冲突；中文/阿拉伯写法等价不算冲突。
    """
    pa, pb = extract_params(a_text or ""), extract_params(b_text or "")
    for kind in PARAM_KIND_ORDER:
        sa = {p["norm"] for p in pa[kind]}
        sb = {p["norm"] for p in pb[kind]}
        if sa and sb and not (sa & sb):
            return True
    return False


def date_conflict(d1, d2):
    """事实 date 字段（YYYY / YYYY-MM / YYYY-MM-DD）冲突判断：粗精度与落在其中的细精度兼容。"""
    d1, d2 = str(d1 or "").strip(), str(d2 or "").strip()
    if not d1 or not d2 or not re.match(r"^\d{4}", d1) or not re.match(r"^\d{4}", d2):
        return False
    if len(d1) == len(d2):
        return d1 != d2
    short, long = (d1, d2) if len(d1) < len(d2) else (d2, d1)
    return not long.startswith(short)


# ---------------- 条款切分与精确比对 ----------------

_CLAUSE_HEAD_RE = re.compile(
    r"^(第[零〇一二三四五六七八九十百千0-9]+条(?:之[一二三四五六七八九十0-9]+)?"
    r"|[一二三四五六七八九十]+[、.．]\s*"
    r"|[（(][一二三四五六七八九十0-9]+[)）]\s*"
    r"|\d+(?:\.\d+){1,3}(?:\s+|$)|\d+[、．]\s*)"
)


def _compact(s):
    return re.sub(r"\s+", "", s or "")


def _clause_key_of(text):
    """返回顶层或带层级条款编号归一键（仅用于唯一条款键自动配对）。"""
    m = re.match(r"^第([零〇一二三四五六七八九十百千0-9]+)条", text)
    if m:
        v = m.group(1)
        n = int(v) if v.isdigit() else cn_to_int(v)
        return f"art:{n if n is not None else v}"
    m = re.match(r"^(\d+(?:\.\d+){1,3})", text)
    if m:
        return "num:" + m.group(1)
    m = re.match(r"^([一二三四五六七八九十]+)[、.．]", text)
    if m:
        n = cn_to_int(m.group(1))
        return f"cn:{n if n is not None else m.group(1)}"
    return None


def _clause_label_of(text, fallback_idx):
    m = re.match(r"^(\s*(?:第[零〇一二三四五六七八九十百千0-9]+条(?:之[一二三四五六七八九十0-9]+)?"
                 r"|[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十0-9]+[)）]|\d+(?:\.\d+){0,3}))", text)
    if m:
        return m.group(1).strip()
    return f"段落{fallback_idx}"


def split_clauses(text):
    """把合同文本切成条款单元（按条号/序号行切分，忽略纯空行；无编号长文本按句切分）。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = text.split("\n")
    blocks = []
    cur = None  # {text_lines, line_no, key, label}
    for ln_idx, raw in enumerate(raw_lines, 1):
        line = raw.strip()
        if not line:
            continue
        is_head = bool(_CLAUSE_HEAD_RE.match(line))
        if is_head or cur is None:
            if cur is not None and _compact("\n".join(cur["lines"])):
                blocks.append(cur)
            cur = {"lines": [line], "line_no": ln_idx}
        else:
            cur["lines"].append(line)
    if cur is not None and _compact("\n".join(cur["lines"])):
        blocks.append(cur)

    # 无编号短文本或单行超长文本：单块若超 180 字且无明显编号，按句子再细分，避免整篇挤成一坨
    refined = []
    if len(blocks) <= 2:
        for b in blocks:
            body = "\n".join(b["lines"])
            key = _clause_key_of(body)
            if not key and len(_compact(body)) > 120:
                sents = [s for s in re.split(r"(?<=[。；])", body) if _compact(s)]
                for s in sents:
                    refined.append({"text": s.strip(), "line_no": b["line_no"]})
                continue
            refined.append({"text": body.strip(), "line_no": b["line_no"]})
    else:
        for b in blocks:
            refined.append({"text": "\n".join(b["lines"]).strip(), "line_no": b["line_no"]})

    out = []
    for i, r in enumerate(refined, 1):
        out.append({"idx": i, "key": _clause_key_of(r["text"]), "label": _clause_label_of(r["text"], i),
                    "text": r["text"], "norm": _compact(r["text"]), "line_no": r["line_no"]})
    return out


def _sim(a, b):
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _lis_indices(seq):
    """求 seq（target idx 序列）的最长递增子序列在原序列中的下标集合，保证锚点顺序一致。"""
    n = len(seq)
    if n == 0:
        return set()
    dp = [1] * n
    prev = [-1] * n
    best, best_i = 1, 0
    for i in range(n):
        for j in range(i):
            if seq[j] < seq[i] and dp[j] + 1 > dp[i]:
                dp[i] = dp[j] + 1
                prev[i] = j
        if dp[i] > best:
            best, best_i = dp[i], i
    keep = set()
    k = best_i
    while k != -1:
        keep.add(k)
        k = prev[k]
    return keep


def _align_segments(a_seg, b_seg):
    """对两段相邻锚点之间的条款块做顺序内配对（未配对的新增/删除单独列出）。"""
    pairs = []
    i = j = 0
    while i < len(a_seg) and j < len(b_seg):
        a, b = a_seg[i], b_seg[j]
        r = _sim(a["norm"], b["norm"])
        if r >= 0.92 or (r >= 0.45 and len(a["norm"]) >= 4):
            pairs.append((a, b))
            i += 1
            j += 1
            continue
        # 前看 1~3 步找更优对应（插入或删除）
        best_a_step = 0
        best_b_step = 0
        best_score = r
        for da in range(0, 4):
            for db in range(0, 4):
                if da == 0 and db == 0:
                    continue
                if i + da >= len(a_seg) or j + db >= len(b_seg):
                    continue
                aa, bb = a_seg[i + da], b_seg[j + db]
                sc = _sim(aa["norm"], bb["norm"]) - 0.08 * (da + db)
                if sc > best_score + 0.05:
                    best_score = sc
                    best_a_step, best_b_step = da, db
        if best_a_step == 0 and best_b_step == 0:
            # 没有更优配对：若当前两边相似度都极低，作为一条删 + 一条增成对输出但标记独立
            pairs.append((a, None))
            i += 1
        else:
            for da in range(best_a_step):
                pairs.append((a_seg[i + da], None))
            for db in range(best_b_step):
                pairs.append((None, b_seg[j + db]))
            i += best_a_step
            j += best_b_step
            # 进入下一轮让 i, j 处的两项重新比较配对
            if i < len(a_seg) and j < len(b_seg):
                continue
    for k in range(i, len(a_seg)):
        pairs.append((a_seg[k], None))
    for k in range(j, len(b_seg)):
        pairs.append((None, b_seg[k]))
    return pairs


def align_clauses(base_clauses, target_clauses):
    """对齐两版条款列表，返回 [(base_clause|None, target_clause|None), ...]。"""
    bmap, tmap = {}, {}
    for i, b in enumerate(base_clauses):
        if b["key"]:
            bmap.setdefault(b["key"], []).append(i)
    for j, t in enumerate(target_clauses):
        if t["key"]:
            tmap.setdefault(t["key"], []).append(j)

    anchor_bi = []
    anchor_ti = []
    used_b, used_t = set(), set()
    for k, blist in bmap.items():
        tlist = tmap.get(k) or []
        if len(blist) == 1 and len(tlist) == 1:
            i, j = blist[0], tlist[0]
            anchor_bi.append(i)
            anchor_ti.append(j)
    if anchor_bi:
        order = sorted(range(len(anchor_bi)), key=lambda x: anchor_bi[x])
        lis_local = _lis_indices([anchor_ti[x] for x in order])
        chosen = [(anchor_bi[order[p]], anchor_ti[order[p]]) for p in range(len(order)) if p in lis_local]
        chosen.sort()
    else:
        chosen = []
    for i, j in chosen:
        used_b.add(i)
        used_t.add(j)

    # 组装锚点切出的区间
    out = []
    pb = pt = 0
    anchors_full = chosen + [(len(base_clauses), len(target_clauses))]
    for bi, tj in anchors_full:
        a_seg = [base_clauses[k] for k in range(pb, bi) if k not in used_b]
        b_seg = [target_clauses[k] for k in range(pt, tj) if k not in used_t]
        out.extend(_align_segments(a_seg, b_seg))
        if bi < len(base_clauses) and tj < len(target_clauses):
            out.append((base_clauses[bi], target_clauses[tj]))
        pb, pt = bi + 1, tj + 1
    return out


def _diff_html(a_text, b_text):
    """对去空白后的两段文本做字符级 diff，返回 (a_html, b_html, hunks, lossless_ok)。"""
    a, b = _compact(a_text), _compact(b_text)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    a_parts, b_parts = [], []
    hunks = []
    recon_a, recon_b = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        sa, sb = a[i1:i2], b[j1:j2]
        recon_a.append(sa)
        recon_b.append(sb)
        if tag == "equal":
            esc_a, esc_b = html.escape(sa), html.escape(sb)
            a_parts.append(esc_a)
            b_parts.append(esc_b)
        else:
            if sa:
                a_parts.append(f'<del class="cd-del">{html.escape(sa)}</del>')
            if sb:
                b_parts.append(f'<ins class="cd-ins">{html.escape(sb)}</ins>')
            hunks.append({"tag": tag, "old": sa, "new": sb})
    ok = ("".join(recon_a) == a) and ("".join(recon_b) == b)
    for h in hunks:
        # 非 equal 片段必须能在各自原文中逐字找到（verify substring）
        if h["old"] and h["old"] not in a:
            ok = False
        if h["new"] and h["new"] not in b:
            ok = False
    return "".join(a_parts), "".join(b_parts), hunks, ok


_PAYMENT_WORDS = re.compile(r"付款|支付|结算|价款|货款|工程款|租金|服务费|预付款|尾款|质保金|保证金|违约金|收款|账户")


def clause_diff(base_text, target_text, base_label="基准版本", target_label="对照版本"):
    """两版文本精确比对主入口（纯确定性计算，不调大模型）。"""
    bc = split_clauses(base_text)
    tc = split_clauses(target_text)
    aligned = align_clauses(bc, tc)
    items = []
    all_param_changes = []
    hunks_total = 0
    for seq, (b, t) in enumerate(aligned, 1):
        bt, tt = (b["text"] if b else ""), (t["text"] if t else "")
        if b and t:
            status = "unchanged" if b["norm"] == t["norm"] else "changed"
        elif b:
            status = "deleted"
        else:
            status = "added"

        a_html, b_html, hunks, lossless = _diff_html(bt, tt) if status != "unchanged" else (
            html.escape(_compact(bt)), html.escape(_compact(tt)), [], True)
        hunks_total += len(hunks)
        pchanges = param_diff(bt, tt) if status != "unchanged" else []
        pay_rel = bool(_PAYMENT_WORDS.search(bt + tt))
        high_reasons = []
        if pchanges:
            high_reasons.append(f"{len(pchanges)} 项关键数值/日期变动")
        if pay_rel and status != "unchanged":
            high_reasons.append("付款/结算/账户相关条款文字变动")
        severity = "high" if high_reasons else "normal"
        labels = []
        if b:
            labels.append(b["label"])
        if t and (not b or t["label"] != b["label"]):
            labels.append(f"对照:{t['label']}")
        clabel = " / ".join(labels) or f"第{seq}段"

        for pc in pchanges:
            all_param_changes.append({"seq": seq, "clause": clabel, "payment_related": pay_rel, **pc})

        items.append({
            "seq": seq,
            "status": status,
            "severity": severity,
            "high_reasons": high_reasons,
            "payment_related": pay_rel,
            "clause_label": clabel,
            "base_label": b["label"] if b else "—",
            "target_label": t["label"] if t else "—",
            "base_line": b["line_no"] if b else None,
            "target_line": t["line_no"] if t else None,
            "base_text": bt,
            "target_text": tt,
            "base_html": a_html,
            "target_html": b_html,
            "param_changes": pchanges,
            "lossless_ok": lossless,
        })

    counts = {
        "base_clauses": len(bc),
        "target_clauses": len(tc),
        "unchanged": sum(1 for x in items if x["status"] == "unchanged"),
        "changed": sum(1 for x in items if x["status"] == "changed"),
        "added": sum(1 for x in items if x["status"] == "added"),
        "deleted": sum(1 for x in items if x["status"] == "deleted"),
        "high_items": sum(1 for x in items if x["severity"] == "high"),
        "param_change_entries": len(all_param_changes),
    }
    all_lossless = all(x["lossless_ok"] for x in items)
    if not all_lossless:
        raise RuntimeError("内部自检失败：diff 重建文本与原条款不一致")
    return {
        "ok": True,
        "mode": "diff",
        "engine": "deterministic-exact-diff",
        "used_llm": False,
        "credits": 0,
        "base_label": base_label,
        "target_label": target_label,
        "counts": counts,
        "param_changes": all_param_changes,
        "high_risk": [x for x in items if x["severity"] == "high"],
        "clauses": items,
        "verified": {"lossless": True, "checked_clauses": len(items), "non_equal_hunks": hunks_total},
        "note": "确定性逐字比对（忽略换行空白排版，其余字符含标点数字逐一比对）；关键参数按数值归一比对（三十日=30日、四万五千元=45,000元）。未调用大模型，不扣算力。",
    }


def key_terms_register(text, material_label="待审文本"):
    """单份文本关键数字清单：把所有含期限/金额/比例/日期或付款关键词的条款逐条照录列出并标注参数。

    零模型：用于只上传一份合同（没有历史版本可比对）时人工核对条款数字不被改写。
    每条 value 的 raw 必须能在该条款原文中逐字找到（硬断言）。
    """
    cs = split_clauses(text)
    rows = []
    for c in cs:
        params = extract_params(c["text"])
        flat = []
        for kind in PARAM_KIND_ORDER:
            for p in params[kind]:
                assert p["raw"] in c["text"] or p["raw"].replace(" ", "") in c["text"].replace(" ", ""), (p["raw"], c["text"])
                flat.append({"kind": kind, "label": _KIND_LABELS[kind], "value": p["raw"], "norm": p["norm"]})
        pay_rel = bool(_PAYMENT_WORDS.search(c["text"]))
        has_crit = any(k in ("days", "months", "years", "amounts", "ratios") for k in set(x["kind"] for x in flat))
        if flat or pay_rel:
            rows.append({
                "seq": len(rows) + 1,
                "clause_label": c["label"],
                "line_no": c["line_no"],
                "payment_related": pay_rel,
                "param_count": len(flat),
                "params": flat,
                "param_text": "；".join(f"{p['label']}：{p['value']}" for p in flat) or "—",
                "verbatim": c["text"],
                "verbatim_html": html.escape(_compact(c["text"])),
                "param_chips": [{k: p[k] for k in ("kind", "label", "value")} for p in flat],
            })
    return {
        "ok": True,
        "mode": "register",
        "engine": "deterministic-key-terms-register",
        "used_llm": False,
        "credits": 0,
        "material_label": material_label,
        "counts": {
            "total_clauses": len(cs),
            "listed_clauses": len(rows),
            "payment_related_clauses": sum(1 for r in rows if r["payment_related"]),
            "param_occurrences": sum(r["param_count"] for r in rows),
        },
        "rows": rows,
        "verified": {"all_values_in_verbatim": True},
        "note": "确定性规则提取，条款原文照录未改写，每个数值均能在该行原文中逐字找到；供合同审核逐项核对期限、金额、比例。未调用大模型。",
    }


# ---------------- 可打印 HTML 报告 ----------------

_REPORT_CSS = """
body{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;margin:28px;color:#1f2937;line-height:1.65;background:#fff}
h1{font-size:22px;margin:0 0 8px} .meta{color:#6b7280;font-size:13px;margin-bottom:16px}
.chips{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}
.chip{background:#f3f4f6;border-radius:6px;padding:6px 12px;font-size:13px}
.chip b{font-size:18px;margin-left:4px}
.high-box{border:1px solid #fecaca;background:#fff7f7;border-radius:8px;padding:12px 16px;margin:14px 0}
.high-box h2{font-size:16px;color:#b91c1c;margin:0 0 8px}
table{width:100%;border-collapse:collapse;font-size:13px;margin:8px 0 18px}
th,td{border:1px solid #e5e7eb;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#f9fafb}
.old-v{color:#b91c1c;font-weight:700;text-decoration:line-through}.new-v{color:#b91c1c;font-weight:700}
.cd-del{background:#fee2e2;color:#991b1b;text-decoration:line-through;padding:0 2px;border-radius:2px}
.cd-ins{background:#dcfce7;color:#166534;padding:0 2px;border-radius:2px;text-decoration:none;font-weight:600}
.item{border:1px solid #e5e7eb;border-radius:8px;margin:10px 0;padding:10px 12px}
.item.high{border-color:#f87171;border-left:5px solid #dc2626}
.tag{display:inline-block;font-size:12px;border-radius:4px;padding:1px 7px;margin-right:6px;background:#e5e7eb}
.tag.high{background:#fee2e2;color:#b91c1c}.tag.st{background:#eef2ff;color:#3730a3}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}
.colbox{background:#fafafa;border:1px solid #f0f0f0;border-radius:6px;padding:8px 10px;font-size:13.5px;word-break:break-word}
.coltitle{font-size:12px;color:#6b7280;margin-bottom:4px}
.paramline{font-size:12.5px;color:#b91c1c;font-weight:600;margin-top:6px}
.bar{margin:14px 0;font-size:13px}.bar button{padding:5px 12px;margin-right:6px;border:1px solid #d1d5db;border-radius:6px;background:#fff;cursor:pointer}
@media print{.bar{display:none}.item{break-inside:avoid}}
"""


def render_html_report(data):
    """生成可离线保存/打印的 HTML 报告（diff 或 register 两种模式自适应）。"""
    e = html.escape
    out = ["<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'><title>",
           e("条款精确比对报告" if data["mode"] == "diff" else "合同关键数字核对清单"),
           "</title><style>", _REPORT_CSS, "</style></head><body>"]
    if data["mode"] == "diff":
        c = data["counts"]
        out.append(f"<h1>条款精确比对报告</h1><div class='meta'>基准版：{e(data['base_label'])} ｜ 对照版：{e(data['target_label'])} ｜ 引擎：确定性逐字比对（未调用大模型，0 算力）</div>")
        out.append("<div class='chips'>")
        for label, v in (("基准条款", c["base_clauses"]), ("对照条款", c["target_clauses"]), ("未变", c["unchanged"]),
                         ("修改", c["changed"]), ("新增", c["added"]), ("删除", c["deleted"]),
                         ("高风险条款", c["high_items"]), ("数值/日期变动项", c["param_change_entries"])):
            out.append(f"<div class='chip'>{label}<b>{v}</b></div>")
        out.append("</div>")
        if data["param_changes"]:
            out.append("<div class='high-box'><h2>关键数值 / 日期参数变动一览（置顶核对）</h2><table><thead><tr><th>#</th><th>条款</th><th>参数类型</th><th>基准版</th><th>对照版</th><th>关联</th></tr></thead><tbody>")
            for i, pc in enumerate(data["param_changes"], 1):
                tag = "付款/结算相关" if pc["payment_related"] else "其他"
                out.append(f"<tr><td>{i}</td><td>{e(pc['clause'])}</td><td>{e(pc['label'])}</td>"
                           f"<td class='old-v'>{e(pc['old'])}</td><td class='new-v'>{e(pc['new'])}</td><td>{tag}</td></tr>")
            out.append("</tbody></table></div>")
        out.append("<div class='bar'>筛选：<button onclick='fil(0)'>全部条款</button><button onclick='fil(1)'>只看有改动</button>"
                   "<button onclick='fil(2)'>只看高风险</button></div>")
        out.append("<div id='list'>")
        for it in data["clauses"]:
            cls = "item high" if it["severity"] == "high" else "item"
            st_cn = {"unchanged": "未变", "changed": "修改", "added": "对照新增", "deleted": "基准有/对照删"}[it["status"]]
            hide_cls = "0" if it["status"] != "unchanged" else "1"
            out.append(f"<div class='{cls}' data-chg='{hide_cls}' data-high='{1 if it['severity']=='high' else 0}'>")
            out.append(f"<div><span class='tag st'>{e(st_cn)}</span>")
            if it["severity"] == "high":
                out.append("<span class='tag high'>高优先核对</span>")
            out.append(f"<b>{e(it['clause_label'])}</b></div>")
            if it["base_text"] and it["target_text"]:
                out.append(f"<div class='cols'><div class='colbox'><div class='coltitle'>基准版（{e(it['base_label'])}）</div>{it['base_html']}</div>"
                           f"<div class='colbox'><div class='coltitle'>对照版（{e(it['target_label'])}）</div>{it['target_html']}</div></div>")
            elif it["base_text"]:
                out.append(f"<div class='colbox' style='margin-top:6px'><div class='coltitle'>仅基准版存在（对照版已删除）</div>{it['base_html']}</div>")
            else:
                out.append(f"<div class='colbox' style='margin-top:6px'><div class='coltitle'>仅对照版新增</div>{it['target_html']}</div>")
            if it["param_changes"]:
                ptxt = "；".join(f"{pc['label']}：{e(pc['old'])} → {e(pc['new'])}" for pc in it["param_changes"])
                out.append(f"<div class='paramline'>参数变动：{ptxt}</div>")
            out.append("</div>")
        out.append("</div><script>function fil(m){var els=document.querySelectorAll('.item');for(var i=0;i<els.length;i++){var e=els[i];var show=m===0||(m===1&&e.dataset.chg==='0')||(m===2&&e.dataset.high==='1');e.style.display=show?'':'none';}}</script>")
    else:
        c = data["counts"]
        out.append(f"<h1>合同关键数字核对清单</h1><div class='meta'>材料：{e(data['material_label'])} ｜ 确定性规则照录，共 {c['listed_clauses']} 条含期限/金额/比例或付款内容（原文件共 {c['total_clauses']} 段）｜未调用大模型</div>")
        out.append("<div class='high-box'><h2>使用说明</h2>下表每一条均把含期限、金额、比例、日期或付款约定的条款<b>逐字照录</b>，并将数值单列出来供审核人核对。核对时以右列原文为准，模型未参与提取。</div>")
        out.append("<table><thead><tr><th>#</th><th>条款</th><th>提取数值（原样）</th><th>条款原文（照录）</th></tr></thead><tbody>")
        for r in data["rows"]:
            tag = " <span class='tag high'>涉支付</span>" if r["payment_related"] else ""
            out.append(f"<tr><td>{r['seq']}</td><td>{e(r['clause_label'])}{tag}</td><td>{e(r['param_text'])}</td><td>{r['verbatim_html']}</td></tr>")
        out.append("</tbody></table>")
    out.append(f"<div class='meta'>{e(data.get('note') or '')}</div></body></html>")
    return "".join(out)
