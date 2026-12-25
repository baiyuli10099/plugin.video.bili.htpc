# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""B 站 WBI 签名（实测可用）。"""

import hashlib
import time
import urllib.parse

MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61,
    26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36,
    20, 34, 44, 52,
]


def get_mixin_key(img_key, sub_key):
    orig = (img_key or "") + (sub_key or "")
    return "".join(orig[i] for i in MIXIN_TAB if i < len(orig))[:32]


def sign(params, mixin_key):
    """返回带 wts 与 w_rid 的 query string。"""
    p = {}
    for k, v in params.items():
        if v is None:
            continue
        p[k] = "".join(ch for ch in str(v) if ch not in "!'()*")
    p["wts"] = int(time.time())
    query = urllib.parse.urlencode(sorted(p.items()), quote_via=urllib.parse.quote)
    w_rid = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return query + "&w_rid=" + w_rid
