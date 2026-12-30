#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 产物预览：把 build 目录里的 docx / xlsx / pptx / svg / png / html / json 转成可读的 HTML 预览页。

只做「看」，不改文件、不落盘：每次请求现场把产物读成 HTML 返回（文件本身仍是下载时那一份）。
docx 走 python-docx（段落/加粗/标题/表格按文档顺序），xlsx 走 openpyxl（只读、限行限列），
pptx 走 python-pptx（每页的文字框与表格），svg/png 直接 <img>，html 用 iframe，json/txt 用 <pre>。
"""
import html
import os

MAX_ROWS = 400
MAX_COLS = 24

_CSS = """
:root{--paper:#f6f1e4;--card:#fffdf6;--ink:#20190f;--muted:#6b5d47;--line:#d6c8a8;--accent:#a02a18;--accent2:#1f4a3f;
 --serif:"Songti SC","STSong","Noto Serif CJK SC","Source Han Serif SC","SimSun",serif;
 --sans:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.8 var(--sans)}
.bar{position:sticky;top:0;z-index:9;display:flex;align-items:center;gap:10px;padding:10px 18px;background:var(--card);
 border-bottom:2px solid var(--line);box-shadow:0 1px 4px rgba(60,40,10,.06)}
.bar .nm{font:700 15px/1.3 var(--serif);letter-spacing:.02em}
.bar .sp{flex:1}
.bar a{font-size:12px;text-decoration:none;color:var(--accent);border:1px solid var(--accent);border-radius:3px;padding:4px 10px}
.bar a.ghost{color:var(--ink);border-color:var(--line)}
.bar .tip{font-size:12px;color:var(--muted)}
main{max-width:980px;margin:18px auto 60px;padding:0 18px}
.sheet{background:#fff;border:1px solid var(--line);border-top:3px double var(--line);border-radius:3px;padding:34px 44px;
 box-shadow:0 2px 10px rgba(60,40,10,.06)}
.sheet p{margin:0 0 8px;text-indent:2em;white-space:pre-wrap;word-break:break-word}
.sheet p.noind{text-indent:0}
.sheet h1,.sheet h2,.sheet h3,.sheet h4{font-family:var(--serif);margin:16px 0 8px;line-height:1.4}
.sheet h1{font-size:20px;text-align:center}
.sheet h2{font-size:17px}
.sheet h3{font-size:15px}
.sheet table{border-collapse:collapse;width:100%;margin:10px 0 16px;font-size:12.5px}
.sheet th,.sheet td{border:1px solid #c9c2b0;padding:5px 7px;text-align:left;vertical-align:top;white-space:pre-wrap;word-break:break-word}
.sheet th{background:#f3eee0;font-weight:600}
.slide{background:#fff;border:1px solid var(--line);border-left:5px solid var(--accent);border-radius:3px;padding:14px 18px;margin-bottom:12px}
.slide .no{font:600 12px/1.2 var(--sans);color:var(--accent);letter-spacing:.08em;margin-bottom:6px}
.slide .tx{white-space:pre-wrap;font-size:13.5px}
img.pv{max-width:100%;height:auto;background:#fff;border:1px solid var(--line);border-radius:3px;display:block;margin:0 auto}
pre.json{background:#fff;border:1px solid var(--line);border-radius:3px;padding:14px;font-size:12px;overflow:auto;max-height:78vh;white-space:pre-wrap;word-break:break-word}
iframe.htm{width:100%;height:82vh;border:1px solid var(--line);border-radius:3px;background:#fff}
.warn{background:#fdf3e3;border:1px solid #e2c79a;color:#7a5510;border-radius:3px;padding:8px 12px;margin-bottom:12px;font-size:13px}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}
.tabs span{font-size:12px;padding:3px 9px;border:1px solid var(--line);border-radius:3px;background:var(--card);color:var(--muted)}
"""


def _page(filename, body, dl_url, inline_url, tip=""):
    esc = html.escape
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(filename)} · 预览</title>
<style>{_CSS}</style></head><body>
<div class="bar"><span class="nm">{esc(filename)}</span><span class="tip">{esc(tip)}</span><span class="sp"></span>
<a href="{esc(dl_url)}">下载原文件</a><a class="ghost" href="{esc(inline_url)}" target="_blank">新窗口打开</a></div>
<main>{body}</main></body></html>"""


def _docx_body(path):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(path)
    out = []

    def p_html(p):
        style = (p.style.name or "").lower() if p.style is not None else ""
        txt = "".join(r.text for r in p.runs) or p.text
        if not txt.strip():
            return "<p class='noind'>&nbsp;</p>"
        inner = ""
        for r in p.runs:
            t = html.escape(r.text)
            if not t:
                continue
            inner += f"<b>{t}</b>" if r.bold else t
        if not inner:
            inner = html.escape(txt)
        if "heading" in style or style.startswith("title"):
            lvl = 2
            for i in range(1, 5):
                if str(i) in style:
                    lvl = min(4, i + 1)
                    break
            return f"<h{lvl}>{inner}</h{lvl}>"
        noind = "noind" if (p.paragraph_format.first_line_indent in (None, 0)) else ""
        align = " style='text-align:center'" if (p.alignment is not None and int(p.alignment) == 1) else ""
        return f"<p class='{noind}'{align}>{inner}</p>"

    def t_html(t):
        rows = t.rows
        if not rows:
            return ""
        h = ["<table>"]
        for ri, row in enumerate(rows):
            cells = row.cells
            tag = "th" if ri == 0 else "td"
            h.append("<tr>" + "".join(f"<{tag}>{html.escape(c.text)}</{tag}>" for c in cells) + "</tr>")
        h.append("</table>")
        return "".join(h)

    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            out.append(p_html(Paragraph(child, doc)))
        elif child.tag == qn("w:tbl"):
            out.append(t_html(Table(child, doc)))
    return "<div class='sheet'>" + "\n".join(out) + "</div>", ""


def _xlsx_body(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    parts, notes = [], []
    for ws in wb.worksheets[:6]:
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= MAX_ROWS:
                notes.append(f"工作表「{ws.title}」超过 {MAX_ROWS} 行，只预览前 {MAX_ROWS} 行")
                break
            rows.append(row[:MAX_COLS])
        if not rows:
            parts.append(f"<h3>{html.escape(ws.title)}（空表）</h3>")
            continue
        h = [f"<h3>{html.escape(ws.title)}</h3><table>"]
        for ri, row in enumerate(rows):
            tag = "th" if ri == 0 else "td"
            h.append("<tr>" + "".join(f"<{tag}>{html.escape('' if v is None else str(v))}</{tag}>" for v in row) + "</tr>")
        h.append("</table>")
        parts.append("".join(h))
    if len(wb.worksheets) > 6:
        notes.append(f"共 {len(wb.worksheets)} 个工作表，只预览前 6 个")
    warn = f"<div class='warn'>{html.escape('；'.join(notes))}</div>" if notes else ""
    return warn + "<div class='sheet'>" + "".join(parts) + "</div>", ""


def _pptx_body(path):
    from pptx import Presentation
    prs = Presentation(path)
    out = []
    for i, slide in enumerate(prs.slides, 1):
        chunks = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                chunks.append(f"<div class='tx'>{html.escape(sh.text_frame.text)}</div>")
            if getattr(sh, "has_table", False) and sh.has_table:
                rows = sh.table.rows
                h = ["<table>"]
                for ri, row in enumerate(rows):
                    tag = "th" if ri == 0 else "td"
                    h.append("<tr>" + "".join(f"<{tag}>{html.escape(c.text)}</{tag}>" for c in row.cells) + "</tr>")
                h.append("</table>")
                chunks.append("".join(h))
        out.append(f"<div class='slide'><div class='no'>第 {i} / {len(prs.slides)} 页</div>"
                   + ("".join(chunks) or "<div class='tx muted'>（本页只有图形或图片）</div>") + "</div>")
    tip = "PPTX 预览只列每页的文字与表格；图形、配色与柱图请下载原文件在 PowerPoint/WPS 里看"
    return f"<div class='warn'>{html.escape(tip)}</div>" + "".join(out), tip


def _pre_body(path):
    raw = open(path, "r", encoding="utf-8", errors="replace").read()
    return f"<pre class='json'>{html.escape(raw[:200000])}</pre>", ""


def render(path, filename, dl_url, inline_url, sibling=None):
    """返回完整 HTML 预览页。失败时返回带错误说明的页面（不抛 500）。

    sibling: {扩展名: 下载相对 URL}（同目录下同名文件的其它格式），给 drawio / vsdx 这类不能直接渲染的用。
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    sibling = sibling or {}
    try:
        if ext in ("drawio", "vsdx"):
            for cand, label in ((".svg", "同名 SVG"), (".png", "同名 PNG")):
                if cand in sibling:
                    body = (f"<div class='warn'>{html.escape(filename)} 是源文件（{ext}），浏览器不能直接渲染；"
                            f"下面显示{label}。</div>"
                            f"<img class='pv' src='{html.escape(sibling[cand] + '&inline=1')}' alt='{html.escape(filename)}'>")
                    return _page(filename, body, dl_url, inline_url, f"{ext} 源文件（显示{label}）")
            body = (f"<div class='warn'>{html.escape(filename)} 是 {ext} 源文件，浏览器不能直接渲染；"
                    f"请下载后用 draw.io / Visio 打开（同目录如有同名 svg/png 会自动显示）。</div>")
            return _page(filename, body, dl_url, inline_url, "")
        if ext == "docx":
            body, tip = _docx_body(path)
            return _page(filename, body, dl_url, inline_url, tip or "docx 预览：段落 / 加粗 / 标题 / 表格按文档顺序")
        if ext == "xlsx":
            body, tip = _xlsx_body(path)
            return _page(filename, body, dl_url, inline_url, "xlsx 预览：前 6 个工作表")
        if ext == "pptx":
            body, tip = _pptx_body(path)
            # 时间轴-摘要.pptx 这类由图片转来的：同目录有同名 png 就先把图放出来，文字列表放后面
            if ".png" in sibling:
                body = (f"<div class='warn'>这是图片型 PPTX：先看同名 PNG，下面再列每页文字。</div>"
                        f"<img class='pv' src='{html.escape(sibling['.png'] + '&inline=1')}' alt='{html.escape(filename)}'>" + body)
            return _page(filename, body, dl_url, inline_url, tip)
        if ext in ("svg", "png", "jpg", "jpeg", "gif", "webp"):
            body = f"<img class='pv' src='{html.escape(inline_url)}' alt='{html.escape(filename)}'>"
            return _page(filename, body, dl_url, inline_url, f"{ext} 原图预览")
        if ext in ("html", "htm"):
            body = f"<iframe class='htm' src='{html.escape(inline_url)}'></iframe>"
            return _page(filename, body, dl_url, inline_url, "html 原页面（内嵌）")
        if ext in ("json", "txt", "md", "csv", "xml", "log"):
            body, tip = _pre_body(path)
            return _page(filename, body, dl_url, inline_url, f"{ext} 文本预览")
        body = f"<div class='warn'>这个类型（{html.escape(ext or '无扩展名')}）没有内置预览，请下载原文件。</div>"
        return _page(filename, body, dl_url, inline_url, "")
    except Exception as e:  # 预览失败不能让整个页面挂掉
        body = f"<div class='warn'>预览失败：{html.escape(str(e)[:200])}（可下载原文件查看）</div>"
        return _page(filename, body, dl_url, inline_url, "")
