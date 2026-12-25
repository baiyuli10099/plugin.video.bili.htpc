# 哔哩哔哩（plugin.video.bili.htpc）

> 非官方、非商业的 Kodi 哔哩哔哩客户端。与哔哩哔哩官方无关，仅通过公开的网页接口访问内容；请遵守哔哩哔哩的用户协议与当地法律法规，不要用于商业用途。

Kodi 21（Omega）的哔哩哔哩客户端：同一插件自动适配**电脑键鼠**与**Android TV 遥控器**。
纯 Python 标准库实现（二维码生成内置纯 Python 的 segno），不依赖任何第三方 Kodi 模块。

## 功能

- 推荐 / 热门 / 分区（含子分区筛选）/ 直播（推荐直播、关注直播、直播分区）/ 搜索（虚拟键盘、联想词、搜索历史）
- 我的：扫码登录、粘贴 Cookie 登录、收藏夹、观看历史、稍后再看、我的追番
- UP 主投稿（需登录；触发风控时自动降级为按 UP 主名搜索）
- 详情页：简介、选集（多 P / 番剧剧集）、清晰度、编码、弹幕后端、字幕、相关推荐
- 播放：DASH → 本地 MPD 服务 → inputstream.adaptive；失败自动回退 mp4 直链；续播；自动下一集；最高支持 8K
- 直播：HLS 交给 inputstream.adaptive；仅提供 FLV 的直播间由本地 HTTP 代理补 Referer 头后播放
- 弹幕：默认交给 `service.misaka.danmaku`（通过 `loadlocal` 下发本地弹幕，**不需要 misaka 服务器**），
  失败或未安装时自动回退内置 ASS；也可手动切换为内置 ASS 或关闭（关闭时加载 B 站字幕）
- 封面：列表封面由插件并发下载到本地缓存后交给 Kodi，加载快且不受 Kodi 直连图片 CDN 偶发失败影响

## 更新记录

### 0.5.2

- **封面加载修复**：预取未在等待时间内完成的封面，改由本地服务 `/thumb?u=...` 代理下载并缓存（Kodi 只访问 `127.0.0.1`），
  不再让 Kodi 直连 B 站图片 CDN 偶发失败（修复推荐页偶发部分封面空白，日志里的 `curl ... Failed: Failure when receiving data from the peer(56)`）；
  预取并发提升到 10、等待 2 秒、下载失败自动重试一次；详情页海报同样走本地代理/缓存。
- **稍后再看显示不全修复**：接口部分页会因失效条目返回 19 条甚至更少，之前用「条数 ≥ 每页条数」判断是否还有下一页会误判为「已经到底了」；
  改为按接口返回的 `data.count` 判断（`pn * ps < count` 继续加载），可完整加载全部稍后再看。

### 0.5.1

- **图标微调**：改为方角蓝底；去掉嘴巴，眼睛下移到电视垂直居中位置，天线缩短为原来的一半。
- **主页分类标题**：「视频」分栏顶部大磁贴的分类标题改为「视频网站」（磁贴标题仍为「哔哩哔哩」），方便以后在该位置放其他视频网站。

### 0.5.0

- **图标**：改为蓝底（#00AEEC）白色哔哩哔哩小电视图标（512×512）。
- **主页视频分栏入口**：在 Estuary 主页「视频」分栏顶部加入与「插件 → 视频插件」同尺寸的大磁贴（`WidgetListSquare` / `InfoWallMusicLayout` 风格），
  带插件图标与「哔哩哔哩」标题，点击直接打开插件主窗口（推荐页）；「视频」侧边栏本身恢复普通行为（打开视频 / 媒体源窗口）。
  「电视」「视频」分栏顺序保持「电视、视频」。
- **简介精简**：Kodi 插件信息页只保留一句话说明（「哔哩哔哩（bilibili）的非官方 Kodi 视频客户端。」）。
- **许可证**：改为 **MIT + No Capture License 1.1（MITNC-1.1，SPDX: `LicenseRef-MITNC-1.1`）**
  （来源：<https://github.com/the-shop/mitnc>）；内嵌 segno 仍为 BSD 3-Clause。
  `addon.xml` 的 `<license>` 与源文件 SPDX 头已同步。

### 0.4.0

- **插件图标**：新的哔哩哔哩风格电视/播放图标 `icon.png`（512×512），Kodi 插件列表与主页入口均可显示。
- **主页入口**：Estuary 主页「视频」分栏的「媒体源」中「哔哩哔哩」改为带插件图标的磁贴，点击直接打开插件主窗口（推荐页），
  不再经过空白的插件目录界面；关闭插件窗口后返回主页。「电视」与「视频」分栏顺序调整为「电视、视频」。
- **媒体源加载慢修复**：为网络媒体源设置本地缩略图（`sources.xml` 的 `<thumbnail>`），Kodi 不再对 FTP 源逐个探测 `folder.jpg`
  而阻塞约 20 秒。
- **关注直播修复**：
  - 关注直播接口每页最多 20 条，之前按 30 条请求会被服务端降为 10 条且忽略页码，导致只显示一部分直播间、下滑反复循环同一批房间；改为按 20 条分页后可正常加载全部关注。
  - 关注列表的头像 URL 没有扩展名，之前直接拼接 `@320w_180h_1c.jpg` 缩放后缀导致封面加载失败；现在会先补 `.jpg` 再拼接缩放后缀。
- **FLV 直播支持**：仅提供 FLV 流的直播间通过本地 HTTP 代理（`127.0.0.1:<mpd_port>/live.flv`）补上 Referer / User-Agent 后播放。
- **说明**：`addon.xml` 的简介与描述已重写；项目许可证与第三方声明见下。

### 0.3.0

- **直播分栏**（主窗口新增「直播」）：推荐直播 / 关注直播（需登录）/ 直播分区（12 个一级分区 → 子分区 → 直播间列表，无限下滑）。
  直播流选 HLS(ts/avc) 交给 inputstream.adaptive 播放；未开播的房间会提示。直播暂无弹幕/字幕。
- **稍后再看修复**：改用 `/x/v2/history/toview?pn=&ps=`。
- **观看进度上报（历史心跳）**：播放中约每 15 秒 + 停止/结束时 POST `/x/click-interface/web/heartbeat`（bvid/cid/aid/played_time/real_played_time/csrf=bili_jct），
  已实测 B 站观看历史会出现该视频并同步进度。设置 → 播放 →「上报观看进度」可关闭（默认开）。
- **退出登录服务端注销**：点「退出登录」时先 POST `passport.bilibili.com/login/exit/v2`（biliCSRF=bili_jct）再清本地 Cookie。
- **状态栏精简**：右上角只显示昵称（未登录显示「未登录」）。
- **清晰度选项精简**：详情页清晰度按当前视频实际流给出，1080P60/1080P+/1080P 合并为一个「1080P」（选 116→112→80 实际支持的最高档）；
  8K / 杜比视界 / HDR / 4K 逐个列出；有 1080P 及以上时不显示更低档；最高不足 1080P 时只显示支持的最高一档。设置里的默认清晰度同步精简。
- **封面加载修复**：列表封面由插件先并发下载到本地缓存 `addon_data/<id>/cache/thumbs/`（`@320w_180h_1c.jpg` 小图，最多等 1.2 秒，其余后台继续），
  ListItem 指向本地文件；详情页海报也缓存到本地（480×270）。

### 0.2.0

- **无限下滑**：列表不再有「下一页/换一批」。首屏加载「整屏 + 预加载一行」，焦点每进入最后一行就自动再加载一行
  （桌面 6 列 × 4 行 = 24 张 + 预加载 6 张；电视 6 列 × 3 行 = 18 张 + 预加载 6 张）。推荐/热门/分区/搜索/收藏夹/历史/追番/UP 主都适用。
- **密度**：桌面 6×4 填满；电视从 4×2 提升到 6×3（与桌面同为 6 列），正好填满内容区。
- **清晰度动态化**：详情页「清晰度」按当前视频实际提供的流列出选项，「自动」= 视频提供的最高清晰度（8K 优先；杜比视界仅在没有其它可选时使用）。
- **速度优化**：
  - HTTP 长连接复用（同域名后续请求 ~0.1–0.3s，省去每次 TLS 握手）；内存缓存 view / season / related，返回栏目有 5 分钟缓存。
  - 列表封面使用 B 站图片缩放后缀（`@320w_180h_1c.jpg`，约 10–20 KB）。
  - 起播只做 1 次 playurl 请求 + 写本地 MPD；mp4 兜底改为失败时懒加载；弹幕下载/转换、字幕下载改到 service 在视频起播后进行。
  - 状态栏登录信息后台线程刷新，不阻塞首屏。
- **电视模式锁定**：通过菜单「切换界面模式」手动切换后会写入设置固定下来，不会被键鼠/遥控自适应自动切回；
  设置 → 界面 → 界面模式 可改回「自动」。

### 0.1.0

- 首个版本：主窗口（推荐/热门/分区/搜索/我的）、详情页、DASH 播放、弹幕（misaka / 内置 ASS）、字幕、扫码登录、
  收藏夹 / 观看历史 / 稍后再看 / 追番 / UP 主投稿、桌面与电视两套布局。

## 安装

- 方式一（zip）：Kodi → 插件 → 从 zip 文件安装 → 选择 `plugin.video.bili.htpc-<版本>.zip`。
- 方式二（目录）：把 `plugin.video.bili.htpc/` 复制到 Kodi 的 `addons` 目录，重启 Kodi 后在「插件 → 我的插件 → 视频插件 → 哔哩哔哩」里启用。
- 本地 MPD 服务、弹幕/字幕/续播/兜底由 `service.py` 提供，安装或升级后请重启一次 Kodi。
- 推荐安装 `inputstream.adaptive`（Kodi 21 一般已自带）以获得 DASH 1080P 及以上清晰度；`service.misaka.danmaku` 为可选弹幕后端。

## 使用

- 启动：插件 → 我的插件 → 视频插件 → 哔哩哔哩 → 开启（主窗口会单独弹出；关闭后回到插件浏览器）。
- 输入自适应：
  - 连续 5 次鼠标/键盘操作 → 自动切到桌面布局；连续 5 次遥控器方向/OK/返回 → 自动切到电视布局。
  - 设置 → 界面 → 界面模式 可手动固定「电视 / 桌面」，手动固定后不再自动切换。
  - 主窗口右键/菜单键（长按 OK）菜单里也能直接切换界面模式。
- 桌面快捷键（仅桌面布局）：
  `1-6` 切换栏目 · `S` 搜索 · `F` 收藏夹 · `Q` 循环清晰度 · `D` 循环弹幕后端 · `R` 刷新
- 上下文菜单：鼠标右键 / 遥控器菜单键 / 长按 OK。视频条目支持：播放、查看详情、UP 主投稿；分区视图支持按子分区筛选。
- 播放中的按键（Kodi 21 默认行为）：全屏视频按 `Esc` 会回到界面并**继续后台播放**；此时再按 `Esc`（或 `Backspace`/`x`）会停止播放。
- 弹幕与字幕共用 Kodi 唯一一条字幕轨，不能同时显示：弹幕开启时不加载字幕；弹幕选「关闭」时自动加载 B 站字幕。
- 登录：扫码登录（二维码窗口内显示，180 秒有效）；备用：粘贴 Cookie 串（`SESSDATA=...; bili_jct=...`），
  设置 → 账号 里也有 Cookie 粘贴框（启动时校验，通过后写入 `cookies.json` 并清空该设置）。

## 与 misaka 弹幕插件的配合

- 本插件播放时先下载弹幕 → 转成 misaka 约定的 `{"comments":[{"p":"时间,模式,颜色,bili","m":文本}]}` JSON →
  在视频真正开始播放（`onAVStarted`）后通过 `Window(10000).misaka.cmd = {"action":"loadlocal","path":...}` 下发。
- 实测：misaka v0.7.2 在**未配置服务器/Token** 时 `loadlocal` 正常工作（本地弹幕，不访问网络）。
- 因为本插件总是下发本地弹幕，会自动把 misaka 设置里的「自动匹配（auto_match）」关掉，
  避免 misaka 自动匹配失败弹提示或覆盖本地弹幕（可在 misaka 设置里改回，但建议保持关闭）。
- misaka 未安装、被禁用、或 loadlocal 1.5 秒内没有加载出弹幕时，自动回退到内置 ASS 字幕弹幕。

## 设置项（资源 → 插件设置）

- 账号：粘贴 Cookie（备用登录）
- 播放：默认清晰度（自动 / 8K / 杜比视界 / HDR / 4K / 1080P / 720P / 480P / 360P）、
  编码偏好（H.264 / HEVC / AV1）、优先 DASH、自动下一集、续播、弹幕关闭时加载字幕、上报观看进度
- 弹幕：后端（misaka / 内置 ASS / 关闭）、密度上限、内置字号（%）、不透明度（%）、显示顶部/底部、关键词屏蔽
- 界面：界面模式（自动 / 电视 / 桌面）、每页条数
- 网络：超时、重试次数、本地服务端口（默认 54321，占用时自动顺延；同时用于 MPD 与直播 FLV 代理）

## 实现说明与已知限制

- **plugin:// 入口**：Kodi 21 在加载插件目录期间有模态忙碌对话框，直接 `WindowXML.doModal()` 会被拒绝并卡死。
  因此 addon.xml 同时声明了 `xbmc.python.pluginsource`（default.py：调用 `RunScript` 后立即结束空目录）与
  `xbmc.python.script`（script_main.py：等忙碌对话框结束后打开主窗口）。
- **推荐从主页入口 / RunScript 启动**：通过 `RunScript(plugin.video.bili.htpc)` 启动时没有插件目录加载过程，主窗口会直接弹出且关闭后返回主页。
- **可选：在 Estuary 主页放一个直跳磁贴**：修改 Kodi 自带 `skin.estuary` 的 `Home.xml` / `Includes_Home.xml` / `Variables.xml`：
  在「视频」分组中放置一个 `WidgetListSquare` 风格的静态磁贴（`onclick=RunScript(plugin.video.bili.htpc)`、
  `thumb=special://home/addons/plugin.video.bili.htpc/icon.png`）；若媒体源里的远程源导致进入时卡顿，可给 `userdata/sources.xml` 的源补上用本地图片的 `<thumbnail>`。
  系统皮肤文件在 Kodi 升级后可能被覆盖，改动前请备份。
- **观看历史**：`/x/v2/history` 的 `data` 直接是列表（不是 `{list,cursor}`），按 `pn/ps` 翻页。
- **追番接口**：`/pgc/web/follow/list` 实测返回 `-400`，改用 `/x/space/bangumi/follow/list?vmid=<mid>&type=1&follow_status=0`（需登录）。
- **弹幕 XML**：`Content-Encoding: deflate` 但为 raw deflate，`zlib.decompress(body, -15)` 解压。
- **DASH**：`manifest_headers` 与 `stream_headers` 都设置；`manifest_type=mpd` 保留（Kodi 21 会打弃用警告但可用）。
  实测本机可硬解 8K HEVC；非 HDR 屏上 HDR/杜比视界可能偏色，可在详情页「清晰度」里改选 4K/1080P。
- **直播**：仅支持 HLS / FLV；FLV 通过本地代理播放。直播暂无弹幕/字幕，仅 FLV 的场景依赖本地端口服务运行。
- **未实现**：投币/点赞/收藏/关注/发弹幕/评论/稍后再看的添加与移除等写操作（仅实现了观看进度心跳与退出登录服务端注销）。
- **未验证**：Android TV 真机、自动下一集整集跑通、粘贴 Cookie 登录、UP 主投稿匿名降级 UI。

## 许可证 / License

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)

- 本插件原创代码：**MIT + No Capture License 1.1（MITNC-1.1，SPDX: `LicenseRef-MITNC-1.1`）**，
  来源 <https://github.com/the-shop/mitnc>，全文见 [`LICENSE`](LICENSE)。
  这是 source-available（非 OSI 开源）许可：授予 MIT 式的使用、修改、分发、商用等权利，但对「捕获公开知识后限制公众研究 / VIP 门控」的 AI 实验室及其关联方排除授权并保留文本与数据挖掘权；
  普通个人、公司、研究者与开源项目不受影响。GitHub 会将其识别为 `Other`。MITNC-1.0 已被上游冻结（针对特定公司），本项目采用当前维护的 1.1。
- 内嵌的二维码库 **segno** 采用 BSD 3-Clause 许可，版权与许可全文见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)，
  以源码分发时其版权头保留在 `resources/lib/segno/*.py` 中；本项目未包含任何第三方 GPL/AGPL 代码，与 MITNC-1.1 不冲突。
- 源文件头部带有 `SPDX-License-Identifier: LicenseRef-MITNC-1.1` 与 `Rights-Reserved` 两行声明。

## 免责声明

本项目是非官方客户端，与哔哩哔哩（bilibili）无任何关联。项目不修改 B 站服务端数据（除播放进度心跳与退出登录外不发送写请求），
不包含任何账号凭据；登录 Cookie 仅保存在本机 Kodi 用户目录。使用本插件产生的任何后果由使用者自行承担。
