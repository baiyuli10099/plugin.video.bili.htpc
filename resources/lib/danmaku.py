# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""弹幕：拉取（raw deflate）→ misaka JSON / 内置 ASS。"""

import gzip
import os
import re
import time
import xml.etree.ElementTree as ET
import zlib

import xbmc

import api
import const
import store
import util

SCROLL_SECONDS = 10.0
FIXED_SECONDS = 4.0
BASE_FONT_PX = 48


def decompress(body):
    """B 站弹幕接口 Content-Encoding 是 deflate，但实际是 raw deflate。"""
    if not body:
        return ""
    stripped = body.lstrip()
    if stripped[:1] == b"<":
        return body.decode("utf-8", "replace")
    for fn in (
        lambda b: zlib.decompress(b, -15),
        lambda b: zlib.decompress(b),
        lambda b: gzip.decompress(b),
        lambda b: zlib.decompress(b, 47),
    ):
        try:
            return fn(body).decode("utf-8", "replace")
        except Exception:
            continue
    return body.decode("utf-8", "replace")


def fetch_xml(cid, client=None):
    client = client or api.get_client()
    body = client.danmaku_xml(cid)
    return decompress(body)


def parse_xml(xml_text):
    items = []
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        idx = xml_text.find("<")
        if idx <= 0:
            return items
        try:
            root = ET.fromstring(xml_text[idx:])
        except Exception:
            return items
    for node in root.iter("d"):
        fields = (node.get("p") or "").split(",")
        text = util.clean_text(node.text or "")
        if len(fields) < 4 or not text:
            continue
        try:
            start = float(fields[0])
            mode = int(fields[1])
            color = int(fields[3])
        except (TypeError, ValueError):
            continue
        if mode >= 7:  # 高级/代码弹幕跳过
            continue
        items.append({"t": start, "mode": mode, "color": color & 0xFFFFFF, "text": text})
    items.sort(key=lambda item: item["t"])
    return items


def _block_words():
    raw = store.get_setting("danmaku_block", "")
    return [w.strip() for w in re.split(r"[,，;；\s]+", raw) if w.strip()]


def _prepare_items(items, max_count, show_top=True, show_bottom=True, duration=0):
    words = _block_words()
    if words:
        items = [it for it in items if not any(w in it["text"] for w in words)]
    if show_top is False:
        items = [it for it in items if it["mode"] != 5]
    if show_bottom is False:
        items = [it for it in items if it["mode"] != 4]
    if duration and duration > 0:
        limit = duration + 3
        items = [it for it in items if it["t"] <= limit]
    # 去重：3 秒内重复出现的相同文本只保留一条（过滤刷屏）
    deduped = []
    last_seen = {}
    for it in items:
        prev = last_seen.get(it["text"])
        if prev is not None and it["t"] - prev < 3.0:
            continue
        last_seen[it["text"]] = it["t"]
        deduped.append(it)
    items = deduped
    if max_count and len(items) > max_count:
        step = len(items) / float(max_count)
        items = [items[int(i * step)] for i in range(max_count)]
    return items


def items_to_misaka_json(items):
    comments = [
        {"p": "%.3f,%d,%d,bili" % (it["t"], it["mode"], it["color"]), "m": it["text"]}
        for it in items
    ]
    return {"comments": comments}


# ------------------------------------------------------------------ ASS
def _ass_time(seconds):
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return "%d:%02d:%05.2f" % (hours, minutes, secs)


def _ass_escape(text):
    text = (text or "").replace("\\", "\\\\")
    text = text.replace("{", "\\{").replace("}", "\\}")
    text = text.replace("\r", "").replace("\n", "\\N")
    return text


def _ass_color_tag(color_int, opacity):
    color_int = int(color_int) & 0xFFFFFF
    red = (color_int >> 16) & 0xFF
    green = (color_int >> 8) & 0xFF
    blue = color_int & 0xFF
    alpha = int((1.0 - max(0.0, min(1.0, opacity))) * 255)
    return "\\c&H%02X%02X%02X&\\1a&H%02X&" % (blue, green, red, alpha)


def _text_width(text, font_size):
    width = 0.0
    for ch in text:
        width += font_size if ord(ch) > 0x2E80 else font_size * 0.58
    return max(1.0, width)


def _default_font_name():
    try:
        if xbmc.getCondVisibility("System.Platform.Android"):
            return "Noto Sans CJK SC"
    except Exception:
        pass
    return "Microsoft YaHei"


def items_to_ass(items, output_path, width=1920, height=1080, font_scale=1.0,
                 opacity=0.85, font_name=None):
    width = int(width or 1920)
    height = int(height or 1080)
    font_name = font_name or _default_font_name()
    font_size = max(12, int(BASE_FONT_PX * height / 1080.0 * font_scale))
    line_height = font_size + 12
    lanes = max(1, min(12, int(height * 0.9 / float(line_height)) - 1))
    fixed_lanes = max(1, lanes // 2)

    scroll_free = [0.0] * lanes
    top_free = [0.0] * fixed_lanes
    bottom_free = [0.0] * fixed_lanes
    events = []

    for it in items:
        start = it["t"]
        mode = it["mode"]
        text = it["text"]
        escaped = _ass_escape(text)
        text_w = _text_width(text, font_size)
        tags = "%s\\fs%d\\bord2\\shad0" % (_ass_color_tag(it["color"], opacity), font_size)

        if mode == 5:  # 顶部
            slot = None
            for i, free_at in enumerate(top_free):
                if start >= free_at:
                    slot = i
                    break
            if slot is None:
                continue
            top_free[slot] = start + FIXED_SECONDS
            y = int(slot * line_height + line_height * 0.4)
            effect = "\\an8\\pos(%d,%d)" % (width // 2, y)
            end = start + FIXED_SECONDS
        elif mode == 4:  # 底部
            slot = None
            for i, free_at in enumerate(bottom_free):
                if start >= free_at:
                    slot = i
                    break
            if slot is None:
                continue
            bottom_free[slot] = start + FIXED_SECONDS
            y = int(height - slot * line_height - line_height * 0.4)
            effect = "\\an2\\pos(%d,%d)" % (width // 2, y)
            end = start + FIXED_SECONDS
        else:  # 滚动
            text_time = (width * SCROLL_SECONDS) / (width + text_w)
            slot = None
            for i, free_at in enumerate(scroll_free):
                if start + text_time + 0.8 >= free_at:
                    slot = i
                    break
            if slot is None:
                continue
            scroll_free[slot] = start + SCROLL_SECONDS
            y = int(slot * line_height + line_height * 0.4)
            effect = "\\move(%d,%d,%d,%d)" % (width, y, -int(text_w), y)
            end = start + SCROLL_SECONDS

        events.append(
            "Dialogue: 0,%s,%s,Default,,0,0,0,,{%s%s}%s"
            % (_ass_time(start), _ass_time(end), effect, tags, escaped)
        )

    header = (
        "[Script Info]\n"
        "Title: Bilibili Danmaku\n"
        "ScriptType: V4.00+\n"
        "Collisions: Normal\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n"
        "Timer: 100.0\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default, %s, %d, &H00FFFFFF, &H00FFFFFF, &H00000000, &H00000000, "
        "0, 0, 0, 0, 100, 100, 0, 0, 1, 2, 0, 7, 0, 0, 0, 0\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    ) % (width, height, font_name, font_size)

    directory = os.path.dirname(output_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    # UTF-8 BOM，避免电视盒子误判编码
    with open(output_path, "w", encoding="utf-8-sig", newline="\n") as handle:
        handle.write(header)
        handle.write("\n".join(events))
        handle.write("\n")
    return len(events)


def misaka_available():
    try:
        return bool(xbmc.getCondVisibility("System.HasAddon(service.misaka.danmaku)"))
    except Exception:
        return False


def disable_misaka_auto_match():
    """本插件始终通过 loadlocal 下发弹幕；关闭 misaka 的自动匹配，避免它覆盖本地弹幕或弹错误提示。"""
    try:
        import xbmcaddon
        misaka = xbmcaddon.Addon("service.misaka.danmaku")
        if str(misaka.getSetting("auto_match")).strip().lower() != "false":
            misaka.setSetting("auto_match", "false")
            util.log("misaka auto_match disabled (danmaku is loaded locally by bili.htpc)")
    except Exception as e:
        util.log("disable misaka auto_match failed: %s" % e, xbmc.LOGWARNING)


def prepare(cid, duration=0, width=1920, height=1080, client=None):
    """准备弹幕资源。返回 dict: backend / misaka_path / ass_path / count。失败静默降级。"""
    result = {"backend": "off", "misaka_path": "", "ass_path": "", "count": 0}
    backend = const.DANMAKU_BACKENDS.get(store.get_int("danmaku_backend", 0), "misaka")
    if backend == "off":
        return result
    if backend == "misaka" and not misaka_available():
        util.log("misaka not available, fallback to builtin ASS")
        backend = "builtin"
    if backend == "misaka":
        disable_misaka_auto_match()
    try:
        xml_text = fetch_xml(cid, client=client)
        items = parse_xml(xml_text)
    except Exception as e:
        util.log("danmaku fetch failed cid=%s: %s" % (cid, e), xbmc.LOGWARNING)
        return result
    if not items:
        return result

    max_count = max(100, store.get_int("danmaku_max", 1000))
    show_top = store.get_bool("danmaku_top", True)
    show_bottom = store.get_bool("danmaku_bottom", True)
    font_scale = max(0.5, min(2.0, store.get_int("danmaku_font", 100) / 100.0))
    opacity = max(0.2, min(1.0, store.get_int("danmaku_opacity", 85) / 100.0))
    items = _prepare_items(items, max_count, show_top, show_bottom, duration)
    if not items:
        return result

    stamp = "%s_%d" % (cid, int(time.time()))
    try:
        os.makedirs(store.DANMAKU_DIR, exist_ok=True)
        if backend == "misaka":
            mpath = os.path.join(store.DANMAKU_DIR, "misaka_%s.json" % stamp)
            util.write_json(mpath, items_to_misaka_json(items))
            result.update(backend="misaka", misaka_path=mpath, count=len(items))
            # 同时生成内置 ASS 作为 misaka 失败时的兜底
            try:
                apath = os.path.join(store.DANMAKU_DIR, "danmaku_%s.ass" % stamp)
                items_to_ass(items, apath, width, height, font_scale, opacity)
                result["ass_path"] = apath
            except Exception as e:
                util.log("fallback ass build failed: %s" % e, xbmc.LOGWARNING)
        else:
            apath = os.path.join(store.DANMAKU_DIR, "danmaku_%s.ass" % stamp)
            count = items_to_ass(items, apath, width, height, font_scale, opacity)
            result.update(backend="builtin", ass_path=apath, count=count)
    except Exception as e:
        util.log("danmaku prepare failed: %s" % e, xbmc.LOGWARNING)
    return result
