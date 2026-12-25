# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""二维码图片生成：使用内置的纯 Python segno（无第三方依赖）。"""

import os


def make_qr_png(text, path, scale=None, border=2):
    try:
        import segno
    except ImportError:
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import segno
    qr = segno.make(text, error="m")
    if not scale:
        width = qr.symbol_size(border=border)[0]
        scale = max(4, int(560 / max(1, width)))
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    qr.save(path, scale=scale, border=border, dark="#000000", light="#ffffff")
    return path
