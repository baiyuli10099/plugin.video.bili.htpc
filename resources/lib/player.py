# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""播放：DASH 解析 → MPD → ISA；mp4 兜底（失败时懒加载）；弹幕/字幕由 service 在起播后准备。"""

import json
import os
import re
import time
import urllib.parse
import xml.sax.saxutils as saxutils

import xbmc
import xbmcgui

import api
import const
import store
import util


# ---------------------------------------------------------------- settings
def get_qn():
    qn = store.get_int("quality", 0)
    # 旧版设置里的 1080P60/1080P+/720P60 映射到合并后的档位
    qn = {112: 116, 80: 116, 74: 64}.get(qn, qn)
    return 127 if qn == 0 else qn


def get_codec():
    return store.get_int("codec", 0)


def quality_label(qn=None):
    qn = get_qn() if qn is None else qn
    if qn == 127:
        return "自动"
    return const.QN_NAMES.get(qn, str(qn))


def codec_label(codec=None):
    codec = get_codec() if codec is None else codec
    return const.CODEC_NAMES.get(codec, "H.264")


def isa_available():
    try:
        return bool(xbmc.getCondVisibility("System.HasAddon(inputstream.adaptive)"))
    except Exception:
        return False


def mpd_port():
    state = store.load_state()
    return util.to_int(state.get("mpd_port"), 0) or store.get_int("mpd_port", 54321)


# ---------------------------------------------------------------- DASH
def _codec_id(item):
    codecid = util.to_int(item.get("codecid"), -1)
    if codecid in (7, 12, 13):
        return codecid
    codecs = (item.get("codecs") or "").lower()
    if codecs.startswith("avc"):
        return 7
    if codecs.startswith(("hvc", "hev")):
        return 12
    if codecs.startswith("av01"):
        return 13
    return codecid


def select_video(dash, qn, codec_pref=0):
    videos = [
        v for v in (dash.get("video") or [])
        if v.get("baseUrl") and (v.get("SegmentBase") or {})
    ]
    if not videos:
        return None
    avail = sorted(set(util.to_int(v.get("id"), 0) for v in videos))
    if qn in (0, 127):
        # 自动：视频实际提供的最高清晰度（8K/HDR/4K…）；杜比视界(126) 仅在无其它可选时使用
        normal = [q for q in avail if q != 126]
        target = max(normal) if normal else max(avail)
    elif qn in avail:
        target = qn
    else:
        lower = [q for q in avail if q <= qn]
        target = max(lower) if lower else min(avail)
    cands = [v for v in videos if util.to_int(v.get("id"), 0) == target]
    pref_order = {0: [7, 12, 13], 1: [12, 7, 13], 2: [13, 7, 12]}.get(codec_pref, [7, 12, 13])

    def rank(item):
        cid = _codec_id(item)
        return pref_order.index(cid) if cid in pref_order else 99

    cands.sort(key=rank)
    return cands[0]


def select_audio(dash):
    audios = [
        a for a in (dash.get("audio") or [])
        if a.get("baseUrl") and (a.get("SegmentBase") or {})
    ]
    if not audios:
        return None
    audios.sort(key=lambda a: util.to_int(a.get("bandwidth"), 0), reverse=True)
    return audios[0]


def fetch_quality_choices(ep):
    """返回当前视频（当前账号）实际可选的 [(value_qn, 显示名)]（不含「自动」）。

    显示规则（用户要求）：
    - 1080P 家族（1080P60 / 1080P+ / 1080P）合并成一个「1080P」选项，
      选中后按 116→112→80 的顺序取账户/视频实际支持的最高一档；
    - 8K / 杜比视界 / HDR / 4K 逐个列出（名称取自接口 accept_description）；
    - 视频支持 1080P 及以上时，不显示 1080P 以下的选项；
    - 视频最高不足 1080P 时，只显示支持的最高一档，不显示更低档。
    """
    client = api.get_client()
    try:
        if ep.get("is_pgc") and ep.get("ep_id"):
            data = client.pgc_playurl(ep.get("ep_id"), qn=127, fnval=4048)
        else:
            data = client.playurl(ep.get("bvid"), ep.get("cid"), qn=127, fnval=4048)
    except Exception as e:
        util.log("fetch_quality_choices failed: %s" % e, xbmc.LOGWARNING)
        return []
    dash = data.get("dash") or {}
    stream_ids = set(util.to_int(v.get("id"), 0) for v in (dash.get("video") or []))
    stream_ids.discard(0)
    qs = data.get("accept_quality") or []
    ds = data.get("accept_description") or []
    name_map = {}
    for i, qn in enumerate(qs):
        qn = util.to_int(qn, 0)
        if qn:
            desc = util.clean_text(ds[i]) if i < len(ds) else ""
            name_map[qn] = desc or const.QN_NAMES.get(qn, str(qn))
    if not stream_ids:
        stream_ids = set(name_map.keys())
    if not stream_ids:
        return []
    avail = sorted(stream_ids, reverse=True)
    out = []
    # 高于 1080P 的档位逐个列出（8K / 杜比视界 / HDR / 4K）
    for qn in (127, 126, 125, 120):
        if qn in stream_ids:
            out.append((qn, name_map.get(qn) or const.QN_NAMES.get(qn, str(qn))))
    has_1080 = any(q in (116, 112, 80) for q in stream_ids)
    if has_1080:
        out.append((116, "1080P"))
    elif not out:
        # 最高不足 1080P：只显示支持的最高一档
        top = avail[0]
        out.append((top, name_map.get(top) or const.QN_NAMES.get(top, str(top))))
    return out


def _escape_attr(value):
    return saxutils.escape(str(value), {'"': "&quot;"})


def _representation(item, kind):
    segment = item.get("SegmentBase") or {}
    attrs = [
        ("id", str(item.get("id", "0"))),
        ("bandwidth", str(util.to_int(item.get("bandwidth"), 0))),
    ]
    if kind == "video":
        attrs.extend([
            ("width", str(util.to_int(item.get("width"), 0))),
            ("height", str(util.to_int(item.get("height"), 0))),
        ])
        if item.get("codecs"):
            attrs.append(("codecs", item["codecs"]))
        frame_rate = item.get("frameRate") or item.get("frame_rate")
        if frame_rate:
            attrs.append(("frameRate", str(frame_rate)))
    else:
        if item.get("codecs"):
            attrs.append(("codecs", item["codecs"]))
        sample_rate = item.get("audioSamplingRate") or item.get("audio_sampling_rate")
        if sample_rate:
            attrs.append(("audioSamplingRate", str(sample_rate)))
    attr_text = " ".join('%s="%s"' % (k, _escape_attr(v)) for k, v in attrs)
    return "\n".join([
        "      <Representation %s>" % attr_text,
        "        <BaseURL>%s</BaseURL>" % saxutils.escape(str(item.get("baseUrl", ""))),
        '        <SegmentBase indexRange="%s">' % _escape_attr(segment.get("indexRange", "")),
        '          <Initialization range="%s"/>' % _escape_attr(segment.get("Initialization", "")),
        "        </SegmentBase>",
        "      </Representation>",
    ])


def build_mpd(duration, video, audio):
    duration_text = util.iso_duration(duration)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"',
        '     mediaPresentationDuration="%s"' % duration_text,
        '     minBufferTime="PT1.5S"',
        '     profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">',
        '  <Period id="0" duration="%s">' % duration_text,
        '    <AdaptationSet id="0" contentType="video" mimeType="video/mp4"',
        '                   segmentAlignment="true" startWithSAP="1"',
        '                   maxWidth="%s" maxHeight="%s">'
        % (util.to_int(video.get("width"), 0), util.to_int(video.get("height"), 0)),
        _representation(video, "video"),
        "    </AdaptationSet>",
        '    <AdaptationSet id="1" contentType="audio" mimeType="audio/mp4"',
        '                   segmentAlignment="true" lang="und">',
        _representation(audio, "audio"),
        "    </AdaptationSet>",
        "  </Period>",
        "</MPD>",
        "",
    ]
    return "\n".join(lines)


def headers_prop():
    """ISA 请求头格式：名称=URL编码值&名称2=URL编码值"""
    return "User-Agent=%s&Referer=%s" % (
        urllib.parse.quote(const.USER_AGENT, safe=""),
        urllib.parse.quote(const.REFERER, safe=""),
    )


# ---------------------------------------------------------------- subtitle
def _srt_time(seconds):
    ms = int(round(max(0.0, float(seconds)) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def subtitle_srt(client, bvid, cid, out_path):
    try:
        data = client.player_v2(bvid, cid)
        subs = ((data.get("subtitle") or {}).get("subtitles")) or []
        if not subs:
            return ""
        pick = None
        for sub in subs:
            if sub.get("lan") in ("ai-zh", "zh-Hans", "zh-CN", "zh"):
                pick = sub
                break
        if pick is None:
            pick = subs[0]
        url = util.https_url(pick.get("subtitle_url") or "")
        if not url:
            return ""
        body = client.request(url, referer=const.REFERER, raw=True, with_cookies=False)
        obj = json.loads(body.decode("utf-8", "replace"))
        lines = obj.get("body") or []
        if not lines:
            return ""
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            idx = 0
            for line in lines:
                content = util.clean_text(line.get("content") or "")
                if not content:
                    continue
                idx += 1
                f.write("%d\n%s --> %s\n%s\n\n" % (
                    idx, _srt_time(line.get("from", 0)), _srt_time(line.get("to", 0)), content
                ))
        return out_path if idx else ""
    except Exception as e:
        util.log("subtitle_srt failed: %s" % e, xbmc.LOGWARNING)
        return ""


# ---------------------------------------------------------------- playback
def progress_key(ep):
    if ep.get("is_pgc") and ep.get("ep_id"):
        return "ep:%s" % ep.get("ep_id")
    return "cid:%s" % ep.get("cid")


def _make_listitem(title, cover, duration, mode, isa_headers=None):
    li = xbmcgui.ListItem(label=title)
    try:
        art = {}
        if cover:
            art["thumb"] = cover
            art["poster"] = cover
        if art:
            li.setArt(art)
        tag = li.getVideoInfoTag()
        tag.setTitle(title)
        tag.setMediaType("video")
        if duration:
            tag.setDuration(int(duration))
    except Exception:
        pass
    li.setContentLookup(False)
    if mode == "dash":
        li.setMimeType("application/dash+xml")
        li.setProperty("inputstream", "inputstream.adaptive")
        li.setProperty("inputstream.adaptive.manifest_type", "mpd")
        if isa_headers:
            li.setProperty("inputstream.adaptive.manifest_headers", isa_headers)
            li.setProperty("inputstream.adaptive.stream_headers", isa_headers)
    else:
        li.setMimeType("video/mp4")
    return li


def disable_misaka_auto_match():
    try:
        import xbmcaddon
        misaka = xbmcaddon.Addon("service.misaka.danmaku")
        if str(misaka.getSetting("auto_match")).strip().lower() != "false":
            misaka.setSetting("auto_match", "false")
            util.log("misaka auto_match disabled (danmaku is loaded locally by bili.htpc)")
    except Exception as e:
        util.log("disable misaka auto_match failed: %s" % e, xbmc.LOGWARNING)


def play_episode(ep, playlist=None, index=None):
    """解析并播放一集。ep: {bvid,cid,ep_id,title,cover,is_pgc,duration}。返回 (ok, err)。

    只做一次 playurl 请求 + 写本地 MPD；mp4 兜底、弹幕、字幕都交给 service 在起播后处理。
    """
    client = api.get_client()
    title = ep.get("title") or "哔哩哔哩"
    is_pgc = bool(ep.get("is_pgc") and ep.get("ep_id"))
    qn = get_qn()
    prefer_dash = store.get_bool("prefer_dash", True) and isa_available()
    store.ensure_dirs()
    t0 = time.time()

    data = None
    dash = None
    if prefer_dash:
        try:
            if is_pgc:
                data = client.pgc_playurl(ep.get("ep_id"), qn=qn, fnval=4048)
            else:
                data = client.playurl(ep.get("bvid"), ep.get("cid"), qn=qn, fnval=4048)
            dash = data.get("dash") or {}
        except api.ApiError as e:
            util.log("dash playurl failed: %s" % e, xbmc.LOGWARNING)
            data = None
            dash = {}
    util.log("playurl took %.2fs" % (time.time() - t0))

    mode = "dash"
    manifest_url = ""
    video = None
    audio = None
    duration_sec = util.to_int(ep.get("duration"), 0)
    token = ""
    mp4_url = ""

    if dash:
        video = select_video(dash, qn, get_codec())
        audio = select_audio(dash)
        if video and audio:
            duration_sec = int(util.to_int(data.get("timelength"), 0) / 1000) or duration_sec
            if duration_sec <= 0:
                duration_sec = util.to_int(dash.get("duration"), 0)
            mpd_xml = build_mpd(duration_sec, video, audio)
            util.log("video stream: id=%s %sx%s %s bw=%s audio=%s" % (
                video.get("id"), video.get("width"), video.get("height"),
                video.get("codecs"), video.get("bandwidth"), audio.get("bandwidth"),
            ))
            raw_token = "%s_%s_%d" % (
                ep.get("bvid") or ("ep%s" % ep.get("ep_id")), ep.get("cid"), int(time.time())
            )
            token = re.sub(r"[^A-Za-z0-9_]", "_", raw_token)
            mpd_name = "manifest_%s.mpd" % token
            try:
                with open(os.path.join(store.MPD_DIR, mpd_name), "w", encoding="utf-8") as f:
                    f.write(mpd_xml)
                manifest_url = "http://127.0.0.1:%d/%s" % (mpd_port(), mpd_name)
            except Exception as e:
                util.log("write mpd failed: %s" % e, xbmc.LOGWARNING)
                manifest_url = ""
        else:
            dash = None

    if not manifest_url:
        # 不走 DASH：需要 mp4 直链（仅此时才请求）
        mode = "mp4"
        try:
            if is_pgc:
                mp4 = client.pgc_playurl_mp4(ep.get("ep_id"))
            else:
                mp4 = client.playurl_mp4(ep.get("bvid"), ep.get("cid"))
            durl = mp4.get("durl") or []
            if durl:
                mp4_url = durl[0].get("url") or ""
        except Exception as e:
            util.log("mp4 playurl failed: %s" % e, xbmc.LOGWARNING)
        if not mp4_url:
            return False, "没有获取到可播放的地址（可能需要登录或大会员）"

    # 续播
    key = progress_key(ep)
    resume = 0
    if store.get_bool("resume", True):
        prog = store.get_progress(key)
        if prog and prog.get("pos", 0) > 5:
            total = util.to_int(prog.get("total"), 0) or duration_sec
            if not total or prog.get("pos", 0) < total - 10:
                resume = util.to_int(prog.get("pos"), 0)

    backend = const.DANMAKU_BACKENDS.get(store.get_int("danmaku_backend", 0), "misaka")
    if backend == "misaka":
        disable_misaka_auto_match()

    pending = {
        "ts": time.time(),
        "token": token,
        "mode": mode,
        "manifest_url": manifest_url,
        "fallback_url": mp4_url,
        "fallback_used": False,
        "danmaku_backend": backend,
        "subtitle_enabled": store.get_bool("subtitle", True),
        "vw": util.to_int(video.get("width"), 1920) if video else 1920,
        "vh": util.to_int(video.get("height"), 1080) if video else 1080,
        "resume": resume,
        "cid": ep.get("cid"),
        "bvid": ep.get("bvid"),
        "aid": ep.get("aid"),
        "ep_id": ep.get("ep_id"),
        "title": title,
        "cover": ep.get("cover") or "",
        "duration": duration_sec,
        "is_pgc": is_pgc,
        "progress_key": key,
        "playlist": playlist or [],
        "playlist_index": index if index is not None else -1,
    }
    store.write_pending(pending)
    store.update_state(last_played={
        "bvid": ep.get("bvid"), "cid": ep.get("cid"), "ep_id": ep.get("ep_id"),
        "title": title, "ts": int(time.time()),
    })

    url = manifest_url if mode == "dash" else mp4_url
    li = _make_listitem(title, ep.get("cover") or "", duration_sec, mode, headers_prop())
    util.log("play title=%r mode=%s qn=%s total=%.2fs url=%s" % (
        title, mode, qn, time.time() - t0, url.split("?")[0][:140]))
    try:
        player = xbmc.Player()
        if resume > 0:
            player.play(url, li, False, int(resume))
        else:
            player.play(url, li)
    except Exception as e:
        util.log("player.play failed: %s" % e, xbmc.LOGERROR)
        return False, "启动播放失败：%s" % e
    return True, ""


def fetch_fallback_url(pending):
    """DASH 失败时才请求 mp4 直链（懒加载，避免每次起播多一次请求）。"""
    client = api.get_client()
    url = ""
    try:
        if pending.get("is_pgc") and pending.get("ep_id"):
            mp4 = client.pgc_playurl_mp4(pending.get("ep_id"))
        else:
            mp4 = client.playurl_mp4(pending.get("bvid"), pending.get("cid"))
        durl = mp4.get("durl") or []
        if durl:
            url = durl[0].get("url") or ""
    except Exception as e:
        util.log("fallback playurl failed: %s" % e, xbmc.LOGWARNING)
    if url:
        updated = dict(pending)
        updated["fallback_url"] = url
        store.write_pending(updated)
    return url


def play_fallback(pending, resume=None):
    """DASH 失败时用 mp4 直链重播（不带头，实测 B 站 mp4 直链可裸连）。"""
    url = pending.get("fallback_url") or fetch_fallback_url(pending)
    if not url:
        return False
    title = pending.get("title") or "哔哩哔哩"
    duration = util.to_int(pending.get("duration"), 0)
    if resume is None:
        resume = util.to_int(pending.get("resume"), 0)
    pending = dict(pending)
    pending.update({
        "mode": "mp4",
        "fallback_url": url,
        "fallback_used": True,
        "ts": time.time(),
        "resume": resume,
    })
    store.write_pending(pending)
    li = _make_listitem(title, pending.get("cover") or "", duration, "mp4")
    util.log("fallback to mp4: %s" % url.split("?")[0][:120])
    try:
        player = xbmc.Player()
        if resume > 0:
            player.play(url, li, False, int(resume))
        else:
            player.play(url, li)
        return True
    except Exception as e:
        util.log("fallback play failed: %s" % e, xbmc.LOGERROR)
        return False


def play_bvid(bvid, cid=None, title=None, cover=None):
    """快速播放：取 view 的第一个分 P（或指定 cid）。"""
    client = api.get_client()
    try:
        data = client.view(bvid)
    except api.ApiError as e:
        return False, str(e)
    pages = data.get("pages") or []
    if not pages:
        return False, "没有找到分 P 信息"
    page = pages[0]
    if cid:
        for p in pages:
            if util.to_int(p.get("cid")) == util.to_int(cid):
                page = p
                break
    ep = {
        "bvid": bvid,
        "cid": page.get("cid"),
        "aid": data.get("aid"),
        "ep_id": None,
        "title": title or (page.get("part") if len(pages) > 1 else data.get("title")) or data.get("title"),
        "cover": cover or util.https_url(data.get("pic") or ""),
        "is_pgc": False,
        "duration": util.to_int(page.get("duration"), 0) or util.to_int(data.get("duration"), 0),
    }
    playlist = [
        {
            "bvid": bvid, "cid": p.get("cid"), "aid": data.get("aid"), "ep_id": None, "is_pgc": False,
            "title": p.get("part") or data.get("title"),
            "cover": ep["cover"], "duration": util.to_int(p.get("duration"), 0),
        }
        for p in pages
    ] if len(pages) > 1 else None
    index = None
    if playlist:
        for i, p in enumerate(pages):
            if util.to_int(p.get("cid")) == util.to_int(page.get("cid")):
                index = i
                break
    return play_episode(ep, playlist=playlist, index=index)


# ---------------------------------------------------------------- live
def pick_live_url(play_data):
    """从 getRoomPlayInfo 的 stream 列表里选一路流：优先 HLS(ts/fmp4)，没有 HLS 时用 FLV
    （FLV 由本地代理补 Referer 头）；直播统一优先 H.264(avc)，实测部分 HEVC 直播流 Kodi 无法解码。"""
    streams = ((play_data.get("playurl_info") or {}).get("playurl") or {}).get("stream") or []
    cands = []
    for st in streams:
        proto = st.get("protocol_name") or ""
        for fm in (st.get("format") or []):
            fmt = fm.get("format_name") or ""
            for cd in (fm.get("codec") or []):
                infos = cd.get("url_info") or []
                base = cd.get("base_url") or ""
                if not infos or not base:
                    continue
                ui = infos[0]
                url = (ui.get("host") or "") + base + (ui.get("extra") or "")
                if not url.startswith("http"):
                    continue
                cands.append({
                    "protocol": proto, "format": fmt, "codec": cd.get("codec_name") or "",
                    "qn": util.to_int(cd.get("current_qn"), 0), "url": url,
                })
    if not cands:
        return None

    def rank(c):
        proto_rank = 0 if c["protocol"] == "http_hls" else (1 if c["protocol"] == "http_stream" else 5)
        fmt_rank = {"ts": 0, "fmp4": 1, "flv": 2}.get(c["format"], 5)
        codec_rank = 0 if c["codec"] == "avc" else (1 if c["codec"] == "hevc" else 2)
        return (proto_rank, fmt_rank, codec_rank, -c["qn"])

    cands.sort(key=rank)
    return cands[0]


def play_live(room):
    """播放直播间。room: {roomid, title, uname, cover}。返回 (ok, err)。"""
    room_id = util.to_int(room.get("roomid"), 0)
    title = room.get("title") or room.get("uname") or "直播"
    if not room_id:
        return False, "缺少房间号"
    client = api.get_client()
    try:
        data = client.live_playinfo(room_id)
    except api.ApiError as e:
        return False, str(e)
    if util.to_int(data.get("live_status"), 0) != 1:
        return False, "主播未开播"
    pick = pick_live_url(data)
    if not pick:
        return False, "没有获取到直播流地址"
    url = pick["url"]
    is_hls = pick["format"] in ("ts", "fmp4")
    play_url = url
    if not is_hls:
        # FLV 必须带 Referer/UA：走本地 HTTP 代理补请求头，Kodi 直接播放代理地址
        play_url = "http://127.0.0.1:%d/live.flv?url=%s" % (
            mpd_port(), urllib.parse.quote(url, safe=""))
    li = xbmcgui.ListItem(label=title)
    try:
        art = {}
        cover = room.get("cover") or ""
        if cover:
            art["thumb"] = cover
            art["poster"] = cover
        if art:
            li.setArt(art)
        tag = li.getVideoInfoTag()
        tag.setTitle(title)
        tag.setMediaType("video")
        if room.get("uname"):
            tag.setPlot("UP：%s" % room.get("uname"))
    except Exception:
        pass
    li.setContentLookup(False)
    if is_hls:
        if isa_available():
            li.setMimeType("application/vnd.apple.mpegurl")
            li.setProperty("inputstream", "inputstream.adaptive")
            hdr = "User-Agent=%s&Referer=%s" % (
                urllib.parse.quote(const.USER_AGENT, safe=""),
                urllib.parse.quote("https://live.bilibili.com/", safe=""),
            )
            li.setProperty("inputstream.adaptive.manifest_headers", hdr)
            li.setProperty("inputstream.adaptive.stream_headers", hdr)
    else:
        li.setMimeType("video/x-flv")
    util.log("live play room=%s title=%r proto=%s fmt=%s codec=%s url=%s" % (
        room_id, title, pick["protocol"], pick["format"], pick["codec"],
        (url.split("?")[0][-70:] if is_hls else "local-flv-proxy")))
    try:
        xbmc.Player().play(play_url, li)
    except Exception as e:
        util.log("live play failed: %s" % e, xbmc.LOGERROR)
        return False, "启动直播失败：%s" % e
    return True, ""
