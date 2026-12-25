# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""B 站 HTTP 封装：Cookie、WBI、重试、节流、长连接复用与常用接口。"""

import hashlib
import hmac
import http.client
import json
import socket
import threading
import time
import urllib.parse
import urllib.request

import xbmc

import const
import store
import util
import wbi

API_ROOT = "https://api.bilibili.com"
PASSPORT_ROOT = "https://passport.bilibili.com"


class ApiError(Exception):
    def __init__(self, code, message="", url=""):
        self.code = code
        self.message = message or ""
        self.url = url
        friendly = const.ERROR_TEXT.get(code) or self.message or ("请求失败 (%s)" % code)
        super(ApiError, self).__init__(friendly)


def _merge_params(params):
    return {k: v for k, v in (params or {}).items() if v is not None}


def _header(headers, name):
    name = name.lower()
    for k, v in headers or []:
        if k.lower() == name:
            return v
    return ""


class _ConnPool(object):
    """按线程复用的 HTTP 长连接池（省去每次请求的 TLS 握手）。"""

    def __init__(self):
        self._local = threading.local()

    def _conns(self):
        conns = getattr(self._local, "conns", None)
        if conns is None:
            conns = {}
            self._local.conns = conns
        return conns

    def close_all(self):
        conns = self._conns()
        for conn in conns.values():
            try:
                conn.close()
            except Exception:
                pass
        conns.clear()

    def fetch(self, method, url, headers, body=None, timeout=15):
        parts = urllib.parse.urlsplit(url)
        scheme = parts.scheme or "https"
        host = parts.hostname
        port = parts.port or (443 if scheme == "https" else 80)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        key = (scheme, host, port)
        conns = self._conns()
        last_err = None
        for _attempt in (0, 1):
            conn = conns.get(key)
            if conn is None:
                cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
                conn = cls(host, port, timeout=timeout)
                conns[key] = conn
            try:
                req_headers = dict(headers)
                req_headers["Connection"] = "keep-alive"
                conn.request(method, path, body=body, headers=req_headers)
                resp = conn.getresponse()
                data = resp.read()
                status = resp.status
                hdrs = resp.getheaders()
                if (resp.getheader("Connection") or "").lower() == "close":
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conns.pop(key, None)
                return status, hdrs, data
            except Exception as e:
                last_err = e
                try:
                    conn.close()
                except Exception:
                    pass
                conns.pop(key, None)
        raise last_err


class Client(object):
    def __init__(self, cookies=None):
        self.cookies = dict(cookies) if cookies is not None else store.load_cookies()
        self.timeout = max(5, store.get_int("timeout", 15))
        self.retries = max(0, min(3, store.get_int("retries", 1)))
        self._mixin = None
        self._mixin_ts = 0.0
        self._nav = None
        self._nav_ts = 0.0
        self._last_req = 0.0
        self._lock = threading.Lock()
        self._basic_done = False
        self._pool = _ConnPool()
        self._mem = {}
        self._mem_lock = threading.Lock()

    # ------------------------------------------------------------ helpers
    def _mem_get(self, key, ttl):
        with self._mem_lock:
            entry = self._mem.get(key)
        if entry and time.time() - entry[0] < ttl:
            return entry[1]
        return None

    def _mem_set(self, key, value):
        with self._mem_lock:
            self._mem[key] = (time.time(), value)

    def cookie_header(self):
        return "; ".join("%s=%s" % (k, v) for k, v in self.cookies.items() if k and v)

    def _headers(self, referer=None, extra=None, with_cookies=True):
        headers = {
            "User-Agent": const.USER_AGENT,
            "Referer": referer or const.REFERER,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Origin": "https://www.bilibili.com",
        }
        if with_cookies:
            cookie = self.cookie_header()
            if cookie:
                headers["Cookie"] = cookie
        if extra:
            headers.update(extra)
        return headers

    def _throttle(self):
        with self._lock:
            wait = 0.15 - (time.time() - self._last_req)
            if wait > 0:
                time.sleep(wait)
            self._last_req = time.time()

    def _http(self, method, url, headers, data=None, timeout=None, _redirects=0):
        timeout = timeout or self.timeout
        status, hdrs, body = self._pool.fetch(method, url, headers, data, timeout)
        if status in (301, 302, 303, 307, 308) and _redirects < 3:
            loc = _header(hdrs, "Location")
            if loc:
                new_url = urllib.parse.urljoin(url, loc)
                new_method = "GET" if status == 303 else method
                new_data = None if status == 303 else data
                return self._http(new_method, new_url, headers, new_data, timeout, _redirects + 1)
        return status, hdrs, body

    def _raw_get_json(self, url, referer=None, timeout=None):
        headers = self._headers(referer=referer)
        status, _hdrs, body = self._http("GET", url, headers, timeout=timeout)
        return json.loads(body.decode("utf-8", "replace"))

    # ------------------------------------------------------------ cookies
    def _ensure_basic_cookies(self):
        if self._basic_done:
            return
        self._basic_done = True
        if self.cookies.get("buvid3"):
            return
        try:
            d = self._raw_get_json(API_ROOT + "/x/frontend/finger/spi", timeout=8)
            data = d.get("data") or {}
            if data.get("b_3"):
                self.cookies["buvid3"] = data["b_3"]
            if data.get("b_4"):
                self.cookies["buvid4"] = data["b_4"]
            if "b_nut" not in self.cookies:
                self.cookies["b_nut"] = str(int(time.time()))
            if self.cookies.get("buvid3"):
                store.save_cookies(self.cookies)
        except Exception as e:
            util.log("finger/spi failed: %s" % e, xbmc.LOGWARNING)

    def fetch_bili_ticket(self):
        """申请 bili_ticket，降低风控概率（best-effort）。"""
        try:
            ts = int(time.time())
            hexsign = hmac.new(b"XgwSnGZ1p", ("ts%d" % ts).encode("utf-8"), hashlib.sha256).hexdigest()
            form = urllib.parse.urlencode({
                "key_id": "ec02",
                "hexsign": hexsign,
                "context[ts]": str(ts),
                "csrf": self.cookies.get("bili_jct", ""),
            }).encode("utf-8")
            headers = self._headers(extra={"Content-Type": "application/x-www-form-urlencoded"})
            url = API_ROOT + "/bapis/bilibili.api.ticket.v1.Ticket/GenWebTicket"
            _status, _hdrs, body = self._http("POST", url, headers, data=form, timeout=8)
            d = json.loads(body.decode("utf-8", "replace"))
            data = d.get("data") or {}
            ticket = data.get("ticket")
            if ticket:
                self.cookies["bili_ticket"] = ticket
                created = int(data.get("created_at") or ts)
                ttl = int(data.get("ttl") or 259200)
                self.cookies["bili_ticket_expires"] = str(created + ttl)
                store.save_cookies(self.cookies)
                return True
        except Exception as e:
            util.log("bili_ticket failed: %s" % e, xbmc.LOGWARNING)
        return False

    # ------------------------------------------------------------ request
    def request(self, url, params=None, signed=False, referer=None, headers=None,
                data=None, timeout=None, allow_codes=(), raw=False, with_cookies=True,
                _attempt=0):
        if url.startswith("/"):
            url = API_ROOT + url
        self._ensure_basic_cookies()
        params = _merge_params(params)
        full_url = url
        if signed:
            mixin = self.ensure_wbi()
            query = wbi.sign(params, mixin)
            full_url = url + ("&" if "?" in url else "?") + query
        elif params:
            full_url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)

        req_headers = self._headers(referer=referer, extra=headers, with_cookies=with_cookies)
        self._throttle()
        method = "POST" if data is not None else "GET"
        try:
            status, hdrs, body = self._http(method, full_url, req_headers, data=data, timeout=timeout)
            if status >= 400:
                payload = {}
                try:
                    payload = json.loads(body.decode("utf-8", "replace"))
                except Exception:
                    pass
                code = payload.get("code") if isinstance(payload, dict) and payload.get("code") else (
                    status if status == 429 else -status)
                message = payload.get("message", "") if isinstance(payload, dict) else ""
                if (code in (-412, -352, -509, 429) or status in (429, 500, 502, 503)) and _attempt < self.retries:
                    time.sleep(1.0 if _attempt == 0 else 3.0)
                    return self.request(url, params, signed, referer, headers, data, timeout,
                                        allow_codes, raw, with_cookies, _attempt + 1)
                raise ApiError(code, message or ("HTTP %s" % status), full_url)
            if raw:
                return body
            try:
                payload = json.loads(body.decode("utf-8", "replace"))
            except Exception:
                raise ApiError(-1, "响应解析失败", full_url)
            if not isinstance(payload, dict):
                raise ApiError(-1, "响应格式异常", full_url)
            code = payload.get("code", 0)
            if code != 0 and code not in allow_codes:
                raise ApiError(code, payload.get("message") or payload.get("msg") or "", full_url)
            return payload
        except ApiError as e:
            if e.code in (-412, -352, -509, 429, 412, 352) and _attempt < self.retries:
                time.sleep(1.0 if _attempt == 0 else 3.0)
                return self.request(url, params, signed, referer, headers, data, timeout,
                                    allow_codes, raw, with_cookies, _attempt + 1)
            raise
        except (socket.timeout, TimeoutError, OSError, http.client.HTTPException) as e:
            if _attempt < self.retries:
                time.sleep(1.0 if _attempt == 0 else 3.0)
                return self.request(url, params, signed, referer, headers, data, timeout,
                                    allow_codes, raw, with_cookies, _attempt + 1)
            raise ApiError(-999, "网络错误：%s" % e, full_url)

    # ------------------------------------------------------------ wbi/nav
    def nav(self, force=False):
        if not force and self._nav is not None and time.time() - self._nav_ts < 60:
            return self._nav
        payload = self.request(API_ROOT + "/x/web-interface/nav", allow_codes=(-101,))
        self._nav = payload
        self._nav_ts = time.time()
        return payload

    def nav_data(self, force=False):
        return self.nav(force=force).get("data") or {}

    def nav_cached(self, max_age=600):
        if self._nav is not None and time.time() - self._nav_ts < max_age:
            return self._nav
        return None

    def is_logged_in(self):
        try:
            payload = self.nav()
            return payload.get("code") == 0 and bool((payload.get("data") or {}).get("isLogin"))
        except Exception:
            return False

    def ensure_wbi(self, force=False):
        if self._mixin and not force and time.time() - self._mixin_ts < 3600:
            return self._mixin
        payload = self.nav(force=True)
        data = payload.get("data") or {}
        wbi_img = data.get("wbi_img") or {}
        img_url = wbi_img.get("img_url") or ""
        sub_url = wbi_img.get("sub_url") or ""
        img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
        if not img_key or not sub_key:
            raise ApiError(-1, "获取 WBI 密钥失败")
        self._mixin = wbi.get_mixin_key(img_key, sub_key)
        self._mixin_ts = time.time()
        return self._mixin

    # ------------------------------------------------------------ endpoints
    def recommend(self, ps=12, fresh_type=3):
        payload = self.request(
            API_ROOT + "/x/web-interface/wbi/index/top/feed/rcmd",
            params={"ps": ps, "fresh_type": fresh_type},
            signed=True,
        )
        return (payload.get("data") or {}).get("item") or []

    def popular(self, pn=1, ps=20):
        payload = self.request(API_ROOT + "/x/web-interface/popular", params={"pn": pn, "ps": ps})
        data = payload.get("data") or {}
        return data.get("list") or [], not bool(data.get("no_more"))

    def ranking(self, rid=0):
        payload = self.request(API_ROOT + "/x/web-interface/ranking/v2", params={"rid": rid, "type": "all"})
        return (payload.get("data") or {}).get("list") or []

    def region_videos(self, rid, pn=1, ps=20):
        payload = self.request(
            API_ROOT + "/x/web-interface/newlist", params={"rid": rid, "pn": pn, "ps": ps}
        )
        data = payload.get("data") or {}
        return data.get("archives") or [], data.get("page") or {}

    def search(self, keyword, page=1, page_size=20):
        payload = self.request(
            API_ROOT + "/x/web-interface/wbi/search/type",
            params={"search_type": "video", "keyword": keyword, "page": page, "page_size": page_size},
            signed=True,
        )
        data = payload.get("data") or {}
        result = data.get("result") or []
        num_pages = util.to_int(data.get("numPages"), 1)
        return result, page < num_pages, util.to_int(data.get("numResults"), 0)

    def suggest(self, term):
        try:
            payload = self.request(
                "https://s.search.bilibili.com/main/suggest",
                params={"term": term},
                referer="https://search.bilibili.com/",
            )
            result = payload.get("result")
            tags = []
            if isinstance(result, dict):
                tags = result.get("tag") or []
            elif isinstance(result, list):
                tags = result
            out = []
            for item in tags:
                if isinstance(item, dict):
                    value = item.get("value") or item.get("term") or ""
                    if value and value not in out:
                        out.append(util.clean_text(value))
                elif isinstance(item, str) and item not in out:
                    out.append(item)
            return out[:10]
        except Exception as e:
            util.log("suggest failed: %s" % e, xbmc.LOGWARNING)
            return []

    def view(self, bvid):
        key = "view:" + str(bvid)
        cached = self._mem_get(key, 300)
        if cached is not None:
            return cached
        payload = self.request(API_ROOT + "/x/web-interface/view", params={"bvid": bvid})
        data = payload.get("data") or {}
        if data:
            self._mem_set(key, data)
        return data

    def pagelist(self, bvid):
        payload = self.request(API_ROOT + "/x/player/pagelist", params={"bvid": bvid})
        return payload.get("data") or []

    def related(self, bvid):
        key = "related:" + str(bvid)
        cached = self._mem_get(key, 120)
        if cached is not None:
            return cached
        payload = self.request(API_ROOT + "/x/web-interface/archive/related", params={"bvid": bvid})
        data = payload.get("data") or []
        if data:
            self._mem_set(key, data)
        return data

    def playurl(self, bvid, cid, qn=127, fnval=4048):
        payload = self.request(
            API_ROOT + "/x/player/playurl",
            params={"bvid": bvid, "cid": cid, "qn": qn, "fnval": fnval, "fourk": 1},
        )
        return payload.get("data") or {}

    def playurl_mp4(self, bvid, cid, qn=64):
        payload = self.request(
            API_ROOT + "/x/player/playurl",
            params={"bvid": bvid, "cid": cid, "qn": qn, "fnval": 1, "platform": "html5", "high_quality": 1},
        )
        return payload.get("data") or {}

    def pgc_playurl(self, ep_id, qn=127, fnval=4048):
        payload = self.request(
            API_ROOT + "/pgc/player/web/playurl",
            params={"ep_id": ep_id, "qn": qn, "fnval": fnval, "fourk": 1},
        )
        return payload.get("result") or {}

    def pgc_playurl_mp4(self, ep_id, qn=64):
        payload = self.request(
            API_ROOT + "/pgc/player/web/playurl",
            params={"ep_id": ep_id, "qn": qn, "fnval": 1},
        )
        return payload.get("result") or {}

    def player_v2(self, bvid, cid):
        payload = self.request(
            API_ROOT + "/x/player/wbi/v2",
            params={"bvid": bvid, "cid": cid},
            signed=True,
        )
        return payload.get("data") or {}

    def danmaku_xml(self, cid):
        return self.request(
            API_ROOT + "/x/v1/dm/list.so", params={"oid": cid}, raw=True
        )

    def space_arc(self, mid, pn=1, ps=30, order="pubdate"):
        referer = const.SPACE_REFERER + "%s/" % mid
        payload = self.request(
            API_ROOT + "/x/space/wbi/arc/search",
            params={
                "mid": mid, "pn": pn, "ps": ps, "order": order,
                "platform": "web", "web_location": 1550101,
            },
            signed=True,
            referer=referer,
        )
        data = payload.get("data") or {}
        vlist = ((data.get("list") or {}).get("vlist")) or []
        return vlist, data.get("page") or {}

    def space_dynamic_videos(self, mid, offset=""):
        """用户空间动态里的投稿视频（DYNAMIC_TYPE_AV），用于补全最新动态视频。"""
        referer = const.SPACE_REFERER + "%s/dynamic" % mid
        payload = self.request(
            API_ROOT + "/x/polymer/web-dynamic/v1/feed/space",
            params={"host_mid": mid, "offset": offset or "", "timezone_offset": -480,
                    "platform": "web", "features": "itemOpusStyle"},
            referer=referer,
        )
        data = payload.get("data") or {}
        items = data.get("items") or []
        videos = []
        for it in items:
            if it.get("type") != "DYNAMIC_TYPE_AV":
                continue
            modules = it.get("modules") or {}
            author = modules.get("module_author") or {}
            dyn = modules.get("module_dynamic") or {}
            arch = ((dyn.get("major") or {}).get("archive")) or {}
            bvid = arch.get("bvid") or ""
            if not bvid:
                continue
            videos.append({
                "bvid": bvid,
                "title": arch.get("title") or "",
                "pic": arch.get("cover") or "",
                "duration": arch.get("duration_text") or 0,
                "desc": arch.get("desc") or "",
                "created": util.to_int(author.get("pub_ts"), 0),
                "owner": {"name": author.get("name") or "", "mid": util.to_int(author.get("mid"), 0)},
            })
        return videos, str(data.get("offset") or ""), bool(data.get("has_more"))

    def user_card(self, mid):
        payload = self.request(API_ROOT + "/x/web-interface/card", params={"mid": mid})
        return (payload.get("data") or {}).get("card") or {}

    def user_relation_stat(self, mid):
        payload = self.request(API_ROOT + "/x/relation/stat", params={"vmid": mid})
        return payload.get("data") or {}

    def user_upstat(self, mid):
        referer = const.SPACE_REFERER + "%s/" % mid
        payload = self.request(API_ROOT + "/x/space/upstat", params={"mid": mid}, referer=referer)
        return payload.get("data") or {}

    def search_user(self, keyword, page=1, page_size=10):
        payload = self.request(
            API_ROOT + "/x/web-interface/wbi/search/type",
            params={"search_type": "bili_user", "keyword": keyword, "page": page, "page_size": page_size},
            signed=True,
        )
        data = payload.get("data") or {}
        return data.get("result") or []

    def search_live_room(self, keyword, page=1, page_size=20):
        payload = self.request(
            API_ROOT + "/x/web-interface/wbi/search/type",
            params={"search_type": "live_room", "keyword": keyword, "page": page, "page_size": page_size},
            signed=True,
        )
        data = payload.get("data") or {}
        result = data.get("result") or []
        num_pages = util.to_int(data.get("numPages"), 1)
        num = util.to_int(data.get("numResults"), 0)
        return result, page < num_pages, num

    def fav_folders(self, mid):
        payload = self.request(
            API_ROOT + "/x/v3/fav/folder/created/list-all", params={"up_mid": mid}
        )
        return (payload.get("data") or {}).get("list") or []

    def fav_resources(self, media_id, pn=1, ps=20):
        payload = self.request(
            API_ROOT + "/x/v3/fav/resource/list",
            params={"media_id": media_id, "pn": pn, "ps": ps, "platform": "web"},
        )
        data = payload.get("data") or {}
        return data.get("medias") or [], bool(data.get("has_more")), data.get("info") or {}

    def history(self, pn=1, ps=20):
        payload = self.request(API_ROOT + "/x/v2/history", params={"pn": pn, "ps": ps})
        data = payload.get("data") or []
        if isinstance(data, dict):
            items = data.get("list") or []
            cursor = data.get("cursor") or {}
        elif isinstance(data, list):
            items = data
            cursor = {}
        else:
            items, cursor = [], {}
        return items, cursor

    def toview(self, mid=None, pn=1, ps=20):
        # 实测 /x/v2/history/toview 可用（data.list + data.count，含 bvid/cid/pic/owner/stat/progress）；
        # 旧方案里的 /x/v2/medialist/resource/list 在 ps=50 时返回空列表。
        # 不能只用 len(items) >= ps 判断是否还有下一页：部分页因失效条目会返回 19 条甚至更少，
        # 会被误判为「已经到底了」；以 data.count 为准（pn*ps < count 表示还有更多）。
        payload = self.request(API_ROOT + "/x/v2/history/toview", params={"pn": pn, "ps": ps})
        data = payload.get("data") or {}
        items = data.get("list") or []
        count = util.to_int(data.get("count"), 0)
        if not items:
            has_more = False
        elif count > 0:
            has_more = pn * ps < count
        else:
            has_more = len(items) >= ps
        return items, has_more

    def follow_list(self, mid, pn=1, ps=20):
        # 实测 /pgc/web/follow/list 返回 -400；/x/space/bangumi/follow/list 可用（需登录）
        referer = const.SPACE_REFERER + "%s/" % mid
        payload = self.request(
            API_ROOT + "/x/space/bangumi/follow/list",
            params={"vmid": mid, "type": 1, "follow_status": 0, "pn": pn, "ps": ps},
            referer=referer,
        )
        data = payload.get("data") or {}
        items = data.get("list") or []
        total = util.to_int(data.get("total"), 0)
        has_more = (pn * ps < total) if total else (len(items) >= ps)
        return items, has_more

    def timeline(self):
        payload = self.request(API_ROOT + "/pgc/web/timeline", params={"types": 1, "before": 1, "after": 1})
        return payload.get("result") or []

    def season(self, season_id=None, ep_id=None):
        key = "season:%s:%s" % (season_id or "", ep_id or "")
        cached = self._mem_get(key, 300)
        if cached is not None:
            return cached
        params = {}
        if season_id:
            params["season_id"] = season_id
        if ep_id:
            params["ep_id"] = ep_id
        payload = self.request(API_ROOT + "/pgc/view/web/season", params=params)
        result = payload.get("result") or {}
        if result:
            self._mem_set(key, result)
        return result

    # ------------------------------------------------------------ live
    def live_recommend(self):
        key = "live_rec"
        cached = self._mem_get(key, 120)
        if cached is not None:
            return cached
        payload = self.request(
            "https://api.live.bilibili.com/xlive/web-interface/v1/webMain/getList",
            params={"platform": "web"},
            referer="https://live.bilibili.com/",
        )
        data = payload.get("data") or {}
        rooms = data.get("recommend_room_list") or []
        if rooms:
            self._mem_set(key, rooms)
        return rooms

    def live_areas(self):
        key = "live_areas"
        cached = self._mem_get(key, 3600)
        if cached is not None:
            return cached
        payload = self.request(
            "https://api.live.bilibili.com/room/v1/area/getList",
            params={"need_web_subset": 1},
            referer="https://live.bilibili.com/",
        )
        areas = payload.get("data") or []
        if areas:
            self._mem_set(key, areas)
        return areas

    def live_area_rooms(self, parent_id, area_id=0, page=1, ps=30):
        payload = self.request(
            "https://api.live.bilibili.com/room/v3/area/getRoomList",
            # sort_type=online 必带：实测不带时 网游/英雄联盟 等分区返回空列表
            params={"platform": "web", "parent_area_id": parent_id, "area_id": area_id,
                    "page": page, "page_size": ps, "sort_type": "online"},
            referer="https://live.bilibili.com/",
        )
        data = payload.get("data") or {}
        return data.get("list") or [], util.to_int(data.get("count"), 0)

    def live_following(self, page=1, ps=20):
        # 实测 page_size 最大 20：传 30 时服务端按 10 条/页返回并忽略 page 参数（会一直重复第一页）
        payload = self.request(
            "https://api.live.bilibili.com/xlive/web-ucenter/user/following",
            params={"page": page, "page_size": min(20, max(1, util.to_int(ps, 20)))},
            referer="https://live.bilibili.com/",
        )
        data = payload.get("data") or {}
        return data.get("list") or [], util.to_int(data.get("totalPage"), 1)

    def live_playinfo(self, room_id, qn=10000):
        payload = self.request(
            "https://api.live.bilibili.com/xlive/web-room/v2/index/getRoomPlayInfo",
            params={"room_id": room_id, "protocol": "0,1", "format": "0,1,2", "codec": "0,1",
                    "qn": qn, "platform": "web", "ptype": 8, "dolby": 5, "panorama": 1},
            referer="https://live.bilibili.com/",
        )
        return payload.get("data") or {}

    # ------------------------------------------------------------ watch history heartbeat
    def report_heartbeat(self, bvid, cid, aid=None, played_time=0):
        """上报观看进度（B 站 web 播放器同款接口，用于同步历史/进度）。失败静默。"""
        csrf = self.cookies.get("bili_jct")
        if not csrf or not bvid or not cid:
            return False
        played = int(max(0, util.to_int(played_time, 0)))
        data = {
            "bvid": bvid,
            "cid": cid,
            "played_time": played,
            "real_played_time": played,
            "csrf": csrf,
        }
        if aid:
            data["aid"] = aid
        try:
            form = urllib.parse.urlencode(data).encode("utf-8")
            payload = self.request(
                API_ROOT + "/x/click-interface/web/heartbeat",
                data=form,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            return payload.get("code") == 0
        except Exception as e:
            util.log("heartbeat failed: %s" % e, xbmc.LOGWARNING)
            return False


_default_client = None


def get_client():
    """进程内共享 Client；登录态变化后调用 reset_client()。"""
    global _default_client
    if _default_client is None:
        _default_client = Client()
    return _default_client


def reset_client():
    global _default_client
    if _default_client is not None:
        try:
            _default_client._pool.close_all()
        except Exception:
            pass
    _default_client = None
