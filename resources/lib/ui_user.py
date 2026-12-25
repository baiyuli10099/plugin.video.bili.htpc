# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""简易用户主页窗口：头像 / 昵称 / 粉丝 / 关注 / 获赞 + TA 的视频（含最新动态视频）。"""

import json
import threading

import xbmc
import xbmcgui

import api
import store
import ui_common
import util

ACTION_PREVIOUS_MENU = getattr(xbmcgui, "ACTION_PREVIOUS_MENU", 10)
ACTION_NAV_BACK = getattr(xbmcgui, "ACTION_NAV_BACK", 92)

PAGE_SIZE = 30
COLS = 6
ROWS_VISIBLE = 3
PRELOAD_ROWS = 1
SORT_OPTIONS = [
    ("pubdate", "最新发布"),
    ("click", "最多播放"),
    ("stow", "最多收藏"),
]


class UserWindow(xbmcgui.WindowXML):
    def __init__(self, *args, **kwargs):
        self.mid = util.to_int(kwargs.pop("mid", 0), 0)
        self.name = kwargs.pop("name", "")
        self.face = kwargs.pop("face", "")
        super(UserWindow, self).__init__(*args, **kwargs)
        self.loaded = False
        self.items = []
        self.seen = set()
        self.arc_page = 0
        self.arc_has_more = True
        self._loading_more = False
        self._dyn_offset = ""
        self._dyn_has_more = False
        self.order = "pubdate"
        self.profile = {}

    # ------------------------------------------------------------ init
    def onInit(self):
        if self.loaded:
            return
        self.loaded = True
        self._load()

    def _set_label(self, cid, text):
        try:
            self.getControl(cid).setLabel(text)
        except Exception:
            pass

    def _load(self):
        self._set_label(120, "加载中…")
        self._load_profile()
        self._reload_videos()

    def _reload_videos(self):
        self.items = []
        self.seen = set()
        self.arc_page = 0
        self.arc_has_more = True
        self._dyn_offset = ""
        self._dyn_has_more = False
        self._set_label(141, "排序：%s" % self._order_label())
        self._set_label(120, "加载中…")
        if self.order == "pubdate":
            self._load_dynamic()
        self._load_arc_initial()
        self._render()

    def _order_label(self):
        for key, label in SORT_OPTIONS:
            if key == self.order:
                return label
        return SORT_OPTIONS[0][1]

    def _load_profile(self):
        client = api.get_client()
        card = {}
        try:
            card = client.user_card(self.mid) or {}
        except Exception as e:
            util.log("user card failed: %s" % e, xbmc.LOGWARNING)
        likes = 0
        try:
            upstat = client.user_upstat(self.mid) or {}
            likes = util.to_int(upstat.get("likes"), 0)
        except Exception as e:
            util.log("user upstat failed: %s" % e, xbmc.LOGWARNING)
        if not likes:
            try:
                rel = client.user_relation_stat(self.mid) or {}
                likes = util.to_int(rel.get("likes"), 0)
            except Exception:
                pass
        name = util.clean_text(card.get("name") or self.name or str(self.mid))
        face = util.https_url(card.get("face") or self.face or "")
        fans = util.to_int(card.get("fans"), 0)
        following = util.to_int(card.get("attention"), 0)
        sign = util.clean_text(card.get("sign") or "")
        self.profile = {"name": name, "face": face, "fans": fans,
                        "following": following, "likes": likes}
        self._set_label(130, name)
        self._set_label(132, "粉丝：%s · 关注：%s · 获赞：%s" % (
            util.format_count(fans), util.format_count(following), util.format_count(likes)))
        self._set_label(131, sign)
        if face:
            try:
                self.getControl(110).setImage(ui_common.local_thumb(face, 150, 150) or face)
            except Exception:
                pass

    def _load_dynamic(self):
        """拉取空间动态里的最新投稿视频（DYNAMIC_TYPE_AV），与投稿列表合并排布。"""
        try:
            videos, offset, has_more = api.get_client().space_dynamic_videos(self.mid)
            self._dyn_offset = offset
            self._dyn_has_more = has_more
            self._merge_videos([ui_common.video_from_archive(v) for v in videos])
        except Exception as e:
            util.log("user dynamic failed: %s" % e, xbmc.LOGWARNING)

    def _load_arc_initial(self):
        try:
            vlist, page = api.get_client().space_arc(self.mid, 1, PAGE_SIZE, order=self.order)
        except Exception as e:
            util.log("user arc failed: %s" % e, xbmc.LOGWARNING)
            self._set_label(120, "视频加载失败：%s" % e)
            return
        self.arc_page = 1
        total = util.to_int(page.get("count"), 0)
        norm = [ui_common.video_from_archive(x) for x in vlist]
        norm = [x for x in norm if x.get("bvid")]
        self._merge_videos(norm)
        self.arc_has_more = (self.arc_page * PAGE_SIZE < total) if total else (len(vlist) >= PAGE_SIZE)

    def _merge_videos(self, videos):
        by = {v["bvid"]: v for v in self.items if v.get("bvid")}
        for v in videos:
            bvid = v.get("bvid")
            if not bvid:
                continue
            old = by.get(bvid)
            if old is None:
                by[bvid] = v
            else:
                # 投稿列表字段更全（播放量/时长等），补全动态视频缺失字段
                for k, val in v.items():
                    if val and not old.get(k):
                        old[k] = val
        if self.order == "pubdate":
            self.items = sorted(by.values(), key=lambda x: util.to_int(x.get("pubdate"), 0), reverse=True)
        else:
            # 最多播放 / 最多收藏：保持接口返回的排序顺序
            self.items = list(by.values())
        self.seen = set(by.keys())

    # ------------------------------------------------------------ render
    def _make_item(self, v):
        return ui_common.make_listitem(v, wrap_units=24)

    def _render(self, select_index=None):
        container = self.getControl(200)
        items = self.items
        covers = [v.get("cover") for v in items if v.get("cover")]
        if covers:
            try:
                ui_common.prefetch_thumbs(covers[:PAGE_SIZE + 12])
            except Exception as e:
                util.log("user prefetch_thumbs failed: %s" % e, xbmc.LOGWARNING)
        container.reset()
        for v in items:
            try:
                container.addItem(self._make_item(v))
            except Exception as e:
                util.log("user addItem failed: %s" % e, xbmc.LOGWARNING)
        if not self.arc_has_more and items:
            try:
                container.addItem(ui_common.make_end_item())
            except Exception:
                pass
        total = container.size()
        if total == 0:
            container.addItem(xbmcgui.ListItem(label="（没有视频）"))
            total = 1
        target = min(max(0, select_index if select_index is not None else 0), total - 1)
        try:
            container.selectItem(target)
        except Exception:
            pass
        try:
            self.setFocus(container)
        except Exception:
            pass
        self._set_label(140, "TA的视频")
        self._set_label(141, "排序：%s" % self._order_label())
        self._set_label(120, "已加载 %d 条" % len(items))

    def _maybe_load_more(self):
        if self._loading_more or not self.arc_has_more:
            return
        container = self.getControl(200)
        total = container.size()
        if total <= COLS:
            return
        try:
            pos = container.getSelectedPosition()
        except Exception:
            return
        if pos < total - COLS:
            return
        self._loading_more = True
        try:
            self._load_more_arc()
        finally:
            self._loading_more = False

    def _load_more_arc(self):
        pn = self.arc_page + 1
        try:
            vlist, page = api.get_client().space_arc(self.mid, pn, PAGE_SIZE, order=self.order)
        except Exception as e:
            util.log("user arc load more failed: %s" % e, xbmc.LOGWARNING)
            return
        self.arc_page = pn
        total = util.to_int(page.get("count"), 0)
        new_items = []
        for raw in vlist:
            v = ui_common.video_from_archive(raw)
            bvid = v.get("bvid")
            if bvid and bvid not in self.seen:
                self.seen.add(bvid)
                self.items.append(v)
                new_items.append(v)
        self.arc_has_more = (pn * PAGE_SIZE < total) if total else (len(vlist) >= PAGE_SIZE)
        container = self.getControl(200)
        try:
            pos = container.getSelectedPosition()
        except Exception:
            pos = None
        for v in new_items:
            try:
                container.addItem(self._make_item(v))
            except Exception as e:
                util.log("user append addItem failed: %s" % e, xbmc.LOGWARNING)
        if not self.arc_has_more:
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
        self._set_label(120, "已加载 %d 条" % len(self.items))

    # ------------------------------------------------------------ events
    def onAction(self, action):
        try:
            aid = action.getId()
        except Exception:
            return
        if aid in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU):
            self.close()
            return
        try:
            self._maybe_load_more()
        except Exception as e:
            util.log("user maybe_load_more error: %s" % e, xbmc.LOGWARNING)

    def onClick(self, controlId):
        if controlId == 141:
            self._choose_sort()
            return
        if controlId != 200:
            return
        try:
            li = self.getControl(200).getSelectedItem()
        except Exception:
            return
        if li is None:
            return
        if (li.getProperty("kind") or "") != "video":
            return
        try:
            data = json.loads(li.getProperty("data") or "{}")
        except Exception:
            data = {}
        if not data.get("bvid"):
            return
        # 延迟打开详情窗口：等当前点击回调返回后再 doModal
        threading.Timer(
            0.35, self._open_video, args=(data,),
        ).start()

    def _choose_sort(self):
        keys = [k for k, _ in SORT_OPTIONS]
        labels = [l for _, l in SORT_OPTIONS]
        cur = keys.index(self.order) if self.order in keys else 0
        sel = xbmcgui.Dialog().select("排序方式", labels, preselect=cur)
        if sel < 0:
            return
        new_order = keys[sel]
        if new_order == self.order:
            return
        self.order = new_order
        self._reload_videos()

    def _open_video(self, data):
        import ui_detail  # 延迟导入避免与 ui_detail 循环依赖
        ui_detail.open_detail(
            mode="video", bvid=data.get("bvid"), cid=data.get("cid") or 0,
            title=data.get("title") or "", cover=data.get("cover") or "",
        )


def open_user_home(mid, name="", face=""):
    mid = util.to_int(mid, 0)
    if not mid:
        return None
    win = UserWindow(
        "window_user.xml", store.ADDON_PATH, "Default", "1080i",
        mid=mid, name=name, face=face,
    )
    win.doModal()
    return win
