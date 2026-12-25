# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""全局常量。"""

ADDON_ID = "plugin.video.bili.htpc"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
REFERER = "https://www.bilibili.com/"
SPACE_REFERER = "https://space.bilibili.com/"
PASSPORT_ROOT = "https://passport.bilibili.com"

# 一级分区（实测有效 rid，名称以接口返回为准）
REGIONS = [
    (1, "动画"),
    (3, "音乐"),
    (4, "游戏"),
    (5, "娱乐"),
    (13, "番剧"),
    (36, "科技"),
    (119, "鬼畜"),
    (129, "舞蹈"),
    (155, "时尚"),
    (160, "生活"),
    (167, "国创"),
    (168, "国创相关"),
    (177, "纪录片"),
    (181, "影视"),
    (188, "数码"),
    (211, "美食"),
    (217, "动物圈"),
    (223, "汽车"),
    (234, "运动"),
]

# 清晰度 qn 码（127 8K / 126 杜比视界 / 125 HDR 真彩 / 120 4K；116/112/80 统一外显为 1080P）
QN_NAMES = {
    127: "8K",
    126: "杜比视界",
    125: "HDR",
    120: "4K",
    116: "1080P",
    112: "1080P",
    80: "1080P",
    74: "720P",
    64: "720P",
    32: "480P",
    16: "360P",
}

QUALITY_CHOICES = [
    (0, "自动"),
    (127, "8K"),
    (126, "杜比视界"),
    (125, "HDR"),
    (120, "4K"),
    (116, "1080P"),
    (64, "720P"),
    (32, "480P"),
    (16, "360P"),
]

# 直播一级分区（接口 /room/v1/area/getList 失败时的兜底）
LIVE_PARENT_AREAS = [
    (2, "网游"), (3, "手游"), (6, "单机游戏"), (1, "娱乐"), (5, "电台"), (9, "虚拟主播"),
    (14, "聊天室"), (10, "生活"), (11, "知识"), (13, "赛事"), (15, "互动玩法"), (16, "购物"),
]

CODEC_NAMES = {0: "H.264", 1: "HEVC", 2: "AV1"}
DANMAKU_BACKENDS = {0: "misaka", 1: "builtin", 2: "off"}
DANMAKU_BACKEND_NAMES = {0: "misaka 插件", 1: "内置 ASS", 2: "关闭"}

# 网络错误码 -> 中文提示
ERROR_TEXT = {
    -101: "未登录或登录已失效，请重新登录",
    -102: "账号被封禁",
    -400: "请求参数错误",
    -403: "访问权限不足（可能需要登录或大会员）",
    -404: "内容不存在或已下架",
    -412: "请求被 B 站风控拦截，请稍后再试",
    -352: "触发 B 站风控校验，请稍后再试",
    -509: "请求过于频繁，请稍后再试",
    429: "请求过于频繁，请稍后再试",
    412: "请求被 B 站风控拦截，请稍后再试",
    352: "触发 B 站风控校验，请稍后再试",
}
