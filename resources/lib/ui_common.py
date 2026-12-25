# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""UI 公共工具：接口数据归一化 + 封面缩略图本地缓存 + ListItem 构建。"""

import hashlib
import json
import os
import threading
import urllib.parse
import urllib.request

import xbmc
import xbmcgui

import const
import store
import util


# ---------------------------------------------------------------- thumbnails
def thumb_cache_path(url, width=320, height=180):
    key = hashlib.md5(("%d_%d_%s" % (width, height, url)).encode("utf-8")).hexdigest()[:24]
    return os.path.join(store.THUMB_DIR, key + ".jpg")


def _download_thumb(url, dest, timeout=4):
    headers = {
        "User-Agent": const.USER_AGENT,
        "Referer": const.REFERER,
        "Accept": "image/*,*/*;q=0.8",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if resp.status != 200:
            return False
        if ctype and not ctype.startswith("image") and ctype != "application/octet-stream":
            return False
        data = resp.read(2 * 1024 * 1024)
    if len(data) < 200:
        return False
    os.makedirs(store.THUMB_DIR, exist_ok=True)
    # 每个线程用独立临时文件，避免后台预取与 /thumb 代理同时下载同一张图时互相覆盖
    tmp = "%s.%d.tmp" % (dest, threading.get_ident())
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.replace(tmp, dest)
    except Exception:
        with open(dest, "wb") as f:
            f.write(data)
        try:
            os.remove(tmp)
        except OSError:
            pass
    return True


def _hdslb_variants(url, width=320, height=180):
    """返回 B 站图片 URL 的候选列表：优先缩放小图，其次原图。

    注意：直播关注接口返回的 face 头像等 URL 没有扩展名，直接拼 @ 缩放后缀
    会失败，需要先补 .jpg 再拼缩放后缀。
    """
    if not url or "hdslb.com" not in url or "@" in url:
        return [url] if url else []
    base, sep, query = url.partition("?")
    last = base.rsplit("/", 1)[-1]
    if "." not in last:
        base = base + ".jpg"
    sized = "%s@%dw_%dh_1c.jpg" % (base, width, height)
    if sep:
        orig = base + "?" + query
        sized = sized + "?" + query
    else:
        orig = base
    return [sized, orig] if sized != orig else [orig]


def thumb_url(cover, width=320, height=180):
    """B 站图片 CDN 支持缩放后缀：列表缩略图用小图，加载快很多。"""
    variants = _hdslb_variants((cover or "").strip(), width, height)
    return variants[0] if variants else ""


def cache_thumb(url, width=320, height=180, timeout=4):
    """把封面下载到本地缓存目录，返回本地路径；失败返回空串。"""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        dest = thumb_cache_path(url, width, height)
        if os.path.isfile(dest) and os.path.getsize(dest) > 200:
            return dest
    except OSError:
        return ""
    candidates = _hdslb_variants(url, width, height) if url.startswith("http") else [url]
    for cand in candidates:
        for _attempt in range(2):  # 网络偶发断开时重试一次
            try:
                if _download_thumb(cand, dest, timeout=timeout):
                    return dest
            except Exception:
                pass
    return ""


def prefetch_thumbs(urls, width=320, height=180, workers=10, timeout=2.0):
    """并发把封面下载到本地缓存；最多等待 timeout 秒（未完成的在后台守护线程里继续）。
    返回 {url: 本地路径}（只含已就绪的）；调用方对未就绪的走本地 /thumb 代理。"""
    unique = []
    seen = set()
    for u in urls or []:
        if u and u not in seen:
            seen.add(u)
            unique.append(u)
    result = {}
    pending = []
    for u in unique:
        try:
            dest = thumb_cache_path(u, width, height)
            if os.path.isfile(dest) and os.path.getsize(dest) > 200:
                result[u] = dest
                continue
        except OSError:
            pass
        pending.append(u)
    if not pending:
        return result
    lock = threading.Lock()
    queue = list(pending)
    qlock = threading.Lock()
    done = threading.Event()
    remaining = [len(pending)]

    def worker():
        while True:
            with qlock:
                if not queue:
                    return
                u = queue.pop(0)
            try:
                p = cache_thumb(u, width, height)
            except Exception:
                p = ""
            with lock:
                if p:
                    result[u] = p
                remaining[0] -= 1
                if remaining[0] <= 0:
                    done.set()

    for _ in range(min(workers, len(pending))):
        threading.Thread(target=worker, name="BiliThumb", daemon=True).start()
    done.wait(timeout)
    with lock:
        return dict(result)


def _mpd_port():
    try:
        state = store.load_state()
        port = util.to_int(state.get("mpd_port"), 0)
        if port > 0:
            return port
    except Exception:
        pass
    return util.to_int(store.get_int("mpd_port", 54321), 54321) or 54321


def local_thumb(cover, width=320, height=180):
    """优先返回已缓存的本地缩略图路径；否则返回本地 /thumb 代理地址。

    Kodi 直连 B 站图片 CDN 偶发失败（curl error 56），交给 service 的
    /thumb 代理用插件自己的请求头下载并缓存，Kodi 只访问 127.0.0.1，稳定且快。
    """
    cover = (cover or "").strip()
    if not cover:
        return ""
    try:
        dest = thumb_cache_path(cover, width, height)
        if os.path.isfile(dest) and os.path.getsize(dest) > 200:
            return dest
    except OSError:
        pass
    if cover.startswith("http"):
        return "http://127.0.0.1:%d/thumb?u=%s&w=%d&h=%d" % (
            _mpd_port(), urllib.parse.quote(cover, safe=""), width, height)
    return thumb_url(cover, width, height)


# ---------------------------------------------------------------- normalize
def _owner_name(item):
    owner = item.get("owner") or item.get("upper") or {}
    if isinstance(owner, dict):
        return owner.get("name") or ""
    return item.get("author") or ""


def video_from_archive(item):
    """popular / ranking / newlist / rcmd / related / space vlist / fav / search / toview 统一结构。"""
    item = item or {}
    bvid = item.get("bvid") or ""
    title = util.clean_text(item.get("title") or "")
    cover = util.https_url(item.get("pic") or item.get("cover") or "")
    raw_duration = item.get("duration")
    if raw_duration is None:
        raw_duration = item.get("length")
    duration = util.parse_duration(raw_duration)
    stat = item.get("stat") if isinstance(item.get("stat"), dict) else {}
    raw_play = stat.get("view") if stat.get("view") is not None else item.get("play")
    raw_danmaku = stat.get("danmaku") if stat.get("danmaku") is not None else item.get("video_review")
    play = util.to_int(raw_play, 0)
    danmaku = util.to_int(raw_danmaku, 0)
    owner = _owner_name(item)
    owner_obj = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    owner_mid = util.to_int(owner_obj.get("mid") if owner_obj.get("mid") is not None else item.get("mid"), 0)
    parts = []
    if owner:
        parts.append(owner)
    if duration:
        parts.append(util.format_duration(duration))
    if play:
        parts.append("%s播放" % util.format_count(play))
    progress = util.to_int(item.get("progress"), 0)
    if progress:
        parts.append("看到 %s" % util.format_duration(progress))
    pubdate = util.to_int(item.get("created") or item.get("pubdate") or item.get("ctime"), 0)
    return {
        "kind": "video",
        "bvid": bvid,
        "aid": util.to_int(item.get("aid"), 0) or None,
        "cid": util.to_int(item.get("cid"), 0),
        "ep_id": item.get("ep_id"),
        "is_pgc": bool(item.get("is_pgc")),
        "title": title,
        "cover": cover,
        "subtitle": " · ".join(parts),
        "owner": owner,
        "owner_mid": owner_mid,
        "duration": duration,
        "play": play,
        "danmaku": danmaku,
        "pubdate": pubdate,
        "tname": util.clean_text(item.get("tnamev2") or item.get("tname") or ""),
        "desc": util.clean_text(item.get("desc") or item.get("description") or item.get("intro") or ""),
    }


def video_from_history(item):
    item = item or {}
    history = item.get("history") if isinstance(item.get("history"), dict) else {}
    owner_info = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    owner = owner_info.get("name") or item.get("author_name") or ""
    cover = util.https_url(
        item.get("cover") or item.get("cover43") or item.get("pic") or item.get("first_frame") or ""
    )
    title = util.clean_text(item.get("title") or "")
    bvid = item.get("bvid") or history.get("bvid") or ""
    cid = util.to_int(item.get("cid"), 0)
    page = item.get("page") if isinstance(item.get("page"), dict) else {}
    if not cid and page:
        cid = util.to_int(page.get("cid"), 0)
    ep_id = item.get("epid") or item.get("ep_id") or history.get("epid") or history.get("ep_id")
    is_pgc = bool(ep_id) or item.get("business") == "pgc" or history.get("business") == "pgc"
    if is_pgc:
        show_title = util.clean_text(item.get("show_title") or "")
        return {
            "kind": "video", "bvid": bvid, "aid": util.to_int(item.get("aid"), 0) or None,
            "cid": cid, "ep_id": ep_id, "is_pgc": True,
            "title": title + (" - " + show_title if show_title else ""),
            "cover": cover, "subtitle": "追番记录", "owner": owner, "duration": 0,
            "play": 0, "danmaku": 0, "tname": "", "desc": "",
        }
    duration = util.parse_duration(item.get("duration"))
    progress = util.to_int(item.get("progress"), 0)
    parts = []
    if owner:
        parts.append(owner)
    if duration:
        parts.append(util.format_duration(duration))
    if progress:
        parts.append("看到 %s" % util.format_duration(progress))
    return {
        "kind": "video", "bvid": bvid, "aid": util.to_int(item.get("aid"), 0) or None,
        "cid": cid, "ep_id": None, "is_pgc": False,
        "title": title, "cover": cover, "subtitle": " · ".join(parts),
        "owner": owner, "duration": duration, "play": 0, "danmaku": 0,
        "tname": util.clean_text(item.get("tnamev2") or item.get("tname") or ""),
        "desc": util.clean_text(item.get("desc") or ""),
    }


def video_from_toview(item):
    return video_from_archive(item)


def video_from_follow(item):
    item = item or {}
    title = util.clean_text(item.get("title") or "")
    cover = util.https_url(item.get("cover") or "")
    season_id = item.get("season_id")
    if not season_id:
        link = item.get("link") or ""
        for marker in ("/ss", "/season/"):
            if marker in link:
                tail = link.split(marker, 1)[1]
                digits = ""
                for ch in tail:
                    if ch.isdigit():
                        digits += ch
                    else:
                        break
                season_id = util.to_int(digits, 0) or None
                break
    new_ep = item.get("new_ep") or {}
    index_show = new_ep.get("index_show") if isinstance(new_ep, dict) else ""
    badge = util.clean_text(item.get("badge") or "")
    subtitle = " · ".join([x for x in (badge, index_show) if x])
    return {
        "kind": "video", "bvid": "", "cid": 0, "ep_id": None, "season_id": season_id,
        "is_pgc": True, "title": title, "cover": cover, "subtitle": subtitle,
        "owner": "", "duration": 0, "play": 0, "danmaku": 0, "desc": "",
    }


def video_from_pgc_episode(ep, season_cover="", season_title=""):
    ep = ep or {}
    ep_id = ep.get("id") or ep.get("ep_id")
    title = util.clean_text(ep.get("long_title") or ep.get("title") or season_title or "")
    badge = util.clean_text(ep.get("badge") or "")
    label = title
    if badge and badge not in title:
        label = "%s %s" % (badge, title)
    return {
        "kind": "video",
        "bvid": ep.get("bvid") or "",
        "aid": util.to_int(ep.get("aid"), 0) or None,
        "cid": util.to_int(ep.get("cid"), 0),
        "ep_id": ep_id,
        "is_pgc": True,
        "title": label,
        "cover": util.https_url(ep.get("cover") or season_cover),
        "subtitle": "第%s话" % ep.get("title") if ep.get("title") else "",
        "owner": season_title,
        "duration": util.parse_duration(ep.get("duration")),
        "play": 0,
        "danmaku": 0,
        "desc": util.clean_text(ep.get("long_title") or ""),
    }


def live_from_room(item):
    """直播房间统一结构（推荐 / 分区 / 关注列表）。"""
    item = item or {}
    roomid = util.to_int(item.get("roomid") or item.get("id"), 0)
    title = util.clean_text(item.get("title") or "")
    uname = util.clean_text(item.get("uname") or "")
    cover = util.https_url(
        item.get("cover") or item.get("room_cover") or item.get("user_cover")
        or item.get("system_cover") or item.get("face") or ""
    )
    online = util.to_int(item.get("online"), 0)
    area = util.clean_text(
        item.get("area_name") or item.get("area_name_v2") or item.get("area_v2_name")
        or item.get("cate_name") or ""
    )
    live_status = item.get("live_status")
    parts = []
    if uname:
        parts.append(uname)
    if online:
        parts.append("%s人气" % util.format_count(online))
    if area:
        parts.append(area)
    if live_status is not None and util.to_int(live_status, 0) != 1:
        parts.append("未开播")
    return {
        "kind": "live",
        "roomid": roomid,
        "title": title or uname,
        "cover": cover,
        "subtitle": " · ".join(parts),
        "uname": uname,
        "live_status": live_status,
    }


# ---------------------------------------------------------------- listitem
def wrap_title(text, max_units=22, max_lines=2):
    """Kodi 的 wrapmultiline 不会给中文断行（无空格），这里手动按显示宽度插入换行。"""
    text = (text or "").replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return ""
    lines = []
    cur = ""
    cur_units = 0
    idx = 0
    n = len(text)
    while idx < n:
        ch = text[idx]
        u = 2 if ord(ch) > 0x2E80 else 1
        if cur_units + u > max_units and cur:
            lines.append(cur)
            cur = ""
            cur_units = 0
            if len(lines) >= max_lines:
                break
            continue
        cur += ch
        cur_units += u
        idx += 1
    if idx >= n and cur and len(lines) < max_lines:
        lines.append(cur)
    elif cur and len(lines) < max_lines:
        lines.append(cur)
    if idx < n and lines:
        last = lines[-1]
        while last and sum(2 if ord(c) > 0x2E80 else 1 for c in last) > max_units - 2:
            last = last[:-1]
        lines[-1] = last + "…"
    return "\n".join(lines)


def make_listitem(v, wrap_units=22):
    li = xbmcgui.ListItem(label=wrap_title(v.get("title") or "", wrap_units) or (v.get("title") or ""),
                          label2=v.get("subtitle") or "")
    cover = v.get("cover") or ""
    if cover:
        thumb = local_thumb(cover)
        try:
            li.setArt({"thumb": thumb or cover, "icon": thumb or cover})
        except Exception:
            pass
    li.setProperty("kind", v.get("kind") or "video")
    li.setProperty("data", json.dumps(v, ensure_ascii=False))
    try:
        tag = li.getVideoInfoTag()
        tag.setTitle(v.get("title") or "")
        if v.get("subtitle"):
            tag.setTagLine(v.get("subtitle"))
        if v.get("duration"):
            tag.setDuration(int(v["duration"]))
        if v.get("desc"):
            tag.setPlot(v["desc"])
        tag.setMediaType("video")
    except Exception:
        pass
    return li


def make_action_item(label, action, label2="", data=None):
    li = xbmcgui.ListItem(label=label, label2=label2)
    li.setProperty("kind", "action")
    li.setProperty("action", action)
    if data is not None:
        li.setProperty("data", json.dumps(data, ensure_ascii=False))
    return li


def make_region_item(rid, name):
    li = xbmcgui.ListItem(label=name, label2="分区")
    li.setProperty("kind", "region")
    li.setProperty("rid", str(rid))
    return li


def make_pager_item(label="下一页"):
    li = xbmcgui.ListItem(label=label, label2="继续加载")
    li.setProperty("kind", "pager")
    return li


def make_end_item(label="— 已经到底了 —"):
    li = xbmcgui.ListItem(label=label)
    li.setProperty("kind", "info")
    return li


# ---------------------------------------------------------------- player state
def player_active():
    """是否有视频正在播放（包括 Kodi 21 的“后台播放”状态）。"""
    try:
        return bool(xbmc.getCondVisibility("Player.HasVideo") or xbmc.getCondVisibility("Player.Paused"))
    except Exception:
        return False


def stop_playback():
    try:
        xbmc.executebuiltin("PlayerControl(Stop)")
    except Exception:
        pass


def is_key(code, ch):
    """判断 action 是否为键盘字母键（buttonCode = KEY_VKEY | ascii）。"""
    if (code & 0xF000) != 0xF000:
        return False
    vkey = code & 0xFF
    return 32 <= vkey < 127 and chr(vkey).lower() == ch.lower()
