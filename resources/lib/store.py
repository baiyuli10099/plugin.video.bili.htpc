# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""本地存储：设置、Cookie、状态、观看进度、搜索历史、缓存、临时目录。"""

import os
import time

import xbmc
import xbmcaddon
import xbmcvfs

from const import ADDON_ID
import util

try:
    _ADDON = xbmcaddon.Addon(ADDON_ID)
    _PROFILE = xbmcvfs.translatePath(_ADDON.getAddonInfo("profile"))
    _ADDON_PATH = xbmcvfs.translatePath(_ADDON.getAddonInfo("path"))
except Exception:
    _ADDON = None
    _PROFILE = ""
    _ADDON_PATH = ""

PROFILE = os.path.normpath(_PROFILE) if _PROFILE else ""
ADDON_PATH = os.path.normpath(_ADDON_PATH) if _ADDON_PATH else ""
TMP_DIR = os.path.join(PROFILE, "tmp")
MPD_DIR = os.path.join(TMP_DIR, "mpd")
DANMAKU_DIR = os.path.join(TMP_DIR, "danmaku")
SUB_DIR = os.path.join(TMP_DIR, "sub")
CACHE_DIR = os.path.join(PROFILE, "cache")
THUMB_DIR = os.path.join(CACHE_DIR, "thumbs")

COOKIES_FILE = os.path.join(PROFILE, "cookies.json")
STATE_FILE = os.path.join(PROFILE, "state.json")
HISTORY_FILE = os.path.join(PROFILE, "history.json")
PENDING_FILE = os.path.join(TMP_DIR, "pending_play.json")


def ensure_dirs():
    for d in (PROFILE, TMP_DIR, MPD_DIR, DANMAKU_DIR, SUB_DIR, CACHE_DIR, THUMB_DIR):
        if d:
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass


# ---------------------------------------------------------------- settings
def get_setting(key, default=""):
    try:
        value = _ADDON.getSetting(key)
        if value is None or value == "":
            return default
        return value
    except Exception:
        return default


def get_int(key, default=0):
    value = get_setting(key, None)
    if value is None:
        return default
    return util.to_int(value, default)


def get_bool(key, default=False):
    value = get_setting(key, None)
    if value is None:
        return default
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def set_setting(key, value):
    try:
        if isinstance(value, bool):
            value = "true" if value else "false"
        _ADDON.setSetting(key, str(value))
        return True
    except Exception as e:
        util.log("setSetting %s failed: %s" % (key, e), xbmc.LOGWARNING)
        return False


# ---------------------------------------------------------------- cookies
def load_cookies():
    data = util.read_json(COOKIES_FILE, {})
    return data if isinstance(data, dict) else {}


def save_cookies(cookies):
    return util.write_json(COOKIES_FILE, cookies)


def clear_cookies():
    try:
        if os.path.exists(COOKIES_FILE):
            os.remove(COOKIES_FILE)
    except OSError:
        pass


# ---------------------------------------------------------------- state
def load_state():
    data = util.read_json(STATE_FILE, {})
    return data if isinstance(data, dict) else {}


def update_state(**kwargs):
    state = load_state()
    state.update(kwargs)
    util.write_json(STATE_FILE, state)
    return state


# ---------------------------------------------------------------- history
def load_history():
    data = util.read_json(HISTORY_FILE, {})
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("progress"), dict):
        data["progress"] = {}
    if not isinstance(data.get("search"), list):
        data["search"] = []
    return data


def _save_history(data):
    util.write_json(HISTORY_FILE, data)


def get_progress(key):
    entry = load_history()["progress"].get(key)
    if isinstance(entry, dict):
        return entry
    return None


def set_progress(key, pos, total, title="", extra=None):
    data = load_history()
    entry = {
        "pos": int(max(0, pos)),
        "total": int(max(0, total)),
        "title": title,
        "ts": int(time.time()),
    }
    if extra:
        entry.update(extra)
    data["progress"][key] = entry
    # 只保留最近 200 条
    if len(data["progress"]) > 200:
        ordered = sorted(data["progress"].items(), key=lambda kv: kv[1].get("ts", 0))
        data["progress"] = dict(ordered[-200:])
    _save_history(data)


def clear_progress(key):
    data = load_history()
    if key in data["progress"]:
        del data["progress"][key]
        _save_history(data)


def get_search_history():
    return list(load_history()["search"])


def add_search_history(term):
    term = (term or "").strip()
    if not term:
        return
    data = load_history()
    items = [x for x in data["search"] if x != term]
    items.insert(0, term)
    data["search"] = items[:20]
    _save_history(data)


def clear_search_history():
    data = load_history()
    data["search"] = []
    _save_history(data)


# ---------------------------------------------------------------- cache
def cache_get(name, ttl=300):
    path = os.path.join(CACHE_DIR, name + ".json")
    data = util.read_json(path, None)
    if isinstance(data, dict) and time.time() - data.get("ts", 0) < ttl:
        return data.get("data")
    return None


def cache_set(name, data):
    ensure_dirs()
    path = os.path.join(CACHE_DIR, name + ".json")
    util.write_json(path, {"ts": time.time(), "data": data})


# ---------------------------------------------------------------- pending
def read_pending():
    data = util.read_json(PENDING_FILE, None)
    return data if isinstance(data, dict) else None


def write_pending(data):
    return util.write_json(PENDING_FILE, data)


def clear_pending():
    try:
        if os.path.exists(PENDING_FILE):
            os.remove(PENDING_FILE)
    except OSError:
        pass


# ---------------------------------------------------------------- cleanup
def cleanup_tmp(max_age_hours=24):
    """清理 24 小时前的临时文件。"""
    ensure_dirs()
    limit = time.time() - max_age_hours * 3600
    removed = 0
    for root in (TMP_DIR, CACHE_DIR):
        try:
            for name in os.listdir(root):
                path = os.path.join(root, name)
                if os.path.isfile(path):
                    try:
                        if os.path.getmtime(path) < limit:
                            os.remove(path)
                            removed += 1
                    except OSError:
                        pass
                elif os.path.isdir(path):
                    for sub in os.listdir(path):
                        subpath = os.path.join(path, sub)
                        try:
                            if os.path.isfile(subpath) and os.path.getmtime(subpath) < limit:
                                os.remove(subpath)
                                removed += 1
                        except OSError:
                            pass
        except OSError:
            pass
    return removed
