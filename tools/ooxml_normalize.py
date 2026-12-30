#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OOXML（.docx / .xlsx）可复现归一化。

同一份输入在同一份工具链下应当得到逐字节相同的产物；Word / Excel 文件本质是
ZIP，时间戳与 core.xml 的 created/modified 会随构建时刻变化。这里把它们钉死：
  - ZIP 条目按文件名排序、时间戳固定为构建 epoch、压缩级别固定
  - docProps/core.xml 的 dcterms:created / dcterms:modified 改为 epoch
其余字节原样保留（不碰正文、不重排 XML）。
"""
import os
import re
import zipfile


def _iso(epoch: int) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _zip_time(epoch: int):
    import datetime
    t = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
    return (max(t.year, 1980), t.month, t.day, t.hour, t.minute, t.second)


def normalize(path: str, epoch: int) -> None:
    iso = _iso(epoch)
    ts = _zip_time(epoch)
    with zipfile.ZipFile(path) as z:
        items = sorted((i.filename, z.read(i.filename)) for i in z.infolist() if not i.is_dir())
    out = []
    core_re = re.compile(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*(</dcterms:(?:created|modified)>)")
    for name, data in items:
        if name == "docProps/core.xml":
            data = core_re.sub(lambda m: m.group(1) + iso.encode() + m.group(2), data)
        out.append((name, data))
    tmp = path + ".norm"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in out:
            zi = zipfile.ZipInfo(name, date_time=ts)
            zi.external_attr = 0o600 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    os.replace(tmp, path)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        raise SystemExit("用法: ooxml_normalize.py <file.docx|file.xlsx> <epoch秒>")
    normalize(sys.argv[1], int(sys.argv[2]))
