# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""小工具：日志、提示、格式化、JSON 读写。"""

import html
import json
import os
import re
import time

import xbmc
import xbmcgui

LOG_PREFIX = "[bili.htpc] "


def log(msg, level=None):
    if level is None:
        level = xbmc.LOGINFO
    try:
        xbmc.log(LOG_PREFIX + str(msg), level)
    except Exception:
        pass


def notify(msg, heading="哔哩哔哩", ms=3500, error=False):
    try:
        icon = xbmcgui.NOTIFICATION_ERROR if error else xbmcgui.NOTIFICATION_INFO
        xbmcgui.Dialog().notification(heading, str(msg), icon, ms)
    except Exception:
        log("notify failed: %s" % msg)


def to_int(value, default=0):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def parse_duration(value):
    """把 '12:34' / '1:02:03' / 毫秒数 / 秒数 统一成秒。"""
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        # 大于 100000 的按毫秒处理
        if value > 100000:
            return int(value / 1000)
        return int(value)
    text = str(value).strip()
    if not text:
        return 0
    if ":" in text:
        parts = text.split(":")
        total = 0
        try:
            for part in parts:
                total = total * 60 + int(float(part))
            return total
        except (TypeError, ValueError):
            return 0
    try:
        num = float(text)
        return int(num / 1000) if num > 100000 else int(num)
    except (TypeError, ValueError):
        return 0


def format_duration(seconds):
    seconds = max(0, to_int(seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%02d:%02d" % (m, s)


def format_count(n):
    n = to_int(n)
    if n >= 100000000:
        return "%.1f亿" % (n / 100000000.0)
    if n >= 10000:
        return "%.1f万" % (n / 10000.0)
    return str(n)


def format_datetime(ts):
    """Unix 时间戳（秒）→ 本地时间 'YYYY-MM-DD HH:MM'；无效返回空串。"""
    ts = to_int(ts, 0)
    if ts <= 0:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return ""


_TAG_RE = re.compile(r"<[^>]+>")
# Estuary 字体缺字形的符号/emoji（会显示成方框），统一去掉
_UNSUPPORTED_RE = re.compile(
    "[\U00010000-\U0010FFFF\u2600-\u27BF\u2B00-\u2BFF\uFE00-\uFE0F\u200D\u20E3]"
)


def clean_text(text):
    """去掉 HTML 标签、还原实体、压缩空白，并剔除字体不支持的 emoji 符号。"""
    if not text:
        return ""
    text = str(text)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    text = _UNSUPPORTED_RE.sub("", text)
    text = text.replace("\r", " ").replace("\n", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def https_url(url):
    if not url:
        return ""
    url = str(url).strip()
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[7:]
    return url


def iso_duration(seconds):
    try:
        seconds = max(0.0, float(seconds))
    except (TypeError, ValueError):
        seconds = 0.0
    return "PT%.3fS" % seconds


def now():
    return time.time()


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    """原子写 JSON（先写临时文件再替换）。"""
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        try:
            os.replace(tmp, path)
        except Exception:
            # 某些平台/路径不支持 replace，退化为直接写
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            try:
                os.remove(tmp)
            except OSError:
                pass
        return True
    except Exception as e:
        log("write_json failed %s: %s" % (path, e), xbmc.LOGWARNING)
        return False
