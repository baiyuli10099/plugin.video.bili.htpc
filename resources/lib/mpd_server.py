# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""本地 HTTP 服务：提供 MPD（给 inputstream.adaptive）与直播 FLV 代理（补 Referer 头）。"""

import os
import re
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import xbmc

import const
import store
import ui_common
import util

_NAME_RE = re.compile(r"^/manifest_[A-Za-z0-9_]+\.mpd$")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "BiliMPD/1.0"

    def log_message(self, fmt, *args):
        pass

    def _serve_thumb(self, with_body):
        """封面图代理：/thumb?u=<url>&w=320&h=180
        用插件自己的请求头下载并缓存到 THUMB_DIR，Kodi 只需访问 127.0.0.1（避免直连 CDN 偶发失败）。"""
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        url = (params.get("u") or [""])[0]
        if not url.startswith(("http://", "https://")):
            self.send_error(400)
            return
        w = max(64, min(1920, util.to_int((params.get("w") or ["320"])[0], 320)))
        h = max(64, min(1080, util.to_int((params.get("h") or ["180"])[0], 180)))
        path = ""
        try:
            path = ui_common.cache_thumb(url, w, h, timeout=4)
        except Exception as e:
            util.log("thumb proxy failed: %s" % e, xbmc.LOGWARNING)
        if not path or not os.path.isfile(path):
            self.send_error(404)
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
            ctype = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Connection", "close")
            self.end_headers()
            if with_body:
                self.wfile.write(data)
        except Exception:
            pass

    def _serve_live(self, with_body):
        """代理直播 FLV 流（B 站 FLV CDN 需要 Referer/UA 头，Kodi 直连拿不到）。"""
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        url = (params.get("url") or [""])[0]
        if not url.startswith(("http://", "https://")):
            self.send_error(400)
            return
        headers = {
            "User-Agent": const.USER_AGENT,
            "Referer": "https://live.bilibili.com/",
            "Accept": "*/*",
        }
        if not with_body:
            self.send_response(200)
            self.send_header("Content-Type", "video/x-flv")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        try:
            req = urllib.request.Request(url, headers=headers)
            resp = urllib.request.urlopen(req, timeout=15)
        except Exception as e:
            util.log("live flv proxy upstream failed: %s" % e, xbmc.LOGWARNING)
            try:
                self.send_error(502)
            except Exception:
                pass
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/x-flv")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            read_chunk = getattr(resp, "read1", None) or (lambda n: resp.read(n))
            while True:
                chunk = read_chunk(32768)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except Exception:
            # 客户端停止播放/断开时属于正常情况
            pass
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def _serve(self, with_body):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            data = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            if with_body:
                self.wfile.write(data)
            return
        if path == "/live.flv":
            self._serve_live(with_body)
            return
        if path == "/thumb":
            self._serve_thumb(with_body)
            return
        if not _NAME_RE.match(path):
            self.send_error(404)
            return
        file_path = os.path.join(store.MPD_DIR, path.lstrip("/"))
        if not os.path.isfile(file_path):
            self.send_error(404)
            return
        try:
            size = os.path.getsize(file_path)
            self.send_response(200)
            self.send_header("Content-Type", "application/dash+xml")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            if with_body:
                with open(file_path, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
        except Exception as e:
            util.log("mpd serve error: %s" % e, xbmc.LOGWARNING)
            try:
                self.send_error(500)
            except Exception:
                pass

    def do_GET(self):
        self._serve(True)

    def do_HEAD(self):
        self._serve(False)


class _Server(ThreadingHTTPServer):
    # Windows 下 SO_REUSEADDR 允许多个进程绑定同一端口，这里禁用避免误绑
    allow_reuse_address = False
    daemon_threads = True


class MpdServer(object):
    def __init__(self):
        self.httpd = None
        self.thread = None
        self.port = 0

    def start(self):
        store.ensure_dirs()
        base = max(1024, store.get_int("mpd_port", 54321))
        last_err = None
        for port in range(base, min(65535, base + 30) + 1):
            try:
                httpd = _Server(("127.0.0.1", port), _Handler)
                self.httpd = httpd
                self.port = port
                break
            except OSError as e:
                last_err = e
        if not self.httpd:
            util.log("mpd server bind failed: %s" % last_err, xbmc.LOGERROR)
            return False
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, name="BiliMpdServer", daemon=True
        )
        self.thread.start()
        store.update_state(mpd_port=self.port)
        util.log("mpd server listening on 127.0.0.1:%d" % self.port)
        return True

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
