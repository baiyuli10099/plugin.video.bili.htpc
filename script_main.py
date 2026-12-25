# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""脚本入口：由 plugin:// 入口或 RunScript 调用，打开主窗口。

说明：Kodi 21 的插件目录 (plugin://) 加载过程中会显示模态忙碌对话框，
在此期间不能直接激活自定义 WindowXML（会被拒绝并卡死）。所以 plugin 入口
只负责用 RunScript 拉起本脚本进程，等目录加载结束、忙碌对话框关闭后再开窗。
"""

import os
import sys
import traceback

import xbmc

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(ADDON_DIR, "resources", "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)


def main():
    import store
    import util
    store.ensure_dirs()
    try:
        # 等一下：确保没有残留的模态对话框（忙碌对话框/关闭动画）
        for _ in range(30):
            try:
                if not xbmc.getCondVisibility("System.HasModalDialog"):
                    break
            except Exception:
                break
            xbmc.sleep(100)
        xbmc.sleep(150)
        import ui_main
        ui_main.run_main()
    except Exception:
        util.log("script_main error:\n" + traceback.format_exc(), xbmc.LOGERROR)
        util.notify("插件运行出错，详情见 kodi.log", error=True)
        return
    # 从 plugin:// 入口进来时，关闭主窗口后回到“我的插件”列表（避免停在空的视频目录页）
    if "from_plugin" in sys.argv[1:]:
        try:
            xbmc.sleep(150)
            xbmc.executebuiltin("ReplaceWindow(10040)")
        except Exception:
            pass


if __name__ == "__main__":
    main()
