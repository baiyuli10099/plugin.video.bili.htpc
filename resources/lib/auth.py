# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""登录：扫码（主路径）、手动粘贴 Cookie（兜底）、refresh_token 刷新。"""

import http.cookies
import json
import time
import urllib.parse
import urllib.request

import xbmc

import api
import const
import store
import util


def login_qr_generate(client=None):
    client = client or api.get_client()
    payload = client.request(const.PASSPORT_ROOT + "/x/passport-login/web/qrcode/generate")
    data = payload.get("data") or {}
    return data.get("url", ""), data.get("qrcode_key", "")


def login_qr_poll(qrcode_key, timeout=15):
    """轮询扫码状态。返回 (status, data, cookies)。

    status: 0 成功 / 86101 未扫码 / 86090 已扫码待确认 / 86038 已失效
    """
    url = const.PASSPORT_ROOT + "/x/passport-login/web/qrcode/poll?" + urllib.parse.urlencode(
        {"qrcode_key": qrcode_key}
    )
    headers = {
        "User-Agent": const.USER_AGENT,
        "Referer": const.REFERER,
        "Accept": "*/*",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        set_cookies = resp.headers.get_all("Set-Cookie") or []
    payload = json.loads(body.decode("utf-8", "replace"))
    code = payload.get("code", 0)
    data = payload.get("data") or {}
    if code != 0:
        return -1, data, {}
    status = util.to_int(data.get("code"), -1)
    cookies = {}
    if status == 0:
        for header in set_cookies:
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(header)
            except Exception:
                continue
            for name, morsel in jar.items():
                cookies[name] = morsel.value
    return status, data, cookies


def parse_cookie_string(text):
    text = (text or "").strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return {str(k): str(v) for k, v in obj.items() if k and v}
    except Exception:
        pass
    out = {}
    for part in text.replace("\r", "").replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"')
        if key and value:
            out[key] = value
    return out


def validate_cookies(cookies):
    """用 nav 接口校验 Cookie。返回 (ok, message, nav_data)。"""
    try:
        client = api.Client(cookies=cookies)
        payload = client.nav(force=True)
        data = payload.get("data") or {}
        if payload.get("code") == 0 and data.get("isLogin"):
            return True, "", data
    except api.ApiError as e:
        return False, str(e), {}
    except Exception as e:
        return False, "校验失败：%s" % e, {}
    return False, "Cookie 无效或已过期", {}


def save_login(cookies, refresh_token=None):
    data = dict(cookies)
    if refresh_token:
        data["refresh_token"] = refresh_token
    data["saved_at"] = str(int(time.time()))
    store.save_cookies(data)
    api.reset_client()
    return data


def login_with_cookie_string(text):
    cookies = parse_cookie_string(text)
    if not cookies:
        return False, "没有解析到有效的 Cookie"
    ok, msg, data = validate_cookies(cookies)
    if not ok:
        return False, msg
    save_login(cookies)
    return True, (data.get("uname") or "已登录")


def try_login_from_setting():
    text = store.get_setting("account_cookie", "")
    if not text:
        return False, ""
    ok, msg = login_with_cookie_string(text)
    if ok:
        store.set_setting("account_cookie", "")
    return ok, msg


def logout():
    """退出登录：先调用 B 站 passport/login/exit/v2 做服务端注销（需 bili_jct 作 biliCSRF），再清本地 Cookie。"""
    cookies = store.load_cookies()
    csrf = cookies.get("bili_jct")
    if csrf:
        try:
            form = urllib.parse.urlencode({"biliCSRF": csrf}).encode("utf-8")
            cookie = "; ".join("%s=%s" % (k, v) for k, v in cookies.items() if k and v)
            req = urllib.request.Request(
                const.PASSPORT_ROOT + "/login/exit/v2",
                data=form,
                headers={
                    "User-Agent": const.USER_AGENT,
                    "Referer": "https://www.bilibili.com/",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": cookie,
                },
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = resp.read()
            util.log("server logout: %s" % body[:80])
        except Exception as e:
            util.log("server logout failed: %s" % e, xbmc.LOGWARNING)
    store.clear_cookies()
    store.set_setting("account_cookie", "")
    api.reset_client()


def refresh_cookie():
    """尝试用 refresh_token 刷新登录态（best-effort）。"""
    cookies = store.load_cookies()
    rt = cookies.get("refresh_token")
    if not rt:
        return False
    url = const.PASSPORT_ROOT + "/x/passport-login/web/confirm/refresh?" + urllib.parse.urlencode(
        {"csrf": cookies.get("bili_jct", ""), "refresh_token": rt}
    )
    cookie = "; ".join("%s=%s" % (k, v) for k, v in cookies.items() if k and v)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": const.USER_AGENT, "Referer": const.REFERER, "Cookie": cookie},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read()
            set_cookies = resp.headers.get_all("Set-Cookie") or []
        payload = json.loads(body.decode("utf-8", "replace"))
        if payload.get("code") != 0:
            return False
        data = payload.get("data") or {}
        new_cookies = dict(cookies)
        for header in set_cookies:
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(header)
            except Exception:
                continue
            for name, morsel in jar.items():
                new_cookies[name] = morsel.value
        if data.get("refresh_token"):
            new_cookies["refresh_token"] = data["refresh_token"]
        store.save_cookies(new_cookies)
        api.reset_client()
        return True
    except Exception as e:
        util.log("refresh cookie failed: %s" % e, xbmc.LOGWARNING)
        return False
