# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""扫码登录窗口。"""

import os
import threading
import time

import xbmc
import xbmcgui

import auth
import qr
import store
import util

ACTION_PREVIOUS_MENU = getattr(xbmcgui, "ACTION_PREVIOUS_MENU", 10)
ACTION_NAV_BACK = getattr(xbmcgui, "ACTION_NAV_BACK", 92)


class QRLoginDialog(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        super(QRLoginDialog, self).__init__(*args, **kwargs)
        self.qrcode_key = ""
        self.success = False
        self.uname = ""
        self._stop = threading.Event()
        self._thread = None
        self._inited = False

    def onInit(self):
        if self._inited:
            return
        self._inited = True
        try:
            self._start()
        except Exception as e:
            util.log("QRLoginDialog onInit error: %s" % e, xbmc.LOGERROR)
            self._set_label(101, "初始化失败：%s" % e)

    def _start(self):
        url, key = auth.login_qr_generate()
        if not url or not key:
            self._set_label(101, "获取二维码失败，请关闭后重试")
            return
        self.qrcode_key = key
        path = os.path.join(store.TMP_DIR, "qr_login.png")
        qr.make_qr_png(url, path)
        try:
            self.getControl(100).setImage(path, False)
        except Exception:
            self.getControl(100).setImage(path)
        self._set_label(101, "请用哔哩哔哩 App 扫码登录")
        self._set_label(102, "二维码 180 秒内有效")
        self._thread = threading.Thread(target=self._poll_loop, name="BiliQRPoll", daemon=True)
        self._thread.start()

    def _set_label(self, control_id, text):
        if self._stop.is_set():
            return
        try:
            self.getControl(control_id).setLabel(text)
        except Exception:
            pass

    def _poll_loop(self):
        started = time.time()
        while not self._stop.is_set() and time.time() - started < 180:
            if self._stop.wait(2.0):
                break
            try:
                status, data, cookies = auth.login_qr_poll(self.qrcode_key)
            except Exception as e:
                util.log("qr poll error: %s" % e, xbmc.LOGWARNING)
                self._set_label(101, "网络错误，重试中…")
                continue
            remaining = max(0, int(180 - (time.time() - started)))
            if status == 86101:
                self._set_label(101, "请用哔哩哔哩 App 扫码登录")
            elif status == 86090:
                self._set_label(101, "已扫码，请在手机上确认登录")
            elif status == 86038:
                self._set_label(101, "二维码已失效，请关闭后重试")
                self._set_label(102, "")
                return
            elif status == 0:
                if not cookies.get("SESSDATA"):
                    self._set_label(101, "登录响应缺少 SESSDATA，请重试")
                    return
                auth.save_login(cookies, refresh_token=data.get("refresh_token"))
                self.success = True
                try:
                    _, _, nav_data = auth.validate_cookies(cookies)
                    self.uname = (nav_data or {}).get("uname") or ""
                except Exception:
                    self.uname = ""
                self._set_label(101, "登录成功" + ("：" + self.uname if self.uname else ""))
                self._set_label(102, "正在返回…")
                self._stop.wait(1.2)
                self._safe_close()
                return
            else:
                self._set_label(101, "登录失败（状态码 %s）" % status)
                return
            self._set_label(102, "剩余 %d 秒" % remaining)

    def _safe_close(self):
        try:
            self.close()
        except Exception:
            pass

    def onClick(self, controlId):
        if controlId == 103:
            self._stop.set()
            self._safe_close()

    def onAction(self, action):
        if action.getId() in (ACTION_NAV_BACK, ACTION_PREVIOUS_MENU):
            self._stop.set()
            self._safe_close()

    def close(self):
        self._stop.set()
        super(QRLoginDialog, self).close()


def login_qr():
    dialog = QRLoginDialog("dialog_qrcode.xml", store.ADDON_PATH, "Default", "1080i")
    dialog.doModal()
    return dialog.success, dialog.uname
