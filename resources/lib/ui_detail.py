# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""视频详情窗口：简介 + 选集 + 播放前设置（清晰度/编码/弹幕/字幕/相关推荐）。"""

import threading

import xbmc
import xbmcgui

import api
import const
import player
import store
import ui_common
import util

ACTION_PREVIOUS_MENU = getattr(xbmcgui, "ACTION_PREVIOUS_MENU", 10)
ACTION_NAV_BACK = getattr(xbmcgui, "ACTION_NAV_BACK", 92)
ACTION_CONTEXT_MENU = getattr(xbmcgui, "ACTION_CONTEXT_MENU", 117)
ACTION_MOUSE_RIGHT_CLICK = getattr(xbmcgui, "ACTION_MOUSE_RIGHT_CLICK", 101)


class DetailWindow(xbmcgui.WindowXML):
    def __init__(self, *args, **kwargs):
        self.mode = kwargs.pop("mode", "video")
        self.bvid = kwargs.pop("bvid", "")
        self.cid = kwargs.pop("cid", 0)
        self.ep_id = kwargs.pop("ep_id", None)
        self.season_id = kwargs.pop("season_id", None)
        self.preset_title = kwargs.pop("title", "")
        self.preset_cover = kwargs.pop("cover", "")
        super(DetailWindow, self).__init__(*args, **kwargs)
        self.loaded = False
        self.episodes = []
        self.playlist = []
        self.info = {}
        self._start_index = 0
        self._quality_choices = None

    def onInit(self):
        if self.loaded:
            return
        self.loaded = True
        self._load()

    # ------------------------------------------------------------ helpers
    def _status(self, text):
        try:
            self.getControl(120).setLabel(text)
        except Exception:
            pass

    def _load(self):
        self._status("加载中…")
        client = api.get_client()
        try:
            if self.mode == "video":
                data = client.view(self.bvid)
                self._fill_video(data)
            else:
                result = client.season(season_id=self.season_id, ep_id=self.ep_id)
                self._fill_season(result)
        except api.ApiError as e:
            self._status("加载失败：%s" % e)
            util.notify("详情加载失败：%s" % e, error=True)
            return
        except Exception as e:
            util.log("detail load error: %s" % e, xbmc.LOGERROR)
            self._status("加载失败：%s" % e)
            return
        self._fill_ui()
        self._update_buttons()
        self._status("")

    def _fill_video(self, data):
        title = util.clean_text(data.get("title") or self.preset_title)
        cover = util.https_url(data.get("pic") or self.preset_cover)
        owner_obj = data.get("owner") or {}
        owner = owner_obj.get("name") or ""
        owner_mid = util.to_int(owner_obj.get("mid"), 0)
        owner_face = util.https_url(owner_obj.get("face") or "")
        stat = data.get("stat") or {}
        duration = util.to_int(data.get("duration"), 0)
        desc = util.clean_text(data.get("desc") or "")
        pubdate = util.format_datetime(data.get("pubdate") or data.get("ctime"))
        meta_parts = []
        if stat.get("view") is not None:
            meta_parts.append("播放：%s" % util.format_count(stat.get("view")))
        if stat.get("danmaku") is not None:
            meta_parts.append("弹幕：%s" % util.format_count(stat.get("danmaku")))
        if duration:
            meta_parts.append("时长：%s" % util.format_duration(duration))
        if owner:
            meta_parts.append("UP主：%s" % owner)
        if pubdate:
            meta_parts.append("发布时间：%s" % pubdate)
        self.info = {
            "title": title, "cover": cover, "desc": desc,
            "meta": " · ".join(meta_parts), "bvid": self.bvid,
            "owner": owner, "mid": owner_mid, "face": owner_face,
        }
        pages = data.get("pages") or []
        episodes = []
        if pages:
            multi = len(pages) > 1
            for p in pages:
                part = util.clean_text(p.get("part") or "")
                ep_title = part if multi else title
                if multi and not ep_title:
                    ep_title = "P%d" % util.to_int(p.get("page"), 1)
                ep_dur = util.to_int(p.get("duration"), 0)
                episodes.append({
                    "bvid": self.bvid,
                    "aid": util.to_int(data.get("aid"), 0) or None,
                    "cid": util.to_int(p.get("cid"), 0),
                    "ep_id": None,
                    "is_pgc": False,
                    "title": ep_title,
                    "cover": cover,
                    "duration": ep_dur,
                    "subtitle": ("P%d · %s" % (util.to_int(p.get("page"), 1), util.format_duration(ep_dur)))
                    if multi else util.format_duration(ep_dur or duration),
                })
        if not episodes and data.get("cid"):
            episodes.append({
                "bvid": self.bvid, "aid": util.to_int(data.get("aid"), 0) or None,
                "cid": util.to_int(data.get("cid"), 0), "ep_id": None,
                "is_pgc": False, "title": title, "cover": cover, "duration": duration,
                "subtitle": util.format_duration(duration),
            })
        self.episodes = episodes
        self.playlist = episodes
        if self.cid:
            for i, ep in enumerate(episodes):
                if util.to_int(ep.get("cid")) == util.to_int(self.cid):
                    self._start_index = i
                    break

    def _fill_season(self, result):
        season_title = util.clean_text(result.get("title") or self.preset_title)
        season_cover = util.https_url(result.get("cover") or self.preset_cover)
        desc = util.clean_text(result.get("evaluate") or result.get("summary") or "")
        rating = result.get("rating") or {}
        meta_parts = []
        if result.get("season_title") and result.get("season_title") != season_title:
            meta_parts.append(util.clean_text(result.get("season_title")))
        if rating.get("score"):
            meta_parts.append("评分：%s" % rating.get("score"))
        up_info = result.get("up_info") or {}
        up_name = up_info.get("uname") or ""
        if up_name:
            meta_parts.append("UP主：%s" % up_name)
        publish = result.get("publish") or {}
        pub_time = str(publish.get("pub_time") or "").strip()
        if pub_time:
            meta_parts.append("发布时间：%s" % pub_time[:16])
        if result.get("new_ep"):
            new_ep = result.get("new_ep") or {}
            if isinstance(new_ep, dict) and new_ep.get("desc"):
                meta_parts.append(util.clean_text(new_ep.get("desc")))
        self.info = {
            "title": season_title, "cover": season_cover, "desc": desc,
            "meta": " · ".join(meta_parts),
            "owner": up_info.get("uname") or "",
            "mid": util.to_int(up_info.get("mid"), 0),
            "face": util.https_url(up_info.get("avatar") or ""),
        }
        raw_eps = result.get("episodes") or []
        episodes = []
        for ep in raw_eps:
            item = ui_common.video_from_pgc_episode(ep, season_cover, season_title)
            item["subtitle"] = "第%s话" % ep.get("title") if ep.get("title") else item.get("subtitle", "")
            episodes.append(item)
        self.episodes = episodes
        self.playlist = episodes
        if self.ep_id:
            for i, ep in enumerate(episodes):
                if util.to_int(ep.get("ep_id")) == util.to_int(self.ep_id):
                    self._start_index = i
                    break

    def _fill_ui(self):
        try:
            self.getControl(130).setLabel(self.info.get("title") or "")
        except Exception:
            pass
        try:
            self.getControl(131).setLabel(self.info.get("meta") or "")
        except Exception:
            pass
        try:
            self.getControl(132).setText(self.info.get("desc") or "")
        except Exception:
            pass
        cover = self.info.get("cover") or ""
        if cover:
            try:
                local = ui_common.local_thumb(cover, 480, 270) or cover
                self.getControl(110).setImage(local)
            except Exception:
                pass
        container = self.getControl(103)
        container.reset()
        for ep in self.episodes:
            title = ui_common.wrap_title(ep.get("title") or "", 22) or (ep.get("title") or "")
            li = xbmcgui.ListItem(label=title, label2=ep.get("subtitle") or "")
            container.addItem(li)
        if self.episodes:
            idx = min(max(0, self._start_index), len(self.episodes) - 1)
            try:
                container.selectItem(idx)
            except Exception:
                pass
        # 窗口初始化时容器为空，默认焦点设置会失败；填充后显式聚焦
        try:
            self.setFocus(container)
        except Exception:
            pass
        try:
            self.getControl(140).setLabel("选集（%d）" % len(self.episodes))
        except Exception:
            pass

    def _quality_desc(self, qn):
        if qn == 0:
            return "自动"
        for q, desc in (self._quality_choices or []):
            if q == qn:
                return desc
        return const.QN_NAMES.get(qn, str(qn))

    def _get_quality_choices(self):
        """当前视频实际提供的清晰度列表 [(qn, 名称)]，按 qn 从高到低。"""
        if self._quality_choices is not None:
            return self._quality_choices
        choices = []
        ep = self.episodes[0] if self.episodes else {}
        if ep:
            try:
                choices = player.fetch_quality_choices(ep)
            except Exception as e:
                util.log("fetch_quality_choices error: %s" % e, xbmc.LOGWARNING)
        if not choices:
            choices = [(qn, name) for qn, name in const.QUALITY_CHOICES if qn != 0]
        self._quality_choices = choices
        return choices

    def _update_buttons(self):
        qn = store.get_int("quality", 0)
        qlabel = self._quality_desc(qn)
        codec = store.get_int("codec", 0)
        backend = store.get_int("danmaku_backend", 0)
        sub = store.get_bool("subtitle", True)
        for cid, text in (
            (202, "清晰度：%s" % qlabel),
            (203, "编码：%s" % const.CODEC_NAMES.get(codec, "H.264")),
            (204, "弹幕：%s" % const.DANMAKU_BACKEND_NAMES.get(backend, "misaka 插件")),
            (205, "字幕：%s" % ("开" if sub else "关")),
        ):
            try:
                self.getControl(cid).setLabel(text)
            except Exception:
                pass

    # ------------------------------------------------------------ events
    def onClick(self, controlId):
        if controlId in (103, 201):
            self._play_selected()
        elif controlId == 202:
            self._choose_quality()
        elif controlId == 203:
            self._choose_codec()
        elif controlId == 204:
            self._choose_danmaku()
        elif controlId == 205:
            store.set_setting("subtitle", not store.get_bool("subtitle", True))
            self._update_buttons()
        elif controlId == 131:
            self._open_owner()
        elif controlId == 206:
            self._show_related()

    def onAction(self, action):
        aid = action.getId()
        try:
            code = action.getButtonCode()
        except Exception:
            code = 0
        if ui_common.player_active() and (
            aid in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU, 13) or ui_common.is_key(code, "x")
        ):
            ui_common.stop_playback()
            return
        if aid in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU):
            self.close()
        elif aid in (ACTION_CONTEXT_MENU, ACTION_MOUSE_RIGHT_CLICK):
            self._context_menu()

    def _play_selected(self):
        if not self.episodes:
            return
        try:
            pos = self.getControl(103).getSelectedPosition()
        except Exception:
            pos = 0
        if pos < 0 or pos >= len(self.episodes):
            pos = 0
        ep = self.episodes[pos]
        self._status("正在解析播放地址…")
        ok, err = player.play_episode(ep, playlist=self.playlist, index=pos)
        if ok:
            self._status("")
        else:
            self._status("播放失败：%s" % err)
            util.notify("播放失败：%s" % err, error=True)

    def _choose_quality(self):
        choices = self._get_quality_choices()
        values = [0] + [qn for qn, _ in choices]
        labels = ["自动（视频提供的最高清晰度）"] + [desc for _, desc in choices]
        cur = store.get_int("quality", 0)
        preselect = values.index(cur) if cur in values else 0
        sel = xbmcgui.Dialog().select("清晰度（当前视频可选）", labels, preselect=preselect)
        if sel >= 0:
            store.set_setting("quality", values[sel])
            self._update_buttons()

    def _choose_codec(self):
        values = [0, 1, 2]
        labels = [const.CODEC_NAMES[v] for v in values]
        cur = store.get_int("codec", 0)
        preselect = values.index(cur) if cur in values else 0
        sel = xbmcgui.Dialog().select("编码偏好（电视盒子建议 H.264）", labels, preselect=preselect)
        if sel >= 0:
            store.set_setting("codec", values[sel])
            self._update_buttons()

    def _choose_danmaku(self):
        values = [0, 1, 2]
        labels = ["misaka 弹幕插件（失败自动回退内置）", "内置 ASS 弹幕", "关闭（加载 B 站字幕）"]
        cur = store.get_int("danmaku_backend", 0)
        preselect = values.index(cur) if cur in values else 0
        sel = xbmcgui.Dialog().select("弹幕后端", labels, preselect=preselect)
        if sel >= 0:
            store.set_setting("danmaku_backend", values[sel])
            self._update_buttons()

    def _open_owner(self):
        mid = util.to_int(self.info.get("mid"), 0)
        if not mid:
            util.notify("没有 UP 主信息")
            return
        name = self.info.get("owner") or ""
        face = self.info.get("face") or ""
        # 延迟打开用户主页窗口，避免在按钮点击回调中直接 doModal
        threading.Timer(0.35, self._open_user_window, args=(mid, name, face)).start()

    def _open_user_window(self, mid, name, face):
        import ui_user  # 延迟导入，避免与 ui_user 循环依赖
        ui_user.open_user_home(mid, name=name, face=face)

    def _show_related(self):
        if not self.bvid:
            util.notify("当前条目没有相关推荐")
            return
        try:
            related = api.get_client().related(self.bvid)
        except api.ApiError as e:
            util.notify("获取相关推荐失败：%s" % e, error=True)
            return
        items = [ui_common.video_from_archive(x) for x in related]
        items = [x for x in items if x.get("bvid")]
        if not items:
            util.notify("没有相关推荐")
            return
        labels = ["%s  —  %s" % (x.get("title", ""), x.get("owner", "")) for x in items[:20]]
        sel = xbmcgui.Dialog().select("相关推荐", labels)
        if sel >= 0:
            v = items[sel]
            # 延迟开新窗口：Dialog.select 回调返回前对话框仍是模态，直接 doModal 会卡死
            threading.Timer(
                0.35, open_detail,
                kwargs=dict(mode="video", bvid=v.get("bvid"), title=v.get("title"),
                            cover=v.get("cover")),
            ).start()

    def _cycle_quality(self):
        choices = self._get_quality_choices()
        values = [0] + [qn for qn, _ in choices]
        names = ["自动"] + [desc for _, desc in choices]
        cur = store.get_int("quality", 0)
        idx = values.index(cur) if cur in values else 0
        nxt = (idx + 1) % len(values)
        store.set_setting("quality", values[nxt])
        util.notify("清晰度：%s" % names[nxt])
        self._update_buttons()

    def _cycle_codec(self):
        cur = store.get_int("codec", 0)
        nxt = (cur + 1) % 3
        store.set_setting("codec", nxt)
        util.notify("编码：%s" % const.CODEC_NAMES.get(nxt, str(nxt)))
        self._update_buttons()

    def _cycle_danmaku(self):
        cur = store.get_int("danmaku_backend", 0)
        nxt = (cur + 1) % 3
        store.set_setting("danmaku_backend", nxt)
        util.notify("弹幕：%s" % const.DANMAKU_BACKEND_NAMES.get(nxt, str(nxt)))
        self._update_buttons()

    def _context_menu(self):
        qn = store.get_int("quality", 0)
        qlabel = self._quality_desc(qn)
        codec = store.get_int("codec", 0)
        backend = store.get_int("danmaku_backend", 0)
        sub = store.get_bool("subtitle", True)
        options = [
            "播放选中集",
            "清晰度：%s（点击切换）" % qlabel,
            "编码：%s（点击切换）" % const.CODEC_NAMES.get(codec, "H.264"),
            "弹幕：%s（点击切换）" % const.DANMAKU_BACKEND_NAMES.get(backend, "misaka 插件"),
            "字幕：%s（点击切换）" % ("开" if sub else "关"),
            "相关推荐",
            "UP 主主页",
        ]
        sel = xbmcgui.Dialog().select("播放设置", options)
        if sel < 0:
            return
        if sel == 0:
            # 起播放到定时器线程：等对话框完全关闭再调用 Player.play
            threading.Timer(0.35, self._play_selected).start()
        elif sel == 1:
            self._cycle_quality()
        elif sel == 2:
            self._cycle_codec()
        elif sel == 3:
            self._cycle_danmaku()
        elif sel == 4:
            store.set_setting("subtitle", not sub)
            self._update_buttons()
        elif sel == 5:
            threading.Timer(0.35, self._show_related).start()
        elif sel == 6:
            threading.Timer(0.35, self._open_owner).start()


def open_detail(mode="video", bvid="", cid=0, ep_id=None, season_id=None, title="", cover=""):
    win = DetailWindow(
        "window_detail.xml", store.ADDON_PATH, "Default", "1080i",
        mode=mode, bvid=bvid, cid=cid, ep_id=ep_id, season_id=season_id,
        title=title, cover=cover,
    )
    win.doModal()
    return win
