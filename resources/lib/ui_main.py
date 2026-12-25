# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""主窗口：推荐 / 热门 / 分区 / 搜索 / 我的，双布局（电视 / 桌面）共用同一份逻辑。

列表采用无限下滑：首屏加载「整屏 + 预加载一行」，焦点每进入最后一行就再加载一行。
"""

import json
import threading
import time

import xbmc
import xbmcgui

import api
import auth
import const
import inputmode
import player
import store
import ui_common
import ui_detail
import ui_login
import ui_user
import util

ACTION_PREVIOUS_MENU = getattr(xbmcgui, "ACTION_PREVIOUS_MENU", 10)
ACTION_NAV_BACK = getattr(xbmcgui, "ACTION_NAV_BACK", 92)
ACTION_CONTEXT_MENU = getattr(xbmcgui, "ACTION_CONTEXT_MENU", 117)
ACTION_MOUSE_RIGHT_CLICK = getattr(xbmcgui, "ACTION_MOUSE_RIGHT_CLICK", 101)

SECTIONS = [
    ("rec", "推荐"),
    ("hot", "热门"),
    ("region", "分区"),
    ("live", "直播"),
    ("search", "搜索"),
    ("me", "我的"),
]
NAV_IDS = {101: "rec", 102: "hot", 103: "region", 104: "live", 105: "search", 106: "me"}
INFINITE_TYPES = {"rec", "hot", "region", "search", "fav", "history", "toview", "follow", "up", "live_list"}


class MainWindow(xbmcgui.WindowXML):
    def __init__(self, *args, **kwargs):
        self.mode = kwargs.pop("mode", "desktop")
        super(MainWindow, self).__init__(*args, **kwargs)
        self.inited = False
        self.section = "rec"
        self.view = None
        self.back_stack = []
        self.tracker = inputmode.ModeTracker(self.mode)
        self.switch_to = None
        self.cols = 6
        self.rows_visible = 3 if self.mode == "tv" else 4
        self.preload_rows = 1
        self._loading_more = False
        self._section_cache = {}

    # ------------------------------------------------------------ init
    def onInit(self):
        if self.inited:
            return
        self.inited = True
        self._highlight_nav()
        self._switch_section("rec")
        threading.Thread(target=self._refresh_status, name="BiliStatus", daemon=True).start()

    def _set_label(self, control_id, text):
        try:
            self.getControl(control_id).setLabel(text)
        except Exception:
            pass

    def _refresh_status(self):
        logged = False
        uname = ""
        try:
            client = api.get_client()
            payload = client.nav_cached(600)
            if payload is None:
                payload = client.nav()
            data = payload.get("data") or {}
            logged = bool(data.get("isLogin")) and payload.get("code") == 0
            uname = data.get("uname") or ""
        except Exception:
            pass
        self._set_label(120, uname if logged else "未登录")

    def _highlight_nav(self):
        active_id = None
        names = dict(SECTIONS)
        for cid, sec in NAV_IDS.items():
            try:
                btn = self.getControl(cid)
                name = names.get(sec, sec)
                btn.setLabel(("● " + name) if sec == self.section else name, "font27")
                if sec == self.section:
                    active_id = cid
            except Exception:
                pass
        if self.mode == "tv" and active_id:
            try:
                self.getControl(200).controlUp(self.getControl(active_id))
            except Exception:
                pass
        self._update_search_hint()

    def _update_search_hint(self):
        """顶部搜索框在「直播」栏目下只搜索直播间，其余栏目搜索视频。"""
        if self.section == "live":
            text = "搜索直播间…" if self.mode == "desktop" else "搜索直播"
        else:
            text = "搜索…" if self.mode == "desktop" else "搜索"
        self._set_label(110, text)

    def _top_search(self):
        if self.section == "live":
            self._live_search_input()
        else:
            self._search_input()

    # ------------------------------------------------------------ events
    def onAction(self, action):
        try:
            aid = action.getId()
            code = action.getButtonCode()
        except Exception:
            return
        switched = self.tracker.feed(aid, code)
        if switched and inputmode.is_auto():
            util.log("input mode switch: %s -> %s" % (self.mode, switched))
            inputmode.set_detected(switched)
            self.switch_to = switched
            self.close()
            return
        # Kodi 21 按 Esc 会把全屏视频切回 GUI 继续后台播放；此时返回/停止键直接停止播放
        if ui_common.player_active() and (
            aid in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU, 13) or ui_common.is_key(code, "x")
        ):
            ui_common.stop_playback()
            return
        if aid in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU):
            self._on_back()
        elif aid in (ACTION_CONTEXT_MENU, ACTION_MOUSE_RIGHT_CLICK):
            self._context_menu()
        elif self.mode == "desktop":
            self._handle_key(aid, code)
        try:
            self._maybe_load_more()
        except Exception as e:
            util.log("maybe_load_more error: %s" % e, xbmc.LOGWARNING)

    def onClick(self, controlId):
        if controlId == 200:
            self._on_item_click()
        elif controlId in NAV_IDS:
            self._switch_section(NAV_IDS[controlId])
        elif controlId == 110:
            self._top_search()

    # ------------------------------------------------------------ navigation
    def _switch_section(self, section, force=False):
        if section not in dict(SECTIONS):
            return
        self.section = section
        self.back_stack = []
        self._highlight_nav()
        if section in ("rec", "hot"):
            cached = self._section_cache.get(section)
            if cached and not force and time.time() - cached[0] < 300:
                self.view = cached[1]
                self._render()
                return
            if section == "rec":
                self.view = {"type": "rec", "items": [], "page": 0, "has_more": True,
                             "title": "推荐", "sub": ""}
            else:
                self.view = {"type": "hot", "items": [], "page": 0, "has_more": True,
                             "title": "热门", "sub": ""}
            self._fill_initial()
            self._cache_current()
        elif section == "region":
            self._load_regions()
        elif section == "live":
            self._load_live_home()
        elif section == "search":
            self._load_search_home()
        elif section == "me":
            self._load_me()

    def _cache_current(self):
        if self.section in ("rec", "hot") and self.view is not None:
            self._section_cache[self.section] = (time.time(), self.view)

    def _push_view(self):
        if self.view is not None:
            self.back_stack.append(self.view)

    def _on_back(self):
        if self.back_stack:
            self.view = self.back_stack.pop()
            self._render()
            return
        if self.section != "rec":
            self._switch_section("rec")
            return
        self.close()

    def _refresh_current(self):
        view = self.view or {}
        vtype = view.get("type")
        if vtype in ("rec", "hot"):
            self._switch_section(self.section, force=True)
        elif vtype == "regions":
            self._load_regions()
        elif vtype == "region":
            view["items"] = []
            view["page"] = 0
            view["has_more"] = True
            self._fill_initial()
        elif vtype in ("search_home",):
            self._load_search_home()
        elif vtype == "search":
            self._do_search(view.get("keyword") or "")
        elif vtype == "me":
            self._load_me()
        elif vtype in ("fav_folders",):
            self._open_view("fav_folders", push=False)
        elif vtype in ("fav", "history", "toview", "follow", "up"):
            view["items"] = []
            view["page"] = 0
            view["has_more"] = True
            self._fill_initial()
        elif vtype == "live_home":
            self._load_live_home()
        elif vtype == "live_areas":
            self._open_live_areas(push=False)
        elif vtype == "live_subareas":
            self._open_live_sub(view.get("pid") or 0, view.get("name") or "", push=False)
        elif vtype == "live_list":
            view["items"] = []
            view["page"] = 0
            view["has_more"] = True
            self._fill_initial()
        else:
            self._switch_section(self.section)

    def _toggle_mode(self):
        new_mode = "desktop" if self.mode == "tv" else "tv"
        # 手动切换 = 固定模式（写进设置），不再被输入自适应自动切回去；可在 设置→界面 改回自动
        store.set_setting("ui_mode", 1 if new_mode == "tv" else 2)
        util.notify("已切换为%s（已固定；可在 设置→界面 改回自动）" % inputmode.mode_label(new_mode))
        self.switch_to = new_mode
        # 不能从 Dialog.select 回调里同步 close：等对话框完全关闭后再关窗
        threading.Timer(0.35, self._deferred_close).start()

    def _deferred_close(self):
        try:
            self.close()
        except Exception:
            pass

    # ------------------------------------------------------------ sections
    def _load_regions(self):
        items = [{"kind": "region", "rid": rid, "label": name} for rid, name in const.REGIONS]
        self.view = {"type": "regions", "items": items, "has_more": False,
                     "title": "分区", "sub": "选择分区进入"}
        self._render()

    def _load_search_home(self):
        items = [{"kind": "action", "label": "输入搜索词…", "label2": "打开虚拟键盘",
                  "action": "search_input"}]
        for term in store.get_search_history():
            items.append({"kind": "action", "label": term, "label2": "搜索历史",
                          "action": "search:" + term})
        if len(items) > 1:
            items.append({"kind": "action", "label": "清空搜索历史", "label2": "",
                          "action": "clear_search_history"})
        self.view = {"type": "search_home", "items": items, "has_more": False,
                     "title": "搜索", "sub": "输入关键词，或选择历史搜索"}
        self._render()

    def _load_me(self):
        data = {}
        try:
            data = api.get_client().nav_data()
        except Exception as e:
            util.log("nav failed in _load_me: %s" % e, xbmc.LOGWARNING)
        if data.get("isLogin"):
            uname = data.get("uname") or ""
            mid = data.get("mid") or ""
            items = [
                {"kind": "info", "label": "已登录：%s" % uname, "label2": "UID %s" % mid},
                {"kind": "action", "label": "我的收藏夹", "label2": "查看收藏夹", "action": "view:fav"},
                {"kind": "action", "label": "观看历史", "label2": "最近观看", "action": "view:history"},
                {"kind": "action", "label": "稍后再看", "label2": "待看列表", "action": "view:toview"},
                {"kind": "action", "label": "我的追番", "label2": "追番列表", "action": "view:follow"},
                {"kind": "action", "label": "退出登录", "label2": "清除本地 Cookie", "action": "logout"},
            ]
        else:
            items = [
                {"kind": "info", "label": "未登录（未登录最高 720P）",
                 "label2": "登录后可用 1080P+ 与个人数据"},
                {"kind": "action", "label": "扫码登录", "label2": "用哔哩哔哩 App 扫码",
                 "action": "login_qr"},
                {"kind": "action", "label": "粘贴 Cookie 登录", "label2": "手动粘贴 SESSDATA 等",
                 "action": "login_cookie"},
            ]
        self.view = {"type": "me", "items": items, "has_more": False, "title": "我的", "sub": ""}
        self._render()

    def _load_live_home(self):
        items = [
            {"kind": "action", "label": "推荐直播", "label2": "正在直播的热门房间",
             "action": "live_recommend"},
            {"kind": "action", "label": "关注直播", "label2": "已关注的主播（需登录）",
             "action": "live_follow"},
            {"kind": "action", "label": "直播分区", "label2": "按分区浏览直播间",
             "action": "live_areas"},
        ]
        self.view = {"type": "live_home", "items": items, "has_more": False,
                     "title": "直播", "sub": "选择入口"}
        self._render()

    def _open_live_view(self, source, title, parent_id=0, area_id=0):
        self._push_view()
        view = {
            "type": "live_list", "source": source, "items": [], "page": 0,
            "has_more": True, "title": title, "sub": "",
            "parent_id": parent_id, "area_id": area_id,
        }
        self.view = view
        self._fill_initial()

    def _open_live_areas(self, push=True):
        if push:
            self._push_view()
        try:
            areas = api.get_client().live_areas()
        except Exception as e:
            util.log("live_areas failed: %s" % e, xbmc.LOGWARNING)
            areas = []
        items = []
        if areas:
            for a in areas:
                pid = util.to_int(a.get("id"), 0)
                name = util.clean_text(a.get("name") or "")
                children = a.get("list") or []
                if pid and name:
                    items.append({"kind": "action", "label": name,
                                  "label2": "%d 个子分区" % len(children),
                                  "action": "live_sub:%d:%s" % (pid, name)})
        else:
            for pid, name in const.LIVE_PARENT_AREAS:
                items.append({"kind": "action", "label": name, "label2": "直播分区",
                              "action": "live_sub:%d:%s" % (pid, name)})
        self.view = {"type": "live_areas", "items": items, "has_more": False,
                     "title": "直播分区", "sub": "%d 个分区" % len(items)}
        self._render()

    def _open_live_sub(self, pid, name, push=True):
        if push:
            self._push_view()
        pid = util.to_int(pid, 0)
        children = []
        try:
            for a in api.get_client().live_areas():
                if util.to_int(a.get("id"), 0) == pid:
                    children = a.get("list") or []
                    break
        except Exception as e:
            util.log("live_areas failed: %s" % e, xbmc.LOGWARNING)
        items = [{"kind": "action", "label": "全部", "label2": name,
                  "action": "live_rooms:%d:0:%s" % (pid, name)}]
        for c in children:
            cid = util.to_int(c.get("id"), 0)
            cname = util.clean_text(c.get("name") or "")
            if cid and cname:
                items.append({"kind": "action", "label": cname, "label2": "直播间",
                              "action": "live_rooms:%d:%d:%s" % (pid, cid, cname)})
        self.view = {"type": "live_subareas", "pid": pid, "name": name, "items": items,
                     "has_more": False, "title": "直播 · %s" % name,
                     "sub": "%d 个子分区" % len(children)}
        self._render()

    def _do_search(self, keyword):
        keyword = (keyword or "").strip()
        if not keyword:
            return
        store.add_search_history(keyword)
        client = api.get_client()
        items = []
        # 搜索第一个结果：精确匹配的用户主页入口（关键词与 UP 主昵称完全一致时）
        try:
            users = client.search_user(keyword)
        except Exception as e:
            util.log("search_user failed: %s" % e, xbmc.LOGWARNING)
            users = []
        kw_norm = keyword.strip().lower()
        for u in users:
            uname = util.clean_text(u.get("uname") or "")
            mid = util.to_int(u.get("mid"), 0)
            if uname and mid and uname.strip().lower() == kw_norm:
                face = util.https_url(u.get("upic") or "")
                items.append({
                    "kind": "action",
                    "label": "用户：%s" % uname,
                    "label2": "进入主页 · 粉丝 %s · 投稿 %s" % (
                        util.format_count(u.get("fans")), util.format_count(u.get("videos"))),
                    "action": "user:%d:%s" % (mid, uname),
                    "data": {"mid": mid, "name": uname, "face": face},
                })
                break
        self.view = {
            "type": "search", "keyword": keyword, "items": items, "page": 0,
            "has_more": True, "total": 0,
            "title": "搜索：%s" % keyword, "sub": "",
        }
        self._fill_initial()

    def _search_input(self):
        text = xbmcgui.Dialog().input("搜索哔哩哔哩")
        if text and text.strip():
            self._do_search(text.strip())

    def _live_search_input(self):
        text = xbmcgui.Dialog().input("搜索直播间")
        if text and text.strip():
            self._do_live_search(text.strip())

    def _do_live_search(self, keyword):
        keyword = (keyword or "").strip()
        if not keyword:
            return
        store.add_search_history(keyword)
        self._push_view()
        self.view = {
            "type": "live_list", "source": "search", "keyword": keyword,
            "items": [], "page": 0, "has_more": True,
            "title": "直播搜索：%s" % keyword, "sub": "",
        }
        self._fill_initial()

    # ------------------------------------------------------------ views
    def _open_view(self, kind, push=True, **params):
        if push:
            self._push_view()
        client = api.get_client()
        if kind == "fav_folders":
            data = client.nav_data()
            mid = data.get("mid")
            if not mid:
                if push:
                    self.back_stack.pop()
                util.notify("请先登录", error=True)
                return
            try:
                folders = client.fav_folders(mid)
            except api.ApiError as e:
                if push:
                    self.back_stack.pop()
                util.notify("获取收藏夹失败：%s" % e, error=True)
                return
            items = []
            for folder in folders:
                title = util.clean_text(folder.get("title") or "未命名收藏夹")
                items.append({
                    "kind": "action", "label": title,
                    "label2": "%d 个视频" % util.to_int(folder.get("media_count"), 0),
                    "action": "fav:%s" % folder.get("id"),
                    "data": {"title": title},
                })
            self.view = {"type": "fav_folders", "items": items, "has_more": False,
                         "title": "我的收藏夹", "sub": "%d 个收藏夹" % len(items)}
            self._render()
        elif kind == "fav":
            self.view = {"type": "fav", "media_id": params.get("media_id"), "items": [],
                         "page": 0, "has_more": True,
                         "title": "收藏夹 · %s" % (params.get("title") or ""), "sub": ""}
            self._fill_initial()
        elif kind == "history":
            self.view = {"type": "history", "items": [], "page": 0,
                         "has_more": True, "title": "观看历史", "sub": ""}
            self._fill_initial()
        elif kind == "toview":
            self.view = {"type": "toview", "items": [], "has_more": True,
                         "title": "稍后再看", "sub": ""}
            self._fill_initial()
        elif kind == "follow":
            self.view = {"type": "follow", "items": [], "page": 0, "has_more": True,
                         "title": "我的追番", "sub": ""}
            self._fill_initial()

    def _target_count(self):
        return self.cols * (self.rows_visible + self.preload_rows)

    def _count_loaded(self, view):
        items = view.get("items") or []
        if view.get("type") == "search":
            return len([x for x in items if x.get("kind") == "video"])
        return len(items)

    def _fill_initial(self):
        view = self.view
        if not view:
            return
        target = self._target_count()
        attempts = 0
        while self._count_loaded(view) < target and view.get("has_more") and attempts < 6:
            attempts += 1
            before = len(view.get("items") or [])
            ok = self._fetch_batch(view, initial=True)
            if not ok:
                break
            if len(view.get("items") or []) == before and not view.get("has_more"):
                break
        self._render()

    def _fetch_batch(self, view, initial=False):
        """拉取一批（一页 / 一行）数据并追加到 view['items']。成功返回 True。"""
        vtype = view.get("type")
        client = api.get_client()
        ps_setting = max(20, store.get_int("page_size", 20))
        try:
            if vtype == "rec":
                if initial:
                    needed = self._target_count() - len(view.get("items") or [])
                    ps = min(30, max(12, needed))
                else:
                    ps = self.cols
                raw = client.recommend(ps=ps)
                norm = [ui_common.video_from_archive(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid")])
                view["page"] = view.get("page", 0) + 1
                view["has_more"] = True
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "hot":
                pn = view.get("page", 0) + 1
                ps = 30 if initial else self.cols
                raw, has_more = client.popular(pn, ps)
                norm = [ui_common.video_from_archive(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid")])
                view["page"] = pn
                view["has_more"] = has_more
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "region":
                pn = view.get("page", 0) + 1
                ps = 30 if initial else self.cols
                raw, _pageinfo = client.region_videos(view.get("rid"), pn, ps)
                norm = [ui_common.video_from_archive(x) for x in raw]
                norm = [x for x in norm if x.get("bvid")]
                tfilter = view.get("tname_filter") or ""
                if tfilter:
                    norm = [x for x in norm if (x.get("tname") or "") == tfilter]
                view["items"].extend(norm)
                view["page"] = pn
                view["has_more"] = len(raw) >= ps
                view["sub"] = "已加载 %d 条%s" % (
                    len(view["items"]), (" · 筛选：" + tfilter) if tfilter else "")
            elif vtype == "search":
                pn = view.get("page", 0) + 1
                raw, has_more, num = client.search(view.get("keyword"), pn, 30)
                norm = [ui_common.video_from_archive(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid")])
                view["page"] = pn
                view["has_more"] = has_more
                view["total"] = num
                view["sub"] = "已加载 %d 条 · 共约 %s 条" % (
                    self._count_loaded(view), util.format_count(num))
            elif vtype == "fav":
                pn = view.get("page", 0) + 1
                raw, has_more, _info = client.fav_resources(view.get("media_id"), pn, ps_setting)
                norm = [ui_common.video_from_archive(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid")])
                view["page"] = pn
                view["has_more"] = has_more
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "history":
                pn = view.get("page", 0) + 1
                raw, _cursor = client.history(pn=pn, ps=ps_setting)
                norm = [ui_common.video_from_history(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid") or x.get("ep_id")])
                view["page"] = pn
                view["has_more"] = len(raw) >= ps_setting
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "toview":
                pn = view.get("page", 0) + 1
                raw, has_more = client.toview(pn=pn, ps=ps_setting)
                norm = [ui_common.video_from_toview(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid") or x.get("ep_id")])
                view["page"] = pn
                view["has_more"] = has_more
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "follow":
                pn = view.get("page", 0) + 1
                mid = client.nav_data().get("mid")
                if not mid:
                    raise api.ApiError(-101, "未登录")
                ps = 30 if initial else self.cols
                raw, has_more = client.follow_list(mid, pn, ps)
                norm = [ui_common.video_from_follow(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("season_id")])
                view["page"] = pn
                view["has_more"] = has_more
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "up":
                pn = view.get("page", 0) + 1
                ps = 30 if initial else self.cols
                raw, pageinfo = client.space_arc(view.get("mid"), pn, ps)
                norm = [ui_common.video_from_archive(x) for x in raw]
                view["items"].extend([x for x in norm if x.get("bvid")])
                view["page"] = pn
                total = util.to_int(pageinfo.get("count"), 0)
                view["has_more"] = (pn * ps < total) if total else (len(raw) >= ps)
                view["sub"] = "已加载 %d 条" % len(view["items"])
            elif vtype == "live_list":
                source = view.get("source")
                if source == "recommend":
                    raw = client.live_recommend()
                    norm = [ui_common.live_from_room(x) for x in raw]
                    view["items"].extend([x for x in norm if x.get("roomid")])
                    view["has_more"] = False
                    view["sub"] = "共 %d 个直播间" % len(view["items"])
                elif source == "follow":
                    pn = view.get("page", 0) + 1
                    # 接口每页最多 20 条（传 30 会被降为 10 条且忽略页码导致重复）
                    raw, total_pages = client.live_following(pn, 20)
                    norm = [ui_common.live_from_room(x) for x in raw]
                    view["items"].extend([x for x in norm if x.get("roomid")])
                    view["page"] = pn
                    view["has_more"] = pn < total_pages
                    view["sub"] = "已加载 %d 个" % len(view["items"])
                elif source == "search":
                    pn = view.get("page", 0) + 1
                    raw, has_more, num = client.search_live_room(view.get("keyword") or "", pn, 20)
                    norm = [ui_common.live_from_room(x) for x in raw]
                    view["items"].extend([x for x in norm if x.get("roomid")])
                    view["page"] = pn
                    view["has_more"] = has_more
                    view["sub"] = "已加载 %d 个直播间 · 共约 %s 个" % (
                        len(view["items"]), util.format_count(num))
                else:
                    pn = view.get("page", 0) + 1
                    raw, count = client.live_area_rooms(
                        view.get("parent_id") or 0, view.get("area_id") or 0, pn, 30
                    )
                    norm = [ui_common.live_from_room(x) for x in raw]
                    view["items"].extend([x for x in norm if x.get("roomid")])
                    view["page"] = pn
                    view["has_more"] = pn * 30 < count
                    view["sub"] = "已加载 %d 个 · 共 %s 个直播间" % (
                        len(view["items"]), util.format_count(count))
            else:
                return False
            return True
        except api.ApiError as e:
            if vtype == "up" and initial and not view.get("items"):
                # 风控降级：UP 主投稿接口不可用时改用搜索
                util.notify("UP 主投稿接口受风控，已降级为搜索结果", error=True)
                name = view.get("name") or ""
                if name:
                    self._do_search(name)
                    return False
            util.notify("加载失败：%s" % e, error=True)
            view["has_more"] = False
            if initial and not view.get("items"):
                self._show_error(view.get("title") or "加载失败", e)
            return False
        except Exception as e:
            util.log("fetch batch error: %s" % e, xbmc.LOGERROR)
            util.notify("加载失败：%s" % e, error=True)
            view["has_more"] = False
            if initial and not view.get("items"):
                self._show_error(view.get("title") or "加载失败", e)
            return False

    def _maybe_load_more(self):
        view = self.view or {}
        if not view.get("has_more") or self._loading_more:
            return
        if view.get("type") not in INFINITE_TYPES:
            return
        container = self.getControl(200)
        total = container.size()
        if total <= self.cols:
            return
        try:
            pos = container.getSelectedPosition()
        except Exception:
            return
        if pos < total - self.cols:
            return
        util.log("load more: type=%s pos=%s total=%s" % (view.get("type"), pos, total), xbmc.LOGDEBUG)
        self._loading_more = True
        try:
            before = len(view.get("items") or [])
            ok = self._fetch_batch(view, initial=False)
            new_items = (view.get("items") or [])[before:]
            if not new_items and ok and view.get("has_more"):
                # 本批没有有效条目（如推荐里夹了登录卡片），再补一次
                before = len(view.get("items") or [])
                self._fetch_batch(view, initial=False)
                new_items = (view.get("items") or [])[before:]
            if new_items:
                self._render_append(new_items)
            elif not view.get("has_more"):
                self._render_append([])
            self._cache_current()
        finally:
            self._loading_more = False

    # ------------------------------------------------------------ render
    def _show_error(self, title, error):
        self.view = {
            "type": "error",
            "items": [{"kind": "info", "label": "加载失败：%s" % error,
                       "label2": "按返回键返回，或右键/菜单键重试"}],
            "has_more": False, "title": title or "加载失败", "sub": "",
        }
        self._render()
        util.notify("加载失败：%s" % error, error=True)

    def _make_item(self, v):
        kind = v.get("kind")
        if kind in ("video", "live"):
            return ui_common.make_listitem(v, wrap_units=30 if self.mode == "tv" else 22)
        if kind == "region":
            return ui_common.make_region_item(v.get("rid"), v.get("label") or "")
        if kind == "action":
            return ui_common.make_action_item(
                v.get("label") or "", v.get("action") or "", v.get("label2") or "", v.get("data")
            )
        li = xbmcgui.ListItem(label=v.get("label") or "", label2=v.get("label2") or "")
        li.setProperty("kind", "info")
        return li

    def _render(self, select_index=None):
        view = self.view or {}
        items = view.get("items") or []
        util.log("render type=%s items=%d select=%s" % (view.get("type"), len(items), select_index),
                 xbmc.LOGDEBUG)
        # 先把封面图下载到本地缓存（并发小图，最多等 1.2 秒；旧的列表保持显示直到新列表就绪）
        covers = [v.get("cover") for v in items if v.get("kind") in ("video", "live") and v.get("cover")]
        if covers:
            try:
                ui_common.prefetch_thumbs(covers)
            except Exception as e:
                util.log("prefetch_thumbs failed: %s" % e, xbmc.LOGWARNING)
        container = self.getControl(200)
        container.reset()
        for v in items:
            try:
                container.addItem(self._make_item(v))
            except Exception as e:
                util.log("addItem failed: %s" % e, xbmc.LOGWARNING)
        if (not view.get("has_more") and view.get("items")
                and view.get("type") in INFINITE_TYPES):
            try:
                container.addItem(ui_common.make_end_item())
            except Exception:
                pass
        total = container.size()
        if total == 0:
            container.addItem(xbmcgui.ListItem(label="（没有内容）"))
            total = 1
        target = min(max(0, select_index if select_index is not None else 0), total - 1)
        try:
            container.selectItem(target)
        except Exception:
            pass
        try:
            self.setFocus(self.getControl(200))
        except Exception:
            pass
        self._set_label(130, view.get("title") or "")
        self._set_label(131, view.get("sub") or "")

    def _render_append(self, new_items):
        # 只追加新条目，不 reset/重绘整个列表：避免下滑加载时列表先跳回顶部再跳回底部，
        # 也让 Kodi 的默认方向键处理从当前相邻项继续向下移动到新加载的行。
        container = self.getControl(200)
        try:
            pos = container.getSelectedPosition()
        except Exception:
            pos = None
        view = self.view or {}
        for v in new_items:
            try:
                container.addItem(self._make_item(v))
            except Exception as e:
                util.log("append addItem failed: %s" % e, xbmc.LOGWARNING)
        if (not view.get("has_more") and view.get("items")
                and view.get("type") in INFINITE_TYPES):
            try:
                container.addItem(ui_common.make_end_item())
            except Exception:
                pass
        if pos is not None and pos >= 0:
            try:
                container.selectItem(pos)
            except Exception:
                pass
        try:
            self.setFocus(container)
        except Exception:
            pass
        self._set_label(130, view.get("title") or "")
        self._set_label(131, view.get("sub") or "")

    # ------------------------------------------------------------ item click
    def _on_item_click(self):
        container = self.getControl(200)
        try:
            li = container.getSelectedItem()
        except Exception:
            return
        if li is None:
            return
        kind = li.getProperty("kind") or ""
        if kind == "video":
            try:
                data = json.loads(li.getProperty("data") or "{}")
            except Exception:
                data = {}
            self._open_video(data)
        elif kind == "region":
            rid = util.to_int(li.getProperty("rid"), 0)
            if rid:
                self._open_region(rid, li.getLabel())
        elif kind == "pager":
            self._maybe_load_more()
        elif kind == "live":
            try:
                data = json.loads(li.getProperty("data") or "{}")
            except Exception:
                data = {}
            self._play_live(data)
        elif kind == "action":
            self._handle_action(li.getProperty("action") or "", li.getProperty("data") or "")

    def _play_live(self, v):
        if not v or not v.get("roomid"):
            util.notify("缺少直播间信息")
            return
        ok, err = player.play_live(v)
        if not ok:
            util.notify("直播播放失败：%s" % err, error=True)

    def _open_video(self, v):
        if not v:
            return
        if v.get("ep_id") and v.get("is_pgc"):
            ui_detail.open_detail(
                mode="ep", ep_id=v.get("ep_id"), title=v.get("title") or "",
                cover=v.get("cover") or "",
            )
        elif v.get("season_id"):
            ui_detail.open_detail(
                mode="season", season_id=v.get("season_id"), title=v.get("title") or "",
                cover=v.get("cover") or "",
            )
        elif v.get("bvid"):
            ui_detail.open_detail(
                mode="video", bvid=v.get("bvid"), cid=v.get("cid") or 0,
                title=v.get("title") or "", cover=v.get("cover") or "",
            )
        else:
            util.notify("该条目缺少视频信息")

    def _open_up(self, mid, name):
        self._push_view()
        self.view = {
            "type": "up", "mid": mid, "name": name, "items": [], "page": 0,
            "has_more": True, "title": "UP 主 · %s" % (name or mid), "sub": "",
        }
        self._fill_initial()

    def _open_region(self, rid, name):
        self._push_view()
        self.view = {
            "type": "region", "rid": rid, "name": name, "items": [], "page": 0,
            "has_more": True, "tname_filter": "",
            "title": "分区 · %s" % name, "sub": "",
        }
        self._fill_initial()

    def _handle_action(self, action, data_raw):
        if action == "search_input":
            self._search_input()
        elif action.startswith("search:"):
            self._do_search(action[7:])
        elif action == "clear_search_history":
            store.clear_search_history()
            self._load_search_home()
        elif action == "login_qr":
            success, uname = ui_login.login_qr()
            if success:
                util.notify("登录成功" + ("：" + uname if uname else ""))
            self._load_me()
            self._refresh_status()
        elif action == "login_cookie":
            self._login_cookie()
        elif action == "logout":
            if xbmcgui.Dialog().yesno("退出登录", "确定要清除本地 Cookie 并退出登录吗？"):
                auth.logout()
                util.notify("已退出登录")
                self._load_me()
                self._refresh_status()
        elif action == "view:fav":
            self._open_view("fav_folders")
        elif action == "view:history":
            self._open_view("history")
        elif action == "view:toview":
            self._open_view("toview")
        elif action == "view:follow":
            self._open_view("follow")
        elif action == "live_recommend":
            self._open_live_view("recommend", "推荐直播")
        elif action == "live_follow":
            data = {}
            try:
                data = api.get_client().nav_data()
            except Exception:
                pass
            if not data.get("isLogin"):
                util.notify("请先在「我的」中登录")
                return
            self._open_live_view("follow", "关注直播")
        elif action == "live_areas":
            self._open_live_areas()
        elif action.startswith("live_sub:"):
            parts = action.split(":", 2)
            self._open_live_sub(parts[1], parts[2] if len(parts) > 2 else "")
        elif action.startswith("live_rooms:"):
            parts = action.split(":", 3)
            pid = util.to_int(parts[1] if len(parts) > 1 else 0, 0)
            aid = util.to_int(parts[2] if len(parts) > 2 else 0, 0)
            name = parts[3] if len(parts) > 3 else ""
            self._open_live_view("area", "直播 · %s" % name, parent_id=pid, area_id=aid)
        elif action.startswith("fav:"):
            media_id = action[4:]
            title = ""
            try:
                data = json.loads(data_raw or "{}")
                title = data.get("title") or ""
            except Exception:
                pass
            self._open_view("fav", media_id=media_id, title=title)
        elif action.startswith("user:"):
            parts = action.split(":", 2)
            mid = util.to_int(parts[1] if len(parts) > 1 else 0, 0)
            name = parts[2] if len(parts) > 2 else ""
            face = ""
            try:
                data = json.loads(data_raw or "{}")
                name = data.get("name") or name
                face = data.get("face") or ""
            except Exception:
                pass
            if mid:
                ui_user.open_user_home(mid, name=name, face=face)

    def _login_cookie(self):
        text = xbmcgui.Dialog().input("粘贴 Cookie（SESSDATA=...; bili_jct=...）")
        if not text or not text.strip():
            return
        ok, msg = auth.login_with_cookie_string(text.strip())
        if ok:
            util.notify("登录成功：%s" % msg)
        else:
            util.notify("登录失败：%s" % msg, error=True)
        self._load_me()
        self._refresh_status()

    # ------------------------------------------------------------ context menu
    def _context_menu(self):
        container = self.getControl(200)
        try:
            li = container.getSelectedItem()
        except Exception:
            li = None
        options = []
        handlers = []
        deferred = []  # 需要等对话框完全关闭后再执行（打开新窗口 / 关窗 / 起播）
        if li is not None:
            kind = li.getProperty("kind") or ""
            if kind == "video":
                options.extend(["播放（默认清晰度）", "查看详情"])
                deferred.extend([True, True])
                handlers.extend([lambda: self._quick_play(li), lambda: self._open_selected_detail(li)])
                try:
                    vdata = json.loads(li.getProperty("data") or "{}")
                except Exception:
                    vdata = {}
                if vdata.get("owner_mid"):
                    options.append("UP 主投稿：%s" % (vdata.get("owner") or vdata.get("owner_mid")))
                    deferred.append(False)
                    handlers.append(
                        lambda mid=vdata.get("owner_mid"), nm=vdata.get("owner") or "": self._open_up(mid, nm)
                    )
            elif kind == "live":
                options.append("播放直播")
                deferred.append(True)
                handlers.append(lambda: self._play_live(json.loads(li.getProperty("data") or "{}")))
        if (self.view or {}).get("type") == "region":
            options.append("子分区筛选（切换）")
            deferred.append(False)
            handlers.append(self._region_filter)
        options.append("刷新")
        deferred.append(False)
        handlers.append(self._refresh_current)
        other = "desktop" if self.mode == "tv" else "tv"
        options.append("切换界面模式（%s → %s）" % (inputmode.mode_label(self.mode), inputmode.mode_label(other)))
        deferred.append(True)
        handlers.append(self._toggle_mode)
        sel = xbmcgui.Dialog().select("菜单", options)
        if 0 <= sel < len(handlers):
            handler = handlers[sel]
            if deferred[sel]:
                # 延迟执行：Dialog.select 回调返回前对话框仍处于模态状态，
                # 此时关窗/打开新窗口会被拒绝并卡死。
                threading.Timer(0.35, self._run_handler, args=(handler,)).start()
            else:
                self._run_handler(handler)

    def _run_handler(self, handler):
        try:
            handler()
        except Exception as e:
            util.log("context handler error: %s" % e, xbmc.LOGERROR)
            util.notify("操作失败：%s" % e, error=True)

    def _open_selected_detail(self, li):
        try:
            data = json.loads(li.getProperty("data") or "{}")
        except Exception:
            data = {}
        self._open_video(data)

    def _quick_play(self, li):
        try:
            data = json.loads(li.getProperty("data") or "{}")
        except Exception:
            data = {}
        if data.get("ep_id") and data.get("is_pgc"):
            ep = {
                "bvid": data.get("bvid") or "", "cid": data.get("cid") or 0,
                "ep_id": data.get("ep_id"), "is_pgc": True,
                "title": data.get("title") or "", "cover": data.get("cover") or "",
                "duration": data.get("duration") or 0,
            }
            ok, err = player.play_episode(ep)
        elif data.get("bvid"):
            ok, err = player.play_bvid(
                data.get("bvid"), cid=data.get("cid") or None,
                title=data.get("title"), cover=data.get("cover"),
            )
        else:
            ok, err = False, "该条目缺少视频信息"
        if not ok:
            util.notify("播放失败：%s" % err, error=True)

    def _region_filter(self):
        """循环切换子分区筛选（全部 → 各 tname → 全部），避免嵌套对话框。"""
        view = self.view or {}
        if view.get("type") != "region":
            return
        names = []
        for item in view.get("items") or []:
            tname = item.get("tname") or ""
            if tname and tname not in names:
                names.append(tname)
        names.sort()
        options = ["全部"] + names
        cur = view.get("tname_filter") or ""
        idx = options.index(cur) if cur in options else 0
        nxt = options[(idx + 1) % len(options)]
        view["tname_filter"] = "" if nxt == "全部" else nxt
        view["items"] = []
        view["page"] = 0
        view["has_more"] = True
        util.notify("子分区筛选：%s" % nxt)
        self._fill_initial()

    # ------------------------------------------------------------ desktop shortcuts
    def _handle_key(self, aid, code):
        if (code & 0xF000) != 0xF000:
            return
        vkey = code & 0xFF
        if not (32 <= vkey < 127):
            return
        key = chr(vkey).lower()
        if key in "123456":
            self._switch_section(SECTIONS[int(key) - 1][0])
        elif key == "s":
            self._top_search()
        elif key == "r":
            self._refresh_current()
        elif key == "q":
            self._cycle_quality()
        elif key == "d":
            self._cycle_danmaku()
        elif key == "f":
            self._open_favorites()

    def _cycle_quality(self):
        values = [qn for qn, _ in const.QUALITY_CHOICES]
        labels = [name for _, name in const.QUALITY_CHOICES]
        cur = store.get_int("quality", 0)
        idx = values.index(cur) if cur in values else 0
        nxt = (idx + 1) % len(values)
        store.set_setting("quality", values[nxt])
        util.notify("清晰度：%s" % labels[nxt])
        self._refresh_status()

    def _cycle_danmaku(self):
        cur = store.get_int("danmaku_backend", 0)
        nxt = (cur + 1) % 3
        store.set_setting("danmaku_backend", nxt)
        util.notify("弹幕：%s" % const.DANMAKU_BACKEND_NAMES.get(nxt, str(nxt)))
        self._refresh_status()

    def _open_favorites(self):
        data = {}
        try:
            data = api.get_client().nav_data()
        except Exception:
            pass
        if not data.get("isLogin"):
            util.notify("请先在「我的」中登录")
            return
        self._open_view("fav_folders")


def run_main():
    while True:
        mode = inputmode.current_mode()
        win = MainWindow("window_main_%s.xml" % mode, store.ADDON_PATH, "Default", "1080i", mode=mode)
        win.doModal()
        if win.switch_to and win.switch_to != mode:
            continue
        break
