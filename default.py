# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""plugin:// 路由入口：交给脚本入口打开主窗口后立即返回。"""

import os
import sys

import xbmc
import xbmcplugin

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(ADDON_DIR, "resources", "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)


def main():
    try:
        xbmc.executebuiltin("RunScript(plugin.video.bili.htpc,from_plugin)")
    except Exception:
        pass
    # 结束空目录，让 Kodi 关闭忙碌对话框（真正的界面由 script_main.py 打开）
    try:
        if len(sys.argv) > 1:
            xbmcplugin.endOfDirectory(int(sys.argv[1]), succeeded=True, updateListing=False,
                                      cacheToDisc=False)
    except Exception:
        pass


if __name__ == "__main__":
    main()
