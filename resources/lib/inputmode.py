# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""输入设备判定与自适应（L1 启动判定 / L2 运行时统计 / L3 手动覆盖）。"""

import xbmc

import store
import util

MODE_TV = "tv"
MODE_DESKTOP = "desktop"

# 方向 / OK / 返回 / 上下文菜单 / 信息键 等（Kodi ActionIDs）
REMOTE_ACTIONS = set(list(range(1, 34)) + [37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50,
                                           51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66,
                                           67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82,
                                           83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98,
                                           99, 117])


def guess_mode():
    try:
        if (xbmc.getCondVisibility("System.Platform.Android")
                or xbmc.getCondVisibility("System.Platform.Linux.RaspberryPi")):
            return MODE_TV
    except Exception:
        pass
    return MODE_DESKTOP


def current_mode():
    """L3 手动覆盖 > L2 已检测结果 > L1 启动判定。"""
    setting = store.get_int("ui_mode", 0)
    if setting == 1:
        return MODE_TV
    if setting == 2:
        return MODE_DESKTOP
    state = store.load_state()
    mode = state.get("mode_detected")
    if mode not in (MODE_TV, MODE_DESKTOP):
        mode = guess_mode()
        store.update_state(mode_detected=mode)
    return mode


def set_detected(mode):
    store.update_state(mode_detected=mode)


def mode_label(mode):
    return "电视模式" if mode == MODE_TV else "桌面模式"


def is_auto():
    return store.get_int("ui_mode", 0) == 0


class ModeTracker(object):
    """统计最近 20 个 action，连续 5 次同侧判定后建议切换布局。"""

    def __init__(self, current):
        self.current = current
        self.streak_side = None
        self.streak = 0
        self.history = []

    def feed(self, action_id, button_code):
        side = None
        is_vkey = (button_code & 0xF000) == 0xF000
        if 100 <= action_id <= 109:
            side = MODE_DESKTOP       # 鼠标 action 100-109
        elif is_vkey:
            side = MODE_DESKTOP       # 键盘按键
        elif action_id in REMOTE_ACTIONS:
            side = MODE_TV            # 遥控器 / 手柄方向键等
        if side is None:
            return None
        self.history.append((action_id, button_code, side))
        if len(self.history) > 20:
            self.history.pop(0)
        if side == self.streak_side:
            self.streak += 1
        else:
            self.streak_side = side
            self.streak = 1
        if self.streak >= 5 and side != self.current:
            self.streak = 0
            self.streak_side = None
            return side
        return None
