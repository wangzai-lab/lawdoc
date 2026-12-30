#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 调用（OpenAI 兼容）+ 结构化抽取。"""
import json
import os
import re
import threading
import time

import httpx

MOCK = os.environ.get("LAWDOC_LLM_MOCK", "") == "1"


def _mock_sleep():
    """测试用：LAWDOC_MOCK_DELAY=秒 让 mock 模型慢一点，好观察进度面板。"""
    try:
        d = float(os.environ.get("LAWDOC_MOCK_DELAY", "0") or 0)
    except ValueError:
        d = 0.0
    if d > 0:
        time.sleep(d)

def norm_date(date, cert):
    """把模型给的日期归一成规范形式：YYYY-MM-DD / YYYY-MM / YYYY。
    「2026年10月3日」「2026/10」「2026.10」「2026-10 month」都能收进来；
    精度缺失时按已有位数补 date_certainty，认不出就原样返回。"""
    raw = str(date or "").strip()
    s = (raw.replace("年", "-").replace("月", "-").replace("日", "")
         .replace("/", "-").replace(".", "-").replace(" ", "-").strip("-"))
    c = str(cert or "").strip().lower()
    s = re.sub(r"^[^\d]*", "", s)
    m = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", s)
    if not m:
        return raw, c
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if d and 1 <= int(d) <= 31 and 1 <= int(mo) <= 12:
        return f"{y}-{int(mo):02d}-{int(d):02d}", c or "day"
    if mo and 1 <= int(mo) <= 12:
        return f"{y}-{int(mo):02d}", c or "month"
    return y, c or "year"


EXTRACT_SYSTEM = """你是法律事实抽取器，只做搬运，不作法律判断。
从材料中抽取事实及结构化要素，输出严格的 JSON（不要 markdown 代码块、不要解释），结构：
{
 "case": {"title": "案件名（如：XX与XX买卖合同纠纷）", "program": "程序（一审/二审/复议/仲裁 等）", "cause": "案由"},
 "materials": [{"mid": "M01", "name": "材料名", "medium": "text", "submitted_by": "原告/申请人 等", "evidence_prefix": "原证"}],
 "parties": [{"pid": "P1", "name": "当事人名称", "aliases": ["原告"], "roles_verbatim": ["原告"], "source": []}],
 "facts": [{"fid": "F001", "date": "YYYY-MM-DD 或 YYYY-MM（认不准按最粗精度）", "date_certainty": "day|month|year|range",
            "item": "动词+宾语（≤15字，不带定性词）", "content": "照录原文，不改写不概括",
            "etype": "comm|agree|pay|perf|notice|decision|proc|other",
            "amount": 数字或 null, "key": true/false,
            "parties": ["P1"], "mid": "M01", "locator": "页码或段落", "evidence_no": "原证1 或 null",
            "evidence_status": "有书证/无书证 等", "new_evidence": false}],
 "claims": [{"cid": "C1", "by": "P1", "text": "诉讼请求/主张（照录）", "basis": "依据，可空"}],
 "issues": [{"iid": "I1", "title": "争议焦点（中立短句）", "claim": "一方主张（照录）", "counter": "对方抗辩（照录，没有就空）", "focus": "待证事实/法院审查要点", "fact_fids": ["F001"]}],
 "relations": [{"rid": "R1", "from": "P1", "to": "P2", "kind": "合同/借贷/买卖/担保/侵权/劳动/投资/其他", "object": "标的", "basis": "合同第x条/材料出处", "fact_fid": "F001"}],
 "uncertainties": ["不确定之处"]
}
规则：
1. content 尽量原文照录（去掉多余空白），不要编造；date 必须按已知的最粗精度填上：只知年份填 YYYY、只知月份填 YYYY-MM、只知日期填 YYYY-MM-DD，date_certainty 与所填精度一致；确实没有任何日期线索才留空（date 为 null）。
2. 没有证据编号的事实 evidence_no 填 null。
3. 材料互相矛盾就各自照录，不修正、不替谁说话。
4. 字符串内部引用原文一律用中文弯引号“ ”，严禁在 JSON 字符串值里直接放未转义的英文双引号 "；所有 JSON 必须完整闭合。
4. etype 取最接近的事件类型键；amount 只在原文有明确金额时填数字（元），否则 null；key 表示关键事实。
5. claims / issues / relations 只写材料里明确写明的内容，材料没写就留空数组，不要推测。
6. 只抽与本案争议有关的事实：与本案当事人之间的权利义务、案涉标的、争议形成、程序节点直接相关的才抽。下列内容一律不抽（除非它本身就是争议对象）：
    "   - 格式条款、附则、落款、生效/份数条款（「本协议一式两份」「自签字盖章之日起生效」「未尽事宜另行协商」「适用中华人民共和国法律」「本规则自2020年施行」等纯程序性套话）。注意：当合同/协议本身为审查对象或争议标的时，付款期限（如30日内付款）、价款金额、付款比例、交付期限、违约责任等核心条款必须抽取并照录全部数字与单位，不得当作无关格式条款漏掉；\n"
   - 抬头、具状人/签名/日期栏、送达地址、附件清单、法条引用、政策宣贯、与本案当事人和标的无关的背景介绍或他人他事；
    "   - 完全重复的重复记录合并（同一事实字面与关键数值完全一致时只抽一条，locator 记最清楚的那处）。**但只要期限天数、金额、比例、日期任一数值不同（如「30日内付款」与「90日内付款」、「三十日」与「九十日」），就属于不同约定或矛盾记载，必须各自单独抽成一条 facts，绝不可合并或只抽其一**；\n"
   拿不准与本案件有无关系就不抽，宁缺勿滥。
7. 主题以起诉状为准：材料里有「民事/行政起诉状（或起诉书）」时，case.title / case.cause / case.program、各当事人的原告/被告地位、claims（诉讼请求）一律取自该起诉状；其他材料（证据册、证据清单、回复函、议事规则、合同、对账单等）只用于补充事实与证据出处，不得改写案由、不得改变诉讼地位、不得把与诉讼请求无关的事项写成 claims 或 issues。没有起诉状时，以申请书/答辩状定主题，并在 uncertainties 写明「未提供起诉状，主题按 <文书名> 确定」。
   证据册/证据清单里泛称的「原告」「被告」「业主」「业主委员会」归到起诉状的当事人（写进其 aliases），不要另建 pid。
8. 只输出 JSON。"""


ANALYZE_SYSTEM = """你是法律争点分析助手，只依据给定的事实底稿归纳「诉讼请求/主张、争议焦点、法律关系」，不做定性结论。
输出严格的 JSON（不要 markdown 代码块、不要解释）：
{
 "claims": [{"cid": "C1", "by": "P1（当事人 pid）", "text": "诉讼请求或主张（照录/紧贴原文）", "basis": "依据条款或出处，可空"}],
 "issues": [{"iid": "I1", "title": "争议焦点（中立短句，≤20字）", "requirement": "该争点对应的要件（可空）", "decisive": false, "claim": "一方主张", "counter": "对方抗辩（无则空字符串）", "focus": "待证事实/法院审查要点", "fact_fids": ["F001"]}],
 "relations": [{"rid": "R1", "from": "P1", "to": "P2", "kind": "合同/借贷/买卖/担保/侵权/劳动/投资/其他", "object": "标的", "basis": "条款/材料出处", "fact_fid": "F001"}],
 "note": "一句话说明缺哪些信息"
}
规则：
1. issues 每条必须挂 1 条以上已存在的事实编号（fact_fids），至少覆盖关键事实和存在争议的事实。
2. claims / relations 只写底稿里能支撑的内容；当事人 pid 必须来自 parties 列表。
3. 与 claims 有关的已有条目可保留并补全，编号沿用；**与 claims 无关的旧 issue 要删掉**（比如来自履职申请、其他文书、其他费用/其他人员资格的争点），不要因为底稿里有就照抄。不要编造事实编号或当事人。
4. 以底稿 claims（起诉状诉讼请求）为纲：每条 issue 必须服务于某个 claim 是否成立（补贴发没发对、程序合不合法、该不该返还等）；与 claims 无关的事项（其他纠纷、其他费用、其他人员资格等）不要列为 issue，可写进 note。claims 已有则只可补全 basis，不要新增或改写；claims 为空时才从事实归纳。
5. 每条 issue 给 requirement（该争点要审查的要件/规则，一句话，可空），并标 decisive：该争点成立与否直接决定某项诉讼请求成立与否的，decisive=true（最多 3 条，宁少勿滥），其余 false。
6. 只输出 JSON。"""


def _escape_inner_quotes(s: str) -> str:
    """把字符串值内部未转义的英文双引号（后接非 ,}]: 结构的字符）转义为 \"，保留原意。"""
    out = []
    in_str = False
    esc = False
    n = len(s)
    for i, ch in enumerate(s):
        if not in_str:
            out.append(ch)
            if ch == '"':
                in_str = True
            continue
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            nxt = s[j] if j < n else ""
            if nxt in (",", "}", "]", ":") or nxt == "":
                in_str = False
                out.append(ch)
            else:
                out.append('\\"')
            continue
        out.append(ch)
    return "".join(out)


def _try_json_loads(s: str):
    for cand in (s, re.sub(r",\s*([}\]])", r"\1", s)):
        try:
            return json.loads(cand, strict=False)
        except Exception:
            pass
        # 再试修复未转义内引号后的版本
        try:
            fixed = _escape_inner_quotes(re.sub(r",\s*([}\]])", r"\1", cand))
            if fixed != cand:
                return json.loads(fixed, strict=False)
        except Exception:
            pass
    return None


def _parse_json(text: str):
    """从模型输出取 JSON 对象：容忍 <think>、markdown 围栏、前后废话、尾逗号、字符串内换行与未转义英文引号；
    整体损坏时再尝试逐字段抢救（至少拿到完整 facts 数组）。"""
    text = re.sub(r"<think>.*?</think>", "", (text or ""), flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    elif text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    for cand in (text, text[: text.rfind("}") + 1] if "}" in text else text):
        r = _try_json_loads(cand)
        if isinstance(r, dict):
            return r
    # 逐字段抢救：字符串内引号修复后，用 raw_decode 在已修复文本上按偏移取各顶层键的值
    try:
        fixed = _escape_inner_quotes(re.sub(r",\s*([}\]])", r"\1", text))
        dec = json.JSONDecoder(strict=False)
        out = {}
        for k in ("case", "materials", "parties", "facts", "claims", "issues", "relations", "uncertainties"):
            for mm in re.finditer(r'"' + k + r'"\s*:\s*', fixed):
                pos = mm.end()
                try:
                    val, _ = dec.raw_decode(fixed, pos)
                    out[k] = val
                    break
                except Exception:
                    continue
        if isinstance(out.get("facts"), list):
            return out
    except Exception:
        pass
    return None


def chat(base_url: str, api_key: str, model: str, messages, timeout=None, temperature=0.0, max_tokens=None):
    """返回 (content, prompt_tokens, completion_tokens, finish_reason, credits)。异常向上抛。
    max_tokens 默认 MAX_OUT_TOKENS（16k，deepseek-v4.1 实测可接受）；上游若因 max_tokens 报 400 自动退回 8000。
    读超时默认 LAWDOC_LLM_TIMEOUT=900s（high/max 档一个 5k 字块能跑 3–5 分钟，300s 会把整次多块抽取打断），
    超时/网络错按 LAWDOC_LLM_RETRIES=1 重试一次。"""
    if MOCK:
        _mock_sleep()
        # 测试模式：按材料数造一条固定事实，返回固定用量
        user_text = "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")
        facts = [{
            "fid": "F001", "date": "2025-01-01", "date_certainty": "day",
            "item": "提交材料", "content": (user_text.strip().splitlines() or ["（空）"])[0][:200],
            "parties": ["P1"], "mid": "M01", "locator": "第1页", "evidence_no": "原证1",
            "evidence_status": "有书证", "new_evidence": False,
        }]
        payload = {"case": {"title": "测试案件", "program": "一审", "cause": "买卖合同纠纷"},
                   "materials": [{"mid": "M01", "name": "测试材料", "medium": "text",
                                  "submitted_by": "原告", "evidence_prefix": "原证"}],
                   "parties": [{"pid": "P1", "name": "原告方", "aliases": ["原告"],
                                "roles_verbatim": ["原告"], "source": ["F001"]}],
                   "facts": facts,
                   "claims": [{"cid": "C1", "by": "P1", "text": "请求判令被告履行合同", "basis": ""}],
                   "issues": [{"iid": "I1", "title": "合同是否成立", "claim": "合同已成立并生效", "counter": "未见签署", "focus": "签署页", "fact_fids": ["F001"]}],
                   "relations": [{"rid": "R1", "from": "P1", "to": "P1", "kind": "合同", "object": "买卖合同", "basis": "测试材料", "fact_fid": "F001"}],
                   "uncertainties": []}
        fr = "stop"
        if _MOCK_TRUNC[0] > 0:
            _MOCK_TRUNC[0] -= 1
            fr = "length"
        return json.dumps(payload, ensure_ascii=False), 1200, 600, fr, 0.0

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    mt = int(max_tokens or MAX_OUT_TOKENS)
    body = {"model": model, "messages": messages, "temperature": temperature,
            "max_tokens": mt, "stream": False}
    tout = float(timeout or os.environ.get("LAWDOC_LLM_TIMEOUT", "900") or 900)
    retries = int(os.environ.get("LAWDOC_LLM_RETRIES", "1") or 0)
    to = httpx.Timeout(connect=20.0, read=tout, write=60.0, pool=20.0)
    r = None
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=to) as client:
                r = client.post(url, headers=headers, json=body)
                if r.status_code == 400 and mt > 8000 and "max_tokens" in r.text:
                    # 有的上游只认 8k 上限：退回 8k 再试一次（截断由外层对半重试兜）
                    body["max_tokens"] = 8000
                    r = client.post(url, headers=headers, json=body)
            break
        except (httpx.TimeoutException, httpx.TransportError) as e:
            if attempt >= retries:
                raise RuntimeError(f"上游超时/网络失败（单次读超时 {int(tout)}s，已重试 {retries} 次）：{e}") from e
            time.sleep(5)
    if r.status_code >= 400:
        raise RuntimeError(f"上游 {r.status_code}: {r.text[:400]}")
    text = r.text.strip()
    if text.startswith("data:") or "\ndata:" in text[:200]:
        # EasyAI 的 /api/v1 默认返回 SSE，即使 stream:false
        last = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                s = line[5:].strip()
                if s and s != "[DONE]":
                    try:
                        last = json.loads(s)
                    except Exception:
                        pass
        if not last:
            raise RuntimeError("SSE 响应里没有可解析的数据")
        data = last
    else:
        data = json.loads(text)
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"上游返回空 choices: {json.dumps(data, ensure_ascii=False)[:300]}")
    content = (choices[0].get("message") or {}).get("content") or ""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    fr = choices[0].get("finish_reason") or ""
    u = data.get("usage") or {}
    pt = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
    ct = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
    cr = 0.0
    for _b in (data.get("billings") or []):
        _r = _b.get("result") or {}
        for _v in _r.values():
            try:
                cr += float(_v)
            except Exception:
                pass
    return content, pt, ct, fr, cr


# ---------- 切块 / 合并 / 引用校验 ----------
# 目的：长材料不再被 text[:12000] 静默截断；输出被截断（finish_reason=length）时自动对半再分重试；
# 抽完对「照录是否真在原文」「pid/mid/fact_fid 是否存在」做机器校验，问题写进 uncertainties。

CHUNK_CHARS = int(os.environ.get("LAWDOC_CHUNK_CHARS", "5000") or 5000)
MAX_OUT_TOKENS = int(os.environ.get("LAWDOC_MAX_TOKENS", "16000") or 16000)
CHUNK_OVERLAP = 300
_MOCK_TRUNC = [int(os.environ.get("LAWDOC_MOCK_TRUNCATE", "0") or 0)]
_PROGRESS_HOOK = [None]
_PROGRESS_HOOKS = {}   # thread_ident -> cb（并发抽取时各任务只看自己线程的进度）


def set_progress_hook(cb):
    """抽取逐块进度回调 cb(done, total, label)；传 None 清除（按线程隔离）。"""
    _PROGRESS_HOOK[0] = cb
    k = threading.get_ident()
    if cb is None:
        _PROGRESS_HOOKS.pop(k, None)
    else:
        _PROGRESS_HOOKS[k] = cb


def _notify_progress(done, total, label=""):
    cb = _PROGRESS_HOOKS.get(threading.get_ident()) or _PROGRESS_HOOK[0]
    if cb:
        try:
            cb(done, total, label)
        except Exception:
            pass
_PUNCT = " \t\r\n，。、；：？！“”‘’\"'（）()《》〈〉【】[]{}—…·,.;:?!-_/\\|"
_NORM_TBL = {ord(c): None for c in _PUNCT}


def norm_text(s):
    return (s or "").translate(_NORM_TBL)


def split_text(text, size=None, overlap=None):
    """按行切块（优先在换行断开），块间保留 overlap 字符重叠，避免跨块事实丢句。"""
    size = size or CHUNK_CHARS
    overlap = CHUNK_OVERLAP if overlap is None else overlap
    text = text or ""
    if len(text) <= size:
        return [text]
    out, pos, n = [], 0, len(text)
    while pos < n:
        end = min(n, pos + size)
        if end < n:
            cut = text.rfind("\n", pos + int(size * 0.55), end)
            if cut > pos:
                end = cut + 1
        out.append(text[pos:end])
        if end >= n:
            break
        pos = max(pos + 1, end - overlap)
    return out


def _tri_cover(needle, hay):
    """needle 的三字组在 hay 中出现的比例（0~1）。"""
    if len(needle) < 6:
        return 1.0 if needle in hay else 0.0
    grams = {needle[i:i + 3] for i in range(len(needle) - 2)}
    if not grams:
        return 0.0
    hit = sum(1 for g in grams if g in hay)
    return hit / len(grams)


def _merge_list(dst, src, keyfn):
    seen = {keyfn(x) for x in dst}
    for x in src:
        k = keyfn(x)
        if k and k not in seen:
            dst.append(x)
            seen.add(k)


def _concat_extract(a, b):
    """把对半重试的两份结果拼一起（后半段 fid 加 b 后缀防撞号，交给外层统一重编号）。"""
    def suf(x):
        return (x + "b") if isinstance(x, str) and x.startswith("F") else x
    fb = []
    for f in (b.get("facts") or []):
        if isinstance(f, dict):
            f = dict(f)
            f["fid"] = suf(f.get("fid") or "")
            fb.append(f)
    ib = []
    for it in (b.get("issues") or []):
        if isinstance(it, dict):
            it = dict(it)
            it["fact_fids"] = [suf(x) for x in (it.get("fact_fids") or [])]
            ib.append(it)
    rb = []
    for r in (b.get("relations") or []):
        if isinstance(r, dict):
            r = dict(r)
            if r.get("fact_fid"):
                r["fact_fid"] = suf(r.get("fact_fid"))
            rb.append(r)
    return {
        "case": a.get("case") or b.get("case") or {},
        "parties": list(a.get("parties") or []) + list(b.get("parties") or []),
        "materials": list(a.get("materials") or []) + list(b.get("materials") or []),
        "facts": list(a.get("facts") or []) + fb,
        "claims": list(a.get("claims") or []) + list(b.get("claims") or []),
        "issues": list(a.get("issues") or []) + ib,
        "relations": list(a.get("relations") or []) + rb,
        "uncertainties": list(a.get("uncertainties") or []) + list(b.get("uncertainties") or []),
    }


_GENERIC_ALIAS_NEVER = {"原告", "被告", "申请人", "被申请人"}


def _merge_extract(parts, materials=None):
    """把多块/多材料的抽取结果并成一份底稿：当事人按名称重编 pid、事实按内容去重重编 fid、
    争点/关系的 fid/pid 引用跟着改。"""
    out = {"case": {}, "materials": [], "parties": [], "facts": [], "claims": [], "issues": [],
           "relations": [], "uncertainties": []}
    for d in parts:
        if not isinstance(d, dict):
            continue
        for k, v in (d.get("case") or {}).items():
            if v and not out["case"].get(k):
                out["case"][k] = v
    if materials:
        out["materials"] = [{"mid": f"M{i:02d}", "name": m.get("name") or f"M{i:02d}", "medium": "text",
                             "submitted_by": "", "evidence_prefix": "证"} for i, m in enumerate(materials, 1)]
    else:
        seen_m = set()
        for d in parts:
            for m in (d or {}).get("materials") or []:
                if not isinstance(m, dict):
                    continue
                k = (m.get("mid") or "") + "|" + (m.get("name") or "")
                if k not in seen_m:
                    seen_m.add(k)
                    out["materials"].append(m)

    name2pid = {}
    by_pid = {}

    def _is_generic(nm, role):
        return nm == role or nm.startswith(role + "（") or nm.startswith(role + "(")

    # 预扫描别名与诉讼地位，避免 6 块里同一原告分别叫「xx」「原告」「原告（业主）」时被拆成多个人
    alias_map, role_map = {}, {}
    for d0 in parts:
        if not isinstance(d0, dict):
            continue
        for p0 in (d0.get("parties") or []):
            if not isinstance(p0, dict):
                continue
            nm0 = (p0.get("name") or "").strip()
            if not nm0 or any(_is_generic(nm0, r) for r in ("原告", "被告", "申请人", "被申请人")):
                continue
            roles = set(p0.get("roles_verbatim") or []) | set(p0.get("aliases") or [])
            for r in ("原告", "被告"):
                if r in roles and r not in role_map:
                    role_map[r] = nm0
            for a0 in (p0.get("aliases") or []):
                a0 = (a0 or "").strip()
                if a0 and a0 not in _GENERIC_ALIAS_NEVER and a0 not in alias_map:
                    alias_map[a0] = nm0

    def _canon_name(nm):
        if nm in alias_map:
            return alias_map[nm]
        for r in ("原告", "被告", "申请人", "被申请人"):
            if r in role_map and _is_generic(nm, r):
                return role_map[r]
        return nm

    def gpid(name):
        name = _canon_name((name or "").strip())
        if not name:
            return ""
        if name not in name2pid:
            pid = f"P{len(out['parties']) + 1}"
            name2pid[name] = pid
            obj = {"pid": pid, "name": name, "aliases": [], "roles_verbatim": [], "source": []}
            out["parties"].append(obj)
            by_pid[pid] = obj
        return name2pid[name]

    seen_fact = {}
    for d in parts:
        if not isinstance(d, dict):
            continue
        local = {p.get("pid"): (p.get("name") or "") for p in (d.get("parties") or []) if isinstance(p, dict)}
        for p in d.get("parties") or []:
            if not isinstance(p, dict):
                continue
            nm = (p.get("name") or "").strip()
            if not nm:
                continue
            tgt = by_pid[gpid(nm)]
            if nm and nm != tgt["name"] and nm not in tgt["aliases"]:
                tgt["aliases"].append(nm)
            for a in (p.get("aliases") or []):
                if a and a not in tgt["aliases"]:
                    tgt["aliases"].append(a)
            for r in (p.get("roles_verbatim") or []):
                if r and r not in tgt["roles_verbatim"]:
                    tgt["roles_verbatim"].append(r)

        def conv(pids):
            res = []
            for x in (pids or []):
                pid = gpid(local.get(x, x))
                if pid and pid not in res:
                    res.append(pid)
            return res

        fmap = {}
        for f in d.get("facts") or []:
            if not isinstance(f, dict):
                continue
            f = dict(f)
            old_fid = f.get("fid") or ""
            f["date"], f["date_certainty"] = norm_date(f.get("date"), f.get("date_certainty"))
            f["parties"] = conv(f.get("parties"))
            key = (str(f.get("date") or ""), norm_text(f.get("content") or "") or norm_text(f.get("item") or ""))
            if key in seen_fact:
                fmap[old_fid] = seen_fact[key]
                continue
            new_fid = f"F{len(out['facts']) + 1:03d}"
            f["fid"] = new_fid
            seen_fact[key] = new_fid
            if old_fid:
                fmap[old_fid] = new_fid
            out["facts"].append(f)
        for c in d.get("claims") or []:
            if not isinstance(c, dict):
                continue
            c = dict(c)
            c["by"] = gpid(local.get(c.get("by"), c.get("by")))
            _merge_list(out["claims"], [c], lambda x: (x.get("by"), norm_text(x.get("text"))[:80]))
        for it in d.get("issues") or []:
            if not isinstance(it, dict):
                continue
            it = dict(it)
            it["fact_fids"] = [fmap.get(x, x) for x in (it.get("fact_fids") or [])]
            _merge_list(out["issues"], [it], lambda x: norm_text(x.get("title"))[:60])
        for r in d.get("relations") or []:
            if not isinstance(r, dict):
                continue
            r = dict(r)
            r["from"] = gpid(local.get(r.get("from"), r.get("from")))
            r["to"] = gpid(local.get(r.get("to"), r.get("to")))
            if r.get("fact_fid"):
                r["fact_fid"] = fmap.get(r.get("fact_fid"), r.get("fact_fid"))
            _merge_list(out["relations"], [r], lambda x: (x.get("from"), x.get("to"), x.get("kind"), norm_text(x.get("object"))[:40]))
        for u in d.get("uncertainties") or []:
            if u and u not in out["uncertainties"]:
                out["uncertainties"].append(u)
    for i, c in enumerate(out["claims"], 1):
        c["cid"] = f"C{i}"
    for i, it in enumerate(out["issues"], 1):
        it["iid"] = f"I{i}"
    for i, r in enumerate(out["relations"], 1):
        r["rid"] = f"R{i}"
    return out


def verify_casefile(data, materials=None, check_quotes=True, casefile=None):
    """引用校验：照录是否真在原文（归一化后子串 / 三字组覆盖 ≥ 0.78）、pid / mid / fact_fid 是否存在。
    发现的问题返回字符串列表（调用方写进 uncertainties），并在事实对象上标 quote_ok=False。"""
    base = casefile if casefile is not None else data
    pids = {p.get("pid") for p in (base.get("parties") or []) if isinstance(p, dict)}
    fids = {f.get("fid") for f in (base.get("facts") or []) if isinstance(f, dict)}
    texts = {}
    if check_quotes and materials:
        texts = {f"M{i:02d}": norm_text(m.get("text") or "") for i, m in enumerate(materials, 1)}
    all_text = "\n".join(texts.values())
    probs = []
    if check_quotes:
        for f in data.get("facts") or []:
            if not isinstance(f, dict):
                continue
            fid = f.get("fid") or "?"
            mid = f.get("mid") or ""
            if mid and texts and mid not in texts:
                probs.append(f"［出处无效］{fid} 的材料编号 {mid} 不存在")
            nc = norm_text(f.get("content") or "")
            if len(nc) >= 8 and texts:
                hay = texts.get(mid) or all_text
                ok = (nc in hay) or (_tri_cover(nc, hay) >= 0.78)
                if not ok and mid:
                    ok = (nc in all_text) or (_tri_cover(nc, all_text) >= 0.78)
                if not ok:
                    f["quote_ok"] = False
                    probs.append(f"［未在原文找到］{fid} 的照录内容未能与材料原文逐字对上，请核对")
                else:
                    f.pop("quote_ok", None)
    for f in data.get("facts") or []:
        if not isinstance(f, dict):
            continue
        bad = [p for p in (f.get("parties") or []) if p not in pids]
        if bad:
            f["parties"] = [p for p in (f.get("parties") or []) if p in pids]
            probs.append(f"［当事人无效］{f.get('fid') or '?'} 引用了不存在的当事人 {','.join(map(str, bad))}（已剔除）")
    for it in data.get("issues") or []:
        if not isinstance(it, dict):
            continue
        bad = [x for x in (it.get("fact_fids") or []) if x not in fids]
        if bad:
            it["fact_fids"] = [x for x in (it.get("fact_fids") or []) if x in fids]
            probs.append(f"［争点引用失效］{it.get('iid') or '?'} 引用了不存在的事实 {','.join(map(str, bad))}（已剔除）")
    for c in data.get("claims") or []:
        if isinstance(c, dict) and c.get("by") and c.get("by") not in pids:
            probs.append(f"［主张当事人无效］{c.get('cid') or '?'} 的 by={c.get('by')} 不存在")
    for r in data.get("relations") or []:
        if isinstance(r, dict):
            for k in ("from", "to"):
                if r.get(k) and r.get(k) not in pids:
                    probs.append(f"［关系当事人无效］{r.get('rid') or '?'} 的 {k}={r.get(k)} 不存在")
    return probs


def _extract_block(base_url, api_key, model, block, hint="", depth=0, _samesafe=0):
    """对一段文本做抽取；输出被截断（finish_reason=length）时把输入对半再分重试（≤2 层）；
    非截断但 JSON 解析失败/缺 facts 时先在同块上带严格提示重试 1 次（避免把本来不长的材料拆碎）。
    返回 (data, pt, ct, retries, credits)。"""
    sys_prompt = EXTRACT_SYSTEM + (("\n" + hint) if hint else "")
    user = "以下是案件材料，请按系统要求抽取事实并只输出 JSON：\n\n" + block
    temp = 0.0
    if _samesafe:
        temp = 0.2
        user += ("\n\n【重试要求】上一次输出无法解析为完整 JSON（常见原因是字符串内部混入了未转义的英文双引号 \" 或缺少结尾闭合括号）。"
                 "请重新输出一个完整闭合的纯 JSON 对象（根键含 case/materials/parties/facts/claims/issues/relations/uncertainties）；"
                 "字符串内的引号一律改用中文弯引号“ ”，不要 markdown 代码块围栏、不要解释文字。")
    content, pt, ct, fr, cr = chat(base_url, api_key, model,
                               [{"role": "system", "content": sys_prompt},
                                {"role": "user", "content": user}], temperature=temp)
    data = _parse_json(content)
    bad = (fr == "length") or (not isinstance(data, dict)) or (not isinstance(data.get("facts"), list))
    if bad and fr != "length" and _samesafe == 0:
        # 格式失误（非 token 截断）优先原块重试一次，避免把本来不长的材料拆碎
        d2, p2, c2, r2, cr2 = _extract_block(base_url, api_key, model, block, hint, depth, _samesafe=1)
        return d2, pt + p2, ct + c2, r2 + 1, cr + cr2
    if bad and depth < 2 and len(block) > 2400:
        mid_cut = len(block) // 2
        cut = block.rfind("\n", int(mid_cut * 0.55), mid_cut)
        if cut <= 0:
            cut = mid_cut
        left = block[:cut]
        right = block[max(0, cut - CHUNK_OVERLAP):]
        d1, p1, c1, r1, k1 = _extract_block(base_url, api_key, model, left, hint, depth + 1)
        d2, p2, c2, r2, k2 = _extract_block(base_url, api_key, model, right, hint, depth + 1)
        return _concat_extract(d1, d2), pt + p1 + p2, ct + c1 + c2, r1 + r2 + 1, cr + k1 + k2
    if not isinstance(data, dict) or not isinstance(data.get("facts"), list):
        raise RuntimeError("模型多次尝试后输出仍不是合法的事实 JSON，建议更换模型或分批导入材料后重试。模型原输出片段： " + content[:300])
    return data, pt, ct, 0, cr


_THEME_PATTERNS = ((0, re.compile(r"起诉状|起诉书")), (1, re.compile(r"申请书")), (2, re.compile(r"答辩状|答辩意见")))


def _find_theme_material(materials):
    """找「主题文书」：起诉状(0) > 申请书(1) > 答辩状(2)。返回 (rank, index, mid, name) 或 None。
    主题文书决定案件标题/案由/诉讼地位/诉讼请求；其余材料只补事实与出处。"""
    best = None
    for i, m in enumerate(materials or []):
        name = str(m.get("name") or "")
        head = str(m.get("text") or "").replace("\n", "").replace(" ", "")[:160]
        for rank, pat in _THEME_PATTERNS:
            if pat.search(name) or pat.search(head):
                if best is None or rank < best[0]:
                    best = (rank, i, f"M{i + 1:02d}", name)
                break
    return best


def _anchor_hint(theme_parts, theme):
    """用主题文书已抽到的结果做锚点文本：后续材料只补事实，不许改主题/另建当事人。"""
    try:
        t = _merge_extract(theme_parts, None) if len(theme_parts) > 1 else (theme_parts[0] if theme_parts else {})
    except Exception:
        return ""
    case = t.get("case") or {}
    parties = [{"pid": p.get("pid"), "name": p.get("name"), "roles": p.get("roles_verbatim") or []}
               for p in (t.get("parties") or []) if isinstance(p, dict)]
    claims = [str(c.get("text") or "")[:120] for c in (t.get("claims") or []) if isinstance(c, dict)][:6]
    if not case and not parties:
        return ""
    return ("【主题已锚定】主题文书 " + str(theme[2]) + "「" + str(theme[3]) + "」已抽出："
            "case=" + json.dumps(case, ensure_ascii=False)
            + "；parties=" + json.dumps(parties, ensure_ascii=False)
            + "；claims=" + json.dumps(claims, ensure_ascii=False)
            + "。本段只抽事实与证据出处；case 里已确定的字段不要改；遇到这些当事人直接用对应 pid，"
              "泛称（原告/被告/业主/业主委员会）归到已有 pid（可写进其 aliases），不要另建 pid；"
              "claims 不要新增/改写；不要写「未提供起诉状」。")


def _claims_section(theme_text: str) -> str:
    """取起诉状「诉讼请求 / 仲裁请求 / 申请事项」章节正文（截止「事实与理由」等标题）；找不到章节时返回全文。"""
    lines = (theme_text or "").splitlines()
    start = None
    for i, ln in enumerate(lines):
        if re.match(r"^\s*(?:[一二三四五六七八九十]+[、.．]\s*)?(诉讼请求|仲裁请求|申请事项|复议请求)\s*$", ln):
            start = i + 1
            break
    if start is None:
        return theme_text or ""
    end = len(lines)
    for j in range(start, len(lines)):
        if re.match(r"^\s*(?:[一二三四五六七八九十]+[、.．]\s*)?(事实与理由|事实和理由|事实与依据|理由与依据)\s*$", lines[j]):
            end = j
            break
    seg = "\n".join(lines[start:end]).strip()
    return seg if len(seg) >= 10 else (theme_text or "")


def filter_claims_by_theme(data, theme_text):
    """有起诉状时：claims 只留能在起诉状「诉讼请求」章节里对上的（事实理由段落的论证/调证申请/尾句不算诉讼请求）。返回被删条数。"""
    claims = data.get("claims") or []
    if not claims or not theme_text:
        return 0
    t = norm_text(_claims_section(theme_text))
    kept, dropped = [], 0
    for c in claims:
        if not isinstance(c, dict):
            kept.append(c)
            continue
        txt = norm_text(c.get("text") or "")[:24]
        if not txt or txt in t:
            kept.append(c)
        else:
            dropped += 1
    if dropped:
        data["claims"] = kept
        data.setdefault("uncertainties", []).append(
            f"［主题锚定］已过滤 {dropped} 条起诉状里对不上的主张（非诉讼请求不进 claims）")
    return dropped


def _drop_non_plaintiff_claims(data, theme_rank):
    """有起诉状时：claims 只保留原告/申请人一方（其他当事人的主张归争点抗辩，不进诉讼请求）。"""
    if theme_rank != 0:
        return 0
    claims = data.get("claims") or []
    if not claims:
        return 0
    plaintiff = set()
    for p in data.get("parties") or []:
        if not isinstance(p, dict):
            continue
        # 只看名称与照录的角色称谓（aliases 里可能混着「申请人」这类别的文书的称谓，会误判）
        blob = " ".join([str(p.get("name") or "")] + [str(x) for x in (p.get("roles_verbatim") or [])])
        if re.search(r"原告|申请人|上诉人|起诉人", blob):
            plaintiff.add(p.get("pid"))
    if not plaintiff:
        return 0
    kept = [c for c in claims if not isinstance(c, dict) or not c.get("by") or c.get("by") in plaintiff]
    dropped = len(claims) - len(kept)
    if dropped:
        data["claims"] = kept
        data.setdefault("uncertainties", []).append(
            f"［主题锚定］已过滤 {dropped} 条非原告方主张（按起诉状为准，非诉讼请求不进 claims）")
    return dropped


def extract_casefile(base_url, api_key, model, materials):
    """materials: [{'name':..., 'text':...}] → (casefile dict, prompt_tokens, completion_tokens, info)

    - 长材料按行切块（~CHUNK_CHARS 字，带 overlap），逐块抽取后合并去重（不再静默截断）；
    - 输出被截断（finish_reason=length）时对半再分重试；
    - 抽完做引用校验，问题写进 uncertainties。
    """
    blocks = []
    for i, m in enumerate(materials, 1):
        mid = f"M{i:02d}"
        name = m.get("name") or mid
        text = m.get("text") or ""
        parts = split_text(text)
        if len(parts) == 1:
            blocks.append((mid, name, 0, 1, parts[0]))
        else:
            for k, part in enumerate(parts, 1):
                blocks.append((mid, name, k, len(parts), part))
    chunked = len(blocks) > len(materials)
    theme = _find_theme_material(materials)
    theme_mid = theme[2] if theme else None
    theme_hint = ""
    if theme:
        _rank, _ti, tmid, tname = theme
        theme_hint = (f"【主题锚定】本案的主题文书是 {tmid}「{tname}」（起诉状/申请书/答辩状）。"
                      "case.title / case.cause / case.program、各当事人诉讼地位、claims（诉讼请求）一律以该文书为准；"
                      "其他材料只补事实与证据出处，不得改案由、不得改诉讼地位、不得把与诉讼请求无关的事项写进 claims/issues。"
                      "（若本段只是其中一份材料、看不到起诉状，按上述规则执行即可，不要因此在 uncertainties 写「未提供起诉状」。）")
        # 主题文书的分块排到最前：先抽它，把它抽到的主题/当事人/诉请当后面块的锚点
        blocks.sort(key=lambda b: 0 if b[0] == theme_mid else 1)

    theme_parts, anchor_hint = [], ""
    results, pts, cts, retries, crs = [], 0, 0, 0, 0.0
    _notify_progress(0, len(blocks), "")
    for bi, (mid, name, k, n, part) in enumerate(blocks, 1):
        if chunked:
            hint = (f"注意：本次只给了案件材料的一部分（材料 {mid}「{name}」第 {k}/{n} 部分）。"
                    f"只抽取本部分出现的事实；facts[].mid 一律填 {mid}；locator 写页码/段落或「第{k}部分」；"
                    "evidence_no 没有就填 null；不要补写其他部分的内容。")
            if theme_hint:
                hint += "\n" + theme_hint
            block = f"=== 材料 {mid}：{name}（第 {k}/{n} 部分）===\n{part}"
        else:
            hint = theme_hint
            block = f"=== 材料 {mid}：{name} ===\n{part}"
        if theme_mid and mid == theme_mid:
            hint = (hint + "\n" if hint else "") + f"【主题锚定】本案的主题文书就是本段（{theme_mid}「{theme[3]}」）：case.title/cause/program、当事人诉讼地位、claims 一律取自本段。"
        elif anchor_hint:
            hint = (hint + "\n" if hint else "") + anchor_hint
        d, pt, ct, r, cr = _extract_block(base_url, api_key, model, block, hint)
        if theme_mid and mid == theme_mid:
            theme_parts.append(d)
            anchor_hint = _anchor_hint(theme_parts, theme)
        pts += pt
        cts += ct
        retries += r
        crs += cr
        results.append(d)
        _notify_progress(bi, len(blocks), f"{mid} {name}")

    if len(results) == 1 and retries == 0:
        data = results[0]
        data.setdefault("materials", [])
        if not data["materials"]:
            data["materials"] = [{"mid": f"M{i:02d}", "name": m["name"], "medium": "text",
                                  "submitted_by": "", "evidence_prefix": "证"} for i, m in enumerate(materials, 1)]
    else:
        data = _merge_extract(results, materials)

    for k2 in ("materials", "parties", "facts", "claims", "issues", "relations", "uncertainties"):
        if not isinstance(data.get(k2), list):
            data[k2] = []
    if not isinstance(data.get("case"), dict):
        data["case"] = {}
    # 过滤格式条款 / 落款 / 近似重复（模型偶尔会把与本案无关的模板文字当事实抽出来）
    data["facts"], dropped = _drop_irrelevant(data.get("facts") or [])
    if theme:
        _drop_non_plaintiff_claims(data, theme[0])
        if theme[0] == 0 and theme[1] < len(materials):
            filter_claims_by_theme(data, str(materials[theme[1]].get("text") or ""))
    probs = verify_casefile(data, materials, check_quotes=True)
    for p in probs:
        if p not in data["uncertainties"]:
            data["uncertainties"].append(p)
    info = {"chunks": len(blocks), "materials": len(materials), "retries": retries, "credits": crs, "dropped": dropped,
            "unverified": sum(1 for f in data["facts"] if isinstance(f, dict) and f.get("quote_ok") is False),
            "problems": len(probs)}
    return data, pts, cts, info


def analyze_casefile(base_url, api_key, model, casefile, hints=None):
    """对底稿做二次推理：补全 claims / issues / relations。返回 (dict, pt, ct, info)。
    输入瘦身（content 只给前 600 字）；输出被截断时再瘦到 200 字重试一次。
    hints: {iid: [fid, ...]} 向量侧车给的候选事实（仅供参考，模型可采可弃）。"""
    def slim_input(limit):
        return {
            "case": casefile.get("case") or {},
            "parties": casefile.get("parties") or [],
            "claims": casefile.get("claims") or [],
            "issues": casefile.get("issues") or [],
            "relations": casefile.get("relations") or [],
            "facts": [{**{k: f.get(k) for k in ("fid", "date", "item", "parties", "evidence_no",
                                               "evidence_status", "mid", "locator", "etype", "key") if f.get(k) is not None},
                       "content": (f.get("content") or "")[:limit]}
                      for f in (casefile.get("facts") or [])],
        }

    if MOCK:
        _mock_sleep()
        slim = slim_input(600)
        payload = {"claims": slim["claims"] or [{"cid": "C1", "by": (slim["parties"] or [{"pid": "P1"}])[0].get("pid"), "text": "请求支持我方主张", "basis": ""}],
                   "issues": slim["issues"] or [{"iid": "I1", "title": "争议焦点（mock）", "claim": "主张", "counter": "抗辩", "focus": "待证", "fact_fids": [slim["facts"][0]["fid"]] if slim["facts"] else []}],
                   "relations": slim["relations"] or [], "note": "mock"}
        return payload, 900, 400, {"problems": 0, "problems_list": []}

    content, pt, ct, data, credits = "", 0, 0, None, 0.0
    for limit in (600, 200):
        user = "以下是案件底稿，请按系统要求补全 claims / issues / relations 并只输出 JSON：\n\n" + json.dumps(slim_input(limit), ensure_ascii=False)
        if hints:
            user += ("\n\n【候选事实（按字面+语义召回，仅供参考，可采可弃；每个争点的 fact_fids 仍须你自己判断）】\n"
                     + json.dumps(hints, ensure_ascii=False))
        content, pt, ct, fr, cr = chat(base_url, api_key, model,
                                   [{"role": "system", "content": ANALYZE_SYSTEM},
                                    {"role": "user", "content": user}])
        credits += cr
        data = _parse_json(content)
        if fr != "length" and isinstance(data, dict):
            break
    if not isinstance(data, dict):
        raise RuntimeError("模型输出被截断或不是合法 JSON：" + (content or "")[:300])
    for k in ("claims", "issues", "relations"):
        if not isinstance(data.get(k), list):
            data[k] = []
    for it in data["issues"]:
        if isinstance(it, dict):
            it.setdefault("requirement", "")
            it["decisive"] = bool(it.get("decisive"))
            if not isinstance(it.get("requirement"), str):
                it["requirement"] = str(it.get("requirement") or "")
    probs = verify_casefile(data, materials=None, check_quotes=False, casefile=casefile)
    return data, pt, ct, {"problems": len(probs), "problems_list": probs, "credits": credits}


# ---------- 抽取后过滤：格式条款 / 落款 / 无关内容 ----------

_BOILER_RE = re.compile(
    r"(本(协议|合同|规则|章程|办法|方案|制度|公约|规约)(一式|自|经|的|规定|解释权))"
    r"|(一式[两二三四五六七八九十\d]+份)"
    r"|((签字|盖章)(之日)?起生效|自(双方)?(签字|盖章)(之日)?起生效|签字盖章后生效)"
    r"|(未尽事宜[，,、]?[^。；]{0,12}(另行)?(协商|约定|解决))"
    r"|(适用中华人民共和国(法律|法规))"
    r"|(解释权归)"
    r"|(以下无正文|以下空白)"
    r"|(^|。)\s*附则\s*[：:]?"
    r"|(具状人|起诉人|申请人|答辩人|上诉人|被上诉人)\s*[：:]"
    r"|(^|\n)\s*此致\s*(\n|$)"
    r"|(附件\s*[：:]\s*$)"
)

# 这些 item（事项）本身是程序性落款/格式，不是实体事实
_BOILER_ITEM_RE = re.compile(r"^(提起诉讼|具状|落款|签名|盖章|附则|生效条款|合同生效)$")


def _drop_irrelevant(facts):
    """过滤模型抽出来的无关/格式类事实（不删 key=True 的），并做一次近似去重。返回 (保留列表, 丢弃条数)。"""
    keep, dropped, seen = [], 0, set()
    for f in facts or []:
        if not isinstance(f, dict):
            continue
        content = str(f.get("content") or "")
        item = str(f.get("item") or "")
        is_key = bool(f.get("key"))
        if not is_key and (_BOILER_RE.search(content) or _BOILER_ITEM_RE.match(item.strip())):
            dropped += 1
            continue
        # 近似去重：同日期 + 去标点内容前 60 字相同 → 只留第一条
        # 按全文归一去重，绝不按前 N 字截断：长条款前半句相同而句尾「30日/90日」不同的两版约定必须都保留
        k = (str(f.get("date") or ""), norm_text(content))
        if k[1] and k in seen:
            dropped += 1
            continue
        seen.add(k)
        keep.append(f)
    return keep, dropped


# ---------- 对话式修订底稿（AI 对话窗口）----------

EDIT_SYSTEM = """你是法墨底稿修订助手。用户会用自然语言让你修改「事实底稿」（casefile），你只改底稿数据，不写法律意见、不编造原文。
只输出严格的 JSON（不要 markdown 代码块、不要解释）：
{
 "reply": "给用户的一句回复：改了什么、为什么；拿不准就在这里问一句",
 "ops": [ ... ]
}
可用 ops（没有要改的就给空数组）：
- {"op": "update_fact", "fid": "F003", "fields": {"date": "YYYY-MM-DD", "date_certainty": "day|month|year|range", "item": "…", "content": "…", "parties": ["P1"], "etype": "comm|agree|pay|perf|notice|decision|proc|other", "amount": 数字或null, "key": true, "mid": "M01", "locator": "…", "evidence_no": "原证3"}}
- {"op": "add_fact", "fields": {"date": "…", "item": "…", "content": "…", "parties": ["P1"], "mid": "M01", "locator": "…", "evidence_no": null, "key": false, "etype": "other"}}
- {"op": "delete_fact", "fid": "F002"}
- {"op": "update_party", "pid": "P1", "fields": {"name": "…", "aliases": ["…"]}}
- {"op": "update_issue", "iid": "I1", "fields": {"title": "…", "claim": "…", "counter": "…", "focus": "…", "fact_fids": ["F001"]}}
- {"op": "delete_issue", "iid": "I2"}
规则：
1. 只改用户要求改的部分，其余字段保持原值；能 update 就不要删了重加。
2. content 是材料原文照录：用户没有提供新的原文时不要改写 content；用户说「这条没用/与本案无关」就 delete_fact；用户说日期/事项/证据编号不对就只改那个字段。
3. fid / pid / iid 只能用当前底稿里已有的编号；add_fact 不用写 fid（程序自动编号）。
4. 用户要求合并重复事实时：保留信息最全的一条（update_fact 合并 content 要点），其余 delete_fact。
5. 拿不准、缺信息就在 reply 里说明，ops 留空或只做确定的部分。
6. 只输出 JSON。"""

_EDIT_FACT_FIELDS = ("date", "date_certainty", "item", "content", "etype", "amount", "key",
                     "parties", "mid", "locator", "evidence_no", "evidence_status", "new_evidence")


def _next_fid(facts):
    nums = []
    for f in facts or []:
        m = re.match(r"^F(\d+)$", str((f or {}).get("fid") or ""))
        if m:
            nums.append(int(m.group(1)))
    return "F%03d" % ((max(nums) if nums else 0) + 1)


def apply_ops(cf, ops):
    """把修订 ops 应用到 casefile（就地修改）。返回 (applied 列表, skipped 列表, 改动过的 fid 列表)。"""
    applied, skipped, touched = [], [], []
    facts = cf.setdefault("facts", [])
    parties = cf.setdefault("parties", [])
    issues = cf.setdefault("issues", [])
    pids = {p.get("pid") for p in parties if isinstance(p, dict)}
    fids = {f.get("fid") for f in facts if isinstance(f, dict)}
    used_fids = set(fids)          # 新增事实不复用被删掉的编号
    for i, op in enumerate(ops or [], 1):
        if not isinstance(op, dict):
            skipped.append(f"第{i}条不是对象")
            continue
        k = op.get("op")
        if k == "update_fact":
            fid = op.get("fid")
            f = next((x for x in facts if isinstance(x, dict) and x.get("fid") == fid), None)
            if not f:
                skipped.append(f"update_fact：没有 {fid}")
                continue
            flds = op.get("fields") or {}
            ch = []
            for kk, vv in flds.items():
                if kk in _EDIT_FACT_FIELDS:
                    if kk == "parties":
                        vv = [x for x in (vv or []) if x in pids]
                    f[kk] = vv
                    ch.append(kk)
            if "date" in ch or "date_certainty" in ch:
                f["date"], f["date_certainty"] = norm_date(f.get("date"), f.get("date_certainty"))
            f.pop("quote_ok", None)
            applied.append(f"改 {fid}" + (f"（{', '.join(ch)}）" if ch else "（无变化）"))
            touched.append(fid)
        elif k == "add_fact":
            flds = op.get("fields") or {}
            nf = {"fid": _next_fid([{"fid": x} for x in used_fids])}
            used_fids.add(nf["fid"])
            for kk in _EDIT_FACT_FIELDS:
                if kk in flds:
                    nf[kk] = flds[kk]
            nf["parties"] = [x for x in (nf.get("parties") or []) if x in pids]
            nf["date"], nf["date_certainty"] = norm_date(nf.get("date"), nf.get("date_certainty"))
            nf.setdefault("item", "（未命名）")
            nf.setdefault("content", "")
            facts.append(nf)
            fids.add(nf["fid"])
            used_fids.add(nf["fid"])
            touched.append(nf["fid"])
            applied.append(f"新增 {nf['fid']}（{str(nf.get('item') or '')[:16]}）")
        elif k == "delete_fact":
            fid = op.get("fid")
            if fid not in fids:
                skipped.append(f"delete_fact：没有 {fid}")
                continue
            cf["facts"] = facts = [x for x in facts if not (isinstance(x, dict) and x.get("fid") == fid)]
            fids.discard(fid)
            for it in issues:
                if isinstance(it, dict) and fid in (it.get("fact_fids") or []):
                    it["fact_fids"] = [x for x in it["fact_fids"] if x != fid]
            for r in cf.get("relations") or []:
                if isinstance(r, dict) and r.get("fact_fid") == fid:
                    r["fact_fid"] = ""
            applied.append(f"删除 {fid}")
        elif k == "update_party":
            pid = op.get("pid")
            p = next((x for x in parties if isinstance(x, dict) and x.get("pid") == pid), None)
            if not p:
                skipped.append(f"update_party：没有 {pid}")
                continue
            for kk in ("name", "aliases", "roles_verbatim", "source"):
                if kk in (op.get("fields") or {}):
                    p[kk] = op["fields"][kk]
            applied.append(f"改当事人 {pid}")
        elif k == "update_issue":
            iid = op.get("iid")
            it = next((x for x in issues if isinstance(x, dict) and x.get("iid") == iid), None)
            if not it:
                skipped.append(f"update_issue：没有 {iid}")
                continue
            flds = op.get("fields") or {}
            for kk in ("title", "claim", "counter", "focus"):
                if kk in flds:
                    it[kk] = flds[kk]
            if "fact_fids" in flds:
                it["fact_fids"] = [x for x in (flds.get("fact_fids") or []) if x in fids]
            applied.append(f"改争点 {iid}")
        elif k == "delete_issue":
            iid = op.get("iid")
            if not any(isinstance(x, dict) and x.get("iid") == iid for x in issues):
                skipped.append(f"delete_issue：没有 {iid}")
                continue
            cf["issues"] = issues = [x for x in issues if not (isinstance(x, dict) and x.get("iid") == iid)]
            applied.append(f"删除争点 {iid}")
        else:
            skipped.append(f"未知操作 {k}")
    return applied, skipped, touched


def edit_casefile(base_url, api_key, model, casefile, history, message):
    """对话式修订底稿。返回 (data{reply, ops}, pt, ct, credits)。"""
    if MOCK:
        _mock_sleep()
        ops = []
        if "删" in (message or "") and (casefile.get("facts") or []):
            ops = [{"op": "delete_fact", "fid": casefile["facts"][-1].get("fid")}]
        return {"reply": "（mock）已按你的要求处理", "ops": ops}, 10, 20, 0.0
    cf_slim = {
        "case": casefile.get("case") or {},
        "materials": [{"mid": m.get("mid"), "name": m.get("name")} for m in (casefile.get("materials") or []) if isinstance(m, dict)],
        "parties": [{"pid": p.get("pid"), "name": p.get("name"), "aliases": p.get("aliases") or []}
                    for p in (casefile.get("parties") or []) if isinstance(p, dict)],
        "facts": [{"fid": f.get("fid"), "date": f.get("date"), "date_certainty": f.get("date_certainty"),
                   "item": f.get("item"), "content": (f.get("content") or "")[:400],
                   "parties": f.get("parties") or [], "etype": f.get("etype"), "key": f.get("key"),
                   "mid": f.get("mid"), "locator": f.get("locator"), "evidence_no": f.get("evidence_no"),
                   "quote_ok": f.get("quote_ok")}
                  for f in (casefile.get("facts") or []) if isinstance(f, dict)],
        "issues": casefile.get("issues") or [],
        "claims": casefile.get("claims") or [],
    }
    msgs = [{"role": "system", "content": EDIT_SYSTEM},
            {"role": "user", "content": "当前底稿（JSON）：\n" + json.dumps(cf_slim, ensure_ascii=False)}]
    for h in (history or [])[-8:]:
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:2000]})
    msgs.append({"role": "user", "content": message})
    content, pt, ct, fr, cr = chat(base_url, api_key, model, msgs, temperature=0.1)
    data = _parse_json(content)
    if not isinstance(data, dict) or ("reply" not in data and "ops" not in data):
        raise RuntimeError("模型输出不是合法的修订 JSON：" + (content or "")[:300])
    if not isinstance(data.get("ops"), list):
        data["ops"] = []
    return data, pt, ct, cr
