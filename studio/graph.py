#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法律关系图布局与 SVG（法墨 V3 轻量版）。

确定性布局：按关系的净流向（出 - 入）把主体分左/中/右三列，列内均分纵向间距；
同一对主体多条关系时横向错开；标签居中并加白底；全部坐标由网格算出，保证不重叠、不出界。
"""
import html


def _esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def layout(parties, relations, width=920, height=None, node_w=112, node_h=40):
    """parties: [{pid,name}] 或 {pid:name}; relations: [{rid,from,to,kind,object,basis}]
    → dict(nodes=[{pid,name,x,y,w,h,col}], edges=[{...,x1,y1,x2,y2,lx,ly}], width, height)
    """
    if isinstance(parties, dict):
        plist = [{"pid": k, "name": v} for k, v in parties.items()]
    else:
        plist = list(parties or [])
    rels = list(relations or [])
    ids = [p["pid"] for p in plist]
    conn = set()
    for r in rels:
        for k in ("from", "to"):
            if r.get(k) and r.get(k) not in ids:
                ids.append(r[k])
    outd = {i: 0 for i in ids}
    ind = {i: 0 for i in ids}
    for r in rels:
        if r.get("from") in outd:
            outd[r["from"]] += 1
        if r.get("to") in ind:
            ind[r["to"]] += 1
    # 主体：原告/申请人一侧在左，被告一侧在右，其余居中（按净流向排序兜底）
    def side(i):
        nm = next((p.get("name") or "" for p in plist if p.get("pid") == i), i)
        if any(k in nm for k in ("原告", "申请人", "上诉人", "起诉人")):
            return 0
        if any(k in nm for k in ("被告", "被申请人", "被上诉人")):
            return 2
        net = outd[i] - ind[i]
        if len(ids) <= 2:
            return 0 if i == ids[0] else 2
        if net > 0 and len([x for x in ids if outd[x] - ind[x] > 0]) <= 2:
            return 0
        if net < 0 and len([x for x in ids if outd[x] - ind[x] < 0]) <= 2:
            return 2
        return 1

    cols = {0: [], 1: [], 2: []}
    for i in ids:
        cols[side(i)].append(i)
    # 如果所有节点都落一列，改成按顺序两列
    if not cols[0] and not cols[2] and len(ids) > 1:
        half = (len(ids) + 1) // 2
        cols[0], cols[2], cols[1] = ids[:half], ids[half:], []

    maxn = max(1, max(len(v) for v in cols.values()))
    gap = 78
    need_h = max(260, 110 + maxn * gap)
    H = height or need_h
    xs = {0: 24 + node_w / 2, 1: width / 2, 2: width - 24 - node_w / 2}
    nodes = []
    for c, arr in cols.items():
        n = len(arr)
        if not n:
            continue
        start_y = (H - (n - 1) * gap) / 2
        for k, pid in enumerate(arr):
            nm = next((p.get("name") or pid for p in plist if p.get("pid") == pid), pid)
            nodes.append({"pid": pid, "name": nm, "x": xs[c], "y": start_y + k * gap,
                          "w": node_w, "h": node_h, "col": c})
    pos = {n["pid"]: n for n in nodes}
    edges = []
    pair_seen = {}
    for r in rels:
        a, b = pos.get(r.get("from")), pos.get(r.get("to"))
        if not a or not b:
            continue
        key = tuple(sorted((a["pid"], b["pid"])))
        idx = pair_seen.get(key, 0)
        pair_seen[key] = idx + 1
        off = (idx - 0) * 14 * (1 if idx % 2 else -1) if idx else 0
        if a["pid"] == b["pid"]:  # 自环
            x, y = a["x"], a["y"] - node_h / 2
            edges.append({**r, "x1": x + 16, "y1": y, "x2": x - 16, "y2": y, "lx": x, "ly": y - 34, "self": True})
            continue
        # 起止点落在节点边框
        x1 = a["x"] + (a["w"] / 2 if b["x"] > a["x"] else -a["w"] / 2 if b["x"] < a["x"] else 0)
        y1 = a["y"] + off
        x2 = b["x"] + (-b["w"] / 2 if b["x"] > a["x"] else b["w"] / 2 if b["x"] < a["x"] else 0)
        y2 = b["y"] + off
        if abs(a["x"] - b["x"]) < 1:
            y1, y2 = a["y"] + a["h"] / 2, b["y"] - b["h"] / 2
            x1, x2 = a["x"], b["x"]
        edges.append({**r, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                      "lx": (x1 + x2) / 2, "ly": (y1 + y2) / 2 - 8, "self": False})
    return {"nodes": nodes, "edges": edges, "width": width, "height": H}


def svg(lay, title="", subtitle="", interactive=False):
    W, H = lay["width"], lay["height"]
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
         'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         '<defs><marker id="ar" markerWidth="9" markerHeight="9" refX="7.5" refY="3.2" orient="auto">'
         '<path d="M0,0 L7.5,3.2 L0,6.4 z" fill="#7a746c"/></marker></defs>']
    if title:
        p.append(f'<text x="28" y="40" font-size="22" font-weight="700" fill="#171717">{_esc(title)}</text>')
    if subtitle:
        p.append(f'<text x="28" y="64" font-size="12" fill="#777">{_esc(subtitle)}</text>')
    for e in lay["edges"]:
        if e.get("self"):
            d = f'M{e["x1"]:.0f} {e["y1"]:.0f} C{e["x1"] + 26:.0f} {e["y1"] - 46:.0f} {e["x2"] - 26:.0f} {e["y2"] - 46:.0f} {e["x2"]:.0f} {e["y2"]:.0f}'
        else:
            d = f'M{e["x1"]:.0f} {e["y1"]:.0f} L{e["x2"]:.0f} {e["y2"]:.0f}'
        _rid = e.get("rid", "")
        click = (' style="cursor:pointer" onclick="showRel(\'' + _esc(_rid) + '\')"') if interactive else ""

        p.append(f'<path d="{d}" fill="none" stroke="#9a1c1c" stroke-width="1.6" marker-end="url(#ar)"{click}/>')
        lab = "·".join(x for x in [e.get("kind") or "", e.get("object") or ""] if x)[:18]
        if lab:
            wlab = max(30, len(lab) * 12 + 10)
            p.append(f'<rect x="{e["lx"] - wlab / 2:.0f}" y="{e["ly"] - 13:.0f}" width="{wlab}" height="18" rx="3" fill="#ffffff" opacity="0.92"/>')
            p.append(f'<text x="{e["lx"]:.0f}" y="{e["ly"]:.0f}" font-size="12" text-anchor="middle" fill="#333">{_esc(lab)}</text>')
    for n in lay["nodes"]:
        x0, y0, w, h = n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"]
        p.append(f'<rect x="{x0:.0f}" y="{y0:.0f}" width="{w}" height="{h}" rx="8" fill="#fff" stroke="#1a1a1a" stroke-width="1.4"/>')
        nm = n["name"]
        p.append(f'<text x="{n["x"]:.0f}" y="{n["y"] + 4:.0f}" font-size="13" text-anchor="middle" '
                 f'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">{_esc(nm[:10])}</text>')
    p.append("</svg>")
    return "\n".join(p) + "\n"
