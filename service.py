# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""后台服务：本地 MPD 服务、登录态检查、临时文件清理、播放后处理（弹幕/字幕/续播/兜底/下一集）。"""

import json
import os
import sys
import threading
import time

import xbmc
import xbmcgui

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(ADDON_DIR, "resources", "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import api  # noqa: E402
import auth  # noqa: E402
import danmaku  # noqa: E402
import mpd_server  # noqa: E402
import player  # noqa: E402
import store  # noqa: E402
import util  # noqa: E402

HOME = xbmcgui.Window(10000)


def _home_prop(name):
    try:
        return HOME.getProperty(name)
    except Exception:
        return ""


def _misaka_available():
    try:
        return bool(xbmc.getCondVisibility("System.HasAddon(service.misaka.danmaku)"))
    except Exception:
        return False


def _send_misaka(path):
    HOME.setProperty("misaka.cmd", json.dumps({"action": "loadlocal", "path": path}))
    xbmc.executebuiltin("NotifyAll(service.misaka.danmaku,cmd)")


class BiliService(xbmc.Player):
    def __init__(self):
        super().__init__()
        self.monitor = xbmc.Monitor()
        self.mpds = mpd_server.MpdServer()
        self.session = None
        self.session_lock = threading.Lock()
        self.progress_stop = threading.Event()
        self.av_token = None
        self.last_pos = 0.0
        self.last_total = 0.0
        self._finish_guard = (None, 0.0)
        self._fallback_lock = threading.Lock()
        self._fallback_token = None

    # ------------------------------------------------------------ lifecycle
    def start(self):
        store.ensure_dirs()
        # 启动时丢弃上一次会话遗留的待处理记录，避免自动重播
        store.clear_pending()
        removed = store.cleanup_tmp(24)
        if removed:
            util.log("cleaned %d old temp files" % removed)
        self.mpds.start()
        try:
            ok, msg = auth.try_login_from_setting()
            if ok:
                util.log("cookie login from settings ok: %s" % msg)
        except Exception as e:
            util.log("try_login_from_setting failed: %s" % e)
        threading.Thread(target=self._check_login, name="BiliLoginCheck", daemon=True).start()
        threading.Thread(target=self._pending_watch, name="BiliPendingWatch", daemon=True).start()
        util.log("service started")

    def _check_login(self):
        try:
            client = api.get_client()
            payload = client.nav(force=True)
            data = payload.get("data") or {}
            if payload.get("code") == 0 and data.get("isLogin"):
                util.log("logged in as %s" % data.get("uname", ""))
                return
            cookies = store.load_cookies()
            if not cookies.get("SESSDATA"):
                return
            if auth.refresh_cookie():
                util.log("cookie refreshed")
                return
            util.log("login expired, clearing cookies", xbmc.LOGWARNING)
            store.clear_cookies()
            api.reset_client()
            util.notify("登录已失效，请在「我的」中重新登录", error=True)
        except Exception as e:
            util.log("login check failed: %s" % e, xbmc.LOGWARNING)

    # ------------------------------------------------------------ watchdogs
    def _pending_watch(self):
        while not self.monitor.abortRequested():
            try:
                pending = store.read_pending()
                if pending and pending.get("ts"):
                    age = time.time() - float(pending["ts"])
                    if age > 120:
                        # 过期记录（例如上次异常退出遗留）直接丢弃，避免自动重播
                        store.clear_pending()
                    else:
                        token = pending.get("token")
                        mode = pending.get("mode")
                        av = self.av_token == (token, mode)
                        if (mode == "dash" and not pending.get("fallback_used")
                                and 8 < age <= 90 and not av):
                            util.log("dash start timeout (%.1fs), fallback to mp4" % age)
                            self._trigger_fallback(pending, util.to_int(pending.get("resume"), 0))
            except Exception as e:
                util.log("pending watch error: %s" % e, xbmc.LOGWARNING)
            if self.monitor.waitForAbort(0.5):
                break

    # ------------------------------------------------------------ player events
    def onAVStarted(self):
        try:
            pending = store.read_pending()
            if not pending:
                return
            if time.time() - float(pending.get("ts", 0)) > 120:
                return
            try:
                playing = self.getPlayingFile()
            except Exception:
                playing = ""
            expect = pending.get("manifest_url") if pending.get("mode") == "dash" else pending.get("fallback_url")
            if playing and expect and playing.split("?")[0] != expect.split("?")[0]:
                return
            self.av_token = (pending.get("token"), pending.get("mode"))
            with self.session_lock:
                self.session = pending
            self.progress_stop.set()
            self.progress_stop = threading.Event()
            stop_event = self.progress_stop
            threading.Thread(
                target=self._apply_session, args=(pending, stop_event),
                name="BiliApplySession", daemon=True,
            ).start()
            threading.Thread(
                target=self._track_progress, args=(pending, stop_event),
                name="BiliProgress", daemon=True,
            ).start()
        except Exception as e:
            util.log("onAVStarted error: %s" % e, xbmc.LOGERROR)

    def _apply_session(self, pending, stop_event):
        if stop_event.wait(0.8):
            return
        backend = pending.get("danmaku_backend")
        if backend is None:
            dm = pending.get("danmaku") or {}
            backend = dm.get("backend") or "off"
        cid = pending.get("cid")
        duration = util.to_int(pending.get("duration"), 0)
        vw = util.to_int(pending.get("vw"), 1920)
        vh = util.to_int(pending.get("vh"), 1080)

        dm_info = {"backend": "off", "misaka_path": "", "ass_path": "", "count": 0}
        if backend in ("misaka", "builtin") and cid:
            try:
                dm_info = danmaku.prepare(cid, duration=duration, width=vw, height=vh)
            except Exception as e:
                util.log("danmaku prepare error in service: %s" % e, xbmc.LOGWARNING)
            if stop_event.is_set():
                return

        applied = False
        if backend == "misaka" and dm_info.get("misaka_path") and _misaka_available():
            try:
                _send_misaka(dm_info["misaka_path"])
            except Exception as e:
                util.log("send misaka cmd failed: %s" % e, xbmc.LOGWARNING)
            if stop_event.wait(1.2):
                return
            count = _home_prop("misaka.count")
            if count and count != "0":
                applied = True
                util.log("misaka loaded %s comments" % count)
            else:
                util.log("misaka loadlocal produced no comments, fallback to builtin ASS",
                         xbmc.LOGWARNING)
        if not applied and dm_info.get("ass_path"):
            if stop_event.is_set():
                return
            try:
                self.setSubtitles(dm_info["ass_path"])
                self.showSubtitles(True)
                applied = True
                util.log("builtin ASS danmaku set")
            except Exception as e:
                util.log("setSubtitles(ass) failed: %s" % e, xbmc.LOGWARNING)
        if (not applied and backend == "off" and pending.get("subtitle_enabled", True)
                and pending.get("bvid") and cid):
            if stop_event.is_set():
                return
            try:
                out = os.path.join(store.SUB_DIR, "sub_%s.srt" % cid)
                path = player.subtitle_srt(api.get_client(), pending.get("bvid"), cid, out)
                if path and not stop_event.is_set():
                    self.setSubtitles(path)
                    self.showSubtitles(True)
                    util.log("subtitle set")
            except Exception as e:
                util.log("subtitle error: %s" % e, xbmc.LOGWARNING)

    def _heartbeat_async(self, pending, pos):
        """向 B 站上报观看进度（/x/click-interface/web/heartbeat，web 播放器同款）。"""
        try:
            if not pending or not pending.get("bvid") or not pending.get("cid"):
                return
            if not store.get_bool("report_history", True):
                return
            if pos is None or pos < 3:
                return
            api.get_client().report_heartbeat(
                pending.get("bvid"), pending.get("cid"), pending.get("aid"), pos
            )
        except Exception as e:
            util.log("heartbeat error: %s" % e, xbmc.LOGWARNING)

    def _track_progress(self, pending, stop_event):
        key = pending.get("progress_key")
        title = pending.get("title") or ""
        last_save = 0.0
        last_hb = 0.0
        while not stop_event.is_set() and not self.monitor.abortRequested():
            try:
                active = self.isPlaying() or xbmc.getCondVisibility("Player.Paused")
                if not active:
                    break
                pos = self.getTime()
                total = self.getTotalTime()
                self.last_pos = pos
                self.last_total = total
                if key and total > 0 and time.time() - last_save >= 5:
                    last_save = time.time()
                    store.set_progress(key, pos, total, title)
                if pos >= 3 and time.time() - last_hb >= 15:
                    last_hb = time.time()
                    threading.Thread(
                        target=self._heartbeat_async, args=(pending, pos),
                        name="BiliHeartbeat", daemon=True,
                    ).start()
            except Exception:
                pass
            if stop_event.wait(2.0):
                break

    def onPlayBackEnded(self):
        self._finish("ended")

    def onPlayBackStopped(self):
        self._finish("stopped")

    def onPlayBackError(self):
        self._error()

    def _finish(self, reason):
        try:
            pending = store.read_pending()
            with self.session_lock:
                session = self.session
                self.session = None
            self.progress_stop.set()
            target = session or pending
            if not target:
                return
            token = target.get("token")
            now = time.time()
            if reason == "stopped" and self._finish_guard[0] == token and now - self._finish_guard[1] < 3:
                return
            if reason == "ended":
                self._finish_guard = (token, now)
            key = target.get("progress_key")
            try:
                if self.isPlaying() or xbmc.getCondVisibility("Player.Paused"):
                    pos = self.getTime()
                    total = self.getTotalTime()
                else:
                    pos = self.last_pos
                    total = self.last_total
            except Exception:
                pos = self.last_pos
                total = self.last_total
            if reason == "ended" and total > 0:
                pos = total
            if key and total > 0:
                if pos >= total - 8:
                    store.clear_progress(key)
                else:
                    store.set_progress(key, pos, total, target.get("title") or "")
            if key and pos and pos >= 3:
                threading.Thread(
                    target=self._heartbeat_async, args=(target, pos),
                    name="BiliHeartbeatEnd", daemon=True,
                ).start()
            if reason == "ended":
                playlist = (pending or {}).get("playlist") or []
                idx = util.to_int((pending or {}).get("playlist_index"), -1)
                if (0 <= idx < len(playlist) - 1 and store.get_bool("auto_next", True)):
                    nxt = playlist[idx + 1]
                    util.log("auto next: %s" % (nxt.get("title") or nxt.get("bvid")))
                    timer = threading.Timer(1.2, self._play_next, args=(nxt, playlist, idx + 1))
                    timer.daemon = True
                    timer.start()
                else:
                    store.clear_pending()
            else:
                store.clear_pending()
        except Exception as e:
            util.log("_finish error: %s" % e, xbmc.LOGERROR)

    def _play_next(self, nxt, playlist, index):
        try:
            ok, err = player.play_episode(nxt, playlist=playlist, index=index)
            if not ok:
                util.notify(err, error=True)
        except Exception as e:
            util.log("_play_next error: %s" % e, xbmc.LOGERROR)

    def _trigger_fallback(self, pending, resume):
        token_key = (pending.get("token"), pending.get("mode"))
        with self._fallback_lock:
            if self._fallback_token == token_key:
                return
            self._fallback_token = token_key

        def worker():
            try:
                url = pending.get("fallback_url") or player.fetch_fallback_url(pending)
                if not url:
                    util.notify("播放失败，且没有可用的兜底地址", error=True)
                    store.clear_pending()
                    return
                pending2 = dict(pending)
                pending2["fallback_url"] = url
                if not player.play_fallback(pending2, resume=resume):
                    util.notify("播放失败，请检查网络或登录状态", error=True)
                    store.clear_pending()
            except Exception as e:
                util.log("fallback worker error: %s" % e, xbmc.LOGERROR)

        threading.Thread(target=worker, name="BiliFallback", daemon=True).start()

    def _error(self):
        try:
            pending = store.read_pending()
            with self.session_lock:
                self.session = None
            self.progress_stop.set()
            if not pending:
                return
            if pending.get("mode") == "dash" and not pending.get("fallback_used"):
                resume = util.to_int(pending.get("resume"), 0)
                try:
                    if self.isPlaying():
                        pos = self.getTime()
                        if pos and pos > 2:
                            resume = int(pos)
                except Exception:
                    pass
                util.log("playback error, fallback to mp4 (resume=%s)" % resume, xbmc.LOGWARNING)
                self._trigger_fallback(pending, resume)
            else:
                util.notify("播放失败，请检查网络或登录状态", error=True)
                store.clear_pending()
        except Exception as e:
            util.log("_error handler error: %s" % e, xbmc.LOGERROR)


def main():
    service = BiliService()
    service.start()
    try:
        while not service.monitor.abortRequested():
            if service.monitor.waitForAbort(1.0):
                break
    finally:
        service.progress_stop.set()
        service.mpds.stop()
        util.log("service stopped")


if __name__ == "__main__":
    main()
