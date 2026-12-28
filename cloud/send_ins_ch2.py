# -*- coding: utf-8 -*-
"""수급방(채널2)에 '코스닥 기관 5일 순매수 상위 20' 그림을 올린다 (2026-12-09 사용자: 수급방에 액티브 ETF 글 대신 기관 수급 상위).

수급방에는 이 저장소의 봇2(TELEGRAM_TOKEN2)만 올릴 수 있다. 그림은 NCP admin_morning.py 가 07:46 에 만들어 워커에 보관해 둔다
(POST /api/ingest/chanphoto {channel:'supply'} -> 워커 D1). 이 스크립트가 07:48, 08:10, 08:40 KST 에 워커에서 가져와(claim) 봇2 로 올리고 결과를 알린다(done).
워커가 한 번에 한 실행만 가져가게 하므로 실행이 겹치거나 다시 돌아도 같은 날 한 번만 올라간다.

모드 (환경 변수 INS_MODE)
  send     (기본) 가져가서 수급방(TELEGRAM_CHAT_ID2)에 올린다. 주말, 휴장일은 건너뛴다.
  dm_test  점검: 오늘 보관된 그림을 내 DM(TELEGRAM_DM_ID)으로만 보낸다. 가져가지 않고(상태 안 바뀜) 방에는 안 나간다.
  check    읽기만: 보관 상태와 그림 모양, 봇2 의 수급방 권한(getChat, getChatMember)을 본다. 방에는 아무것도 올리지 않고 상태도 안 바꾼다.
           끊김 확인(find_sent)도 점검한다: 내 DM 에 확인용 글을 소리 없이 보냈다가 바로 지운다(2026-12-24).

  (환경 변수 INS_WAIT=1 이면 send 모드에서 보관이 아직 없을 때 KST 08:35 까지 30초마다 다시 본다. 매일 07:05 에 깨워지는 daily.yml 의 ins 잡이 쓴다, 2026-12-11)
  (환경 변수 INS_CHANNEL=supply_frgn 이면 외국인 상위 20 그림(워커 보관 키 supply_frgn)을 같은 방식으로 올린다. 없으면 supply(기관). 2026-12-17 사용자 '수급방에 외국인 나오게'.
   supply_kospi, supply_kospi_frgn 이면 코스피 기관, 외국인 상위 20. 2026-12-22 사용자 '코스피도 만들어서 똑같이 올려')
보내는 도중 연결이 끊겨 갔는지 모를 때(2026-12-24 07:06 에 코스닥 기관 그림이 이렇게 빠졌다): find_sent() 가 글 번호로 정말 올라갔는지 보고,
안 올라갔으면 같은 실행에서 다시 올린다. 확인하지 못했을 때만 예전처럼 멈추고 알린다(같은 그림이 두 번 올라가지 않게).
끝 코드: 0 = 할 일 없음 또는 올림, 1 = 사람이 봐야 함(못 올림, 갔는지 모름, 08:35 이후인데 보관이 없음, 설정 없음). 1 이면 내 DM 에도 한 줄(TELEGRAM_DM_ID 가 있을 때).
비밀 값(토큰)은 로그, 워커 보고, DM 어디에도 찍지 않는다(찍을 글은 safe() 로 가린다).
"""
from __future__ import annotations

import base64
import datetime as dt
import os
import re
import struct
import sys
import time

import requests

CHANNELS = {"supply": "기관 상위 20", "supply_ins2": "기관 2일 상위 20", "supply_frgn": "외국인 상위 20",
            "supply_kospi": "코스피 기관 상위 20", "supply_kospi_frgn": "코스피 외국인 상위 20"}   # 워커 보관 키 -> 알림에 쓰는 이름. INS_CHANNEL 로 고른다(기본 supply)
UA = "etf-reports-ins-ch2/1"
KST = dt.timezone(dt.timedelta(hours=9))
FINAL_MIN = 8 * 60 + 35          # KST 08:35 이후에도 보관이 없으면 사람이 봐야 한다
LEASE_SEC = 300
POLL_SEC = 30                    # INS_WAIT 모드: 보관이 생겼는지 다시 보는 간격(보관이 없을 때 claim 은 읽기만 한다)
WAIT_MAX_POLLS = 400             # 시계가 이상해도 끝나게 하는 상한(08:35 까지 30초 간격이면 약 180번)
SEND_TRIES = 3                   # 분명히 안 갔을 때(429, 연결 전 실패, 끊겼지만 안 올라간 것을 확인) 한 실행 안에서 최대 시도
CHECK_WAIT_SEC = 15              # 연결이 끊긴 뒤 글이 늦게 붙을 수 있어 이만큼 기다렸다가 확인한다
CHECK_AGAIN_SEC = 20             # 안 올라간 것으로 보여도 이만큼 더 기다려 한 번 더 본다. 두 번 다 없을 때만 다시 올린다
CHECK_BACK = 20                  # 확인용 글 번호에서 거꾸로 이만큼까지 본다
CHECK_OLD = 2                    # 이번보다 먼저 올린 봇 그림이 이만큼 나오면 멈춘다(하나는 누가 옛 그림을 방에 다시 옮긴 것일 수 있다)
CHECK_HTTP = (5, 15)             # 확인할 때 쓰는 연결, 응답 제한(초). 임대(LEASE_SEC) 안에 끝나게 짧게 둔다
PNG_MAX = 10 * 1024 * 1024
CAPTION_MAX = 1024


def kst_now() -> dt.datetime:
    return dt.datetime.now(KST)


def log(m: str) -> None:
    print(f"[{kst_now():%H:%M:%S}] {safe(m)}", flush=True)


_SECRETS: list[str] = []


def safe(s) -> str:
    """로그, 보고, DM 에 나갈 글에서 비밀을 가린다(봇 토큰 꼴, 이 실행이 아는 비밀 값)."""
    t = str(s)
    for v in _SECRETS:
        if v and len(v) >= 6:
            t = t.replace(v, "***")
    return re.sub(r"\d{6,}:[A-Za-z0-9_-]{20,}", "***", t)


class Cfg:
    def __init__(self, env):
        g = lambda k: (env.get(k) or "").strip()      # noqa: E731
        self.base = g("DASHBOARD_URL").rstrip("/")
        self.wtok = g("DASHBOARD_TOKEN")
        self.tok = g("TELEGRAM_TOKEN2")
        self.chat = g("TELEGRAM_CHAT_ID2")
        self.dm = g("TELEGRAM_DM_ID")
        self.mode = (g("INS_MODE") or "send").lower()
        self.final = g("INS_FINAL").lower() in ("1", "true", "yes")
        self.wait = g("INS_WAIT").lower() in ("1", "true", "yes")
        self.channel = g("INS_CHANNEL") or "supply"
        self.what = CHANNELS.get(self.channel, "")
        _SECRETS[:] = [self.wtok, self.tok]


# ── 워커 ────────────────────────────────────────────────────────────────
def worker(cfg: Cfg, http, method: str, path: str, body=None, tries: int = 3, sleep=time.sleep):
    """(상태코드, JSON 또는 None). 연결 실패, 5xx 는 tries 번까지 다시 해 본다(claim 도 안전: 이미 가져갔으면 busy 로 돌아올 뿐)."""
    last = (0, None)
    for i in range(tries):
        try:
            r = http.request(method, cfg.base + path, json=body, headers={"X-Ingest-Token": cfg.wtok, "User-Agent": UA}, timeout=(10, 40))
            try:
                j = r.json()
            except Exception:  # noqa: BLE001
                j = None
            last = (r.status_code, j if isinstance(j, dict) else None)
            if r.status_code < 500:
                return last
            log(f"워커 {method} {path.split('?')[0]} HTTP {r.status_code}")
        except Exception as ex:  # noqa: BLE001
            log(f"워커 {method} {path.split('?')[0]} 연결 오류 {type(ex).__name__}")
            last = (0, None)
        if i + 1 < tries:
            sleep(3 * (i + 1))
    return last


# ── 텔레그램 ────────────────────────────────────────────────────────────
def png_info(png: bytes):
    """(폭, 높이) 또는 None. PNG 머리(IHDR)만 읽는다."""
    if len(png) >= 24 and png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR":
        return struct.unpack(">II", png[16:24])
    return None


def photo_ok(png: bytes) -> bool:
    """sendPhoto 한도: 폭+높이 10000 이하, 가로세로 비 20 이하, 10MB 이하. 넘으면 문서로 보낸다."""
    wh = png_info(png)
    if not wh or len(png) > PNG_MAX:
        return False
    w, h = wh
    return w > 0 and h > 0 and w + h <= 10000 and max(w, h) / min(w, h) <= 20


def never_sent(ex: BaseException) -> bool:
    """연결을 맺기도 전에 난 오류(이름 풀이 실패, 연결 거절, 연결 시간 초과)인지. 요청 본문이 나가기 전이라 분명히 안 갔다.
    requests 는 이런 오류를 ConnectionError(MaxRetryError(reason=...)) 로 감싼다. 보낸 뒤 끊김(RemoteDisconnected 등)은 여기 해당하지 않는다."""
    if isinstance(ex, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(ex, requests.exceptions.ConnectionError):
        return False
    from urllib3.exceptions import ConnectTimeoutError, NewConnectionError    # 이름 풀이 실패(NameResolutionError)는 NewConnectionError 의 하위
    names = (NewConnectionError, ConnectTimeoutError)
    cur = ex.args[0] if ex.args else None
    for _ in range(4):
        reason = getattr(cur, "reason", None)
        if reason is None:
            break
        cur = reason
    return isinstance(cur, names)


def classify_tg(status: int, body, exc: Exception | None):
    """텔레그램 한 번 호출 결과를 가른다. ('sent', message_id) | ('fail', 까닭, 기다릴 초 또는 None) | ('unknown', 까닭)
    sent: 200 이고 ok. fail: 분명히 안 갔다(4xx 거절, 429, 연결도 못 한 시간 초과). unknown: 5xx, 응답을 못 읽음, 보낸 뒤 끊김(갔을 수 있음)."""
    if exc is not None:
        if never_sent(exc):
            return ("fail", f"연결을 못 맺음(보내기 전, {type(exc).__name__})", 10)
        return ("unknown", f"연결 오류 {type(exc).__name__}")
    desc = ""
    retry = None
    if isinstance(body, dict):
        desc = str(body.get("description") or "")[:200]
        retry = (body.get("parameters") or {}).get("retry_after") if isinstance(body.get("parameters"), dict) else None
    if status == 200:
        if isinstance(body, dict) and body.get("ok") and isinstance(body.get("result"), dict):
            return ("sent", body["result"].get("message_id"))
        return ("unknown", "200 인데 응답이 이상함")
    if status == 429:
        return ("fail", f"429 {desc}", int(retry) if isinstance(retry, int) else 20)
    if 400 <= status < 500:
        return ("fail", f"{status} {desc}", None)
    return ("unknown", f"HTTP {status} {desc}".strip())


def tg_call(cfg: Cfg, http, method: str, data: dict, files=None, wait=(10, 60)):
    """(상태코드, JSON 또는 None, 예외 또는 None). 토큰이 든 주소는 밖으로 안 새게 예외 글도 safe() 로만 쓴다."""
    try:
        r = http.request("POST", f"https://api.telegram.org/bot{cfg.tok}/{method}", data=data, files=files, headers={"User-Agent": UA}, timeout=wait)
        try:
            j = r.json()
        except Exception:  # noqa: BLE001
            j = None
        return r.status_code, j, None
    except Exception as ex:  # noqa: BLE001
        return 0, None, ex


def tg_send_png(cfg: Cfg, http, chat: str, png: bytes, caption: str):
    """그림 한 장. 사진 한도를 넘으면 문서로, 사진이 모양 문제로 거절되면(400 PHOTO_*, IMAGE_*) 문서로 한 번 더. 분류 결과를 돌려준다."""
    cap = caption[:CAPTION_MAX]
    data = {"chat_id": chat}
    if cap.strip():
        data["caption"] = cap
    as_doc = not photo_ok(png)
    for method, field in ((("sendDocument", "document"),) if as_doc else (("sendPhoto", "photo"), ("sendDocument", "document"))):
        st, j, ex = tg_call(cfg, http, method, dict(data), {field: ("ins_top20.png", png, "image/png")})
        res = classify_tg(st, j, ex)
        if res[0] == "fail" and method == "sendPhoto" and st == 400 and re.search(r"PHOTO_|IMAGE_|dimension|too big|wrong file", res[1], re.I):
            log(f"사진으로는 거절({res[1]}) - 문서로 다시")
            continue
        return res
    return res


def dm_alert(cfg: Cfg, http, text: str) -> None:
    """실패를 내 DM 에 한 줄로(있을 때만). 이것이 실패해도 실행 결과는 그대로."""
    if not (cfg.tok and cfg.dm):
        log("내 DM 알림 못 보냄: TELEGRAM_TOKEN2 또는 TELEGRAM_DM_ID 설정 없음(저장소 실패 메일만 간다)")
        return
    try:
        st, j, ex = tg_call(cfg, http, "sendMessage", {"chat_id": cfg.dm, "text": safe(text)[:1000]})
        if st == 200:
            log("내 DM 으로 알림 보냄")
        else:
            desc = str((j or {}).get("description") or "")[:100] if isinstance(j, dict) else ""
            log(f"내 DM 알림 실패 HTTP {st} {desc}{type(ex).__name__ if ex else ''} (봇2 와 대화를 시작했는지 확인. 저장소 실패 메일만 간다)")
    except Exception as ex:  # noqa: BLE001
        log(f"내 DM 알림 실패 {type(ex).__name__}")


def other_images(cfg: Cfg, http, sleep):
    """오늘 다른 그림들의 (글 번호 모음, 결과가 아직 안 정해진 그림이 있는지). 못 읽으면 None"""
    nums, pending = set(), False
    for key in CHANNELS:
        if key == cfg.channel:
            continue
        st, j = worker(cfg, http, "GET", f"/api/ingest/chanstash?channel={key}", tries=2, sleep=sleep)
        if st != 200 or not isinstance(j, dict) or not j.get("ok"):
            return None
        t = j.get("today") or {}
        if isinstance(t.get("message_id"), int):
            nums.add(t["message_id"])
        pending = pending or t.get("state") in ("claimed", "unknown")
    return nums, pending


def find_sent(cfg: Cfg, http, since: float, sleep=time.sleep):
    """보낸 뒤 연결이 끊겼을 때 수급방에 정말 올라갔는지 본다. ('yes', 글 번호) | ('no', None) | ('dunno', 까닭)
    봇의 개인 대화와 일반 단체방(group)은 글 번호를 함께 쓴다(12-15 글 405, 12-16 새벽 DM 알림, 12-16 글 407 로 확인). 그래서 내 DM 에 확인용 글을
    하나 보내 지금 번호를 알아내고, 그 앞 번호부터 거꾸로 수급방 글을 내 DM 으로 옮겨 본다. 이번에 보낸 때부터 뒤에 올라온 봇의 그림이면 올라간 것,
    그 전에 올라온 봇의 그림만 나오면 안 올라간 것이다. 다른 사람 글은 판단에 안 쓴다(전달된 글의 시각은 원문 시각이다).
    확인용 글과 옮겨 온 글은 소리 없이 보내고 바로 지운다. 하나라도 애매하면 dunno 로 두어 예전처럼 멈추고 알린다."""
    if not (cfg.tok and cfg.dm):
        return "dunno", "내 DM 설정이 없음"
    st, j, _ = tg_call(cfg, http, "getChat", {"chat_id": cfg.chat}, wait=CHECK_HTTP)
    room = (j.get("result") or {}) if st == 200 and isinstance(j, dict) else {}
    if room.get("type") != "group":
        return "dunno", f"방 종류를 못 읽었거나 일반 단체방이 아님(HTTP {st})"
    if room.get("has_protected_content"):
        return "dunno", "방이 글 옮기기를 막아 둠"
    st, j, _ = tg_call(cfg, http, "sendMessage", {"chat_id": cfg.dm, "disable_notification": "true",
                                                   "text": "수급방에 그림이 올라갔는지 확인하고 있습니다. 이 글은 곧 지워집니다."}, wait=CHECK_HTTP)
    res = (j.get("result") or {}) if st == 200 and isinstance(j, dict) else {}
    probe = res.get("message_id")
    if not isinstance(probe, int):
        return "dunno", f"확인용 글을 못 보냄(HTTP {st})"
    me = cfg.tok.split(":", 1)[0]
    trash, old = [probe], 0
    try:
        if not isinstance(res.get("date"), (int, float)):
            return "dunno", "텔레그램 시각을 못 읽음"
        first = since - (time.time() - res["date"]) - 1   # 이번 그림이라면 가질 수 있는 가장 이른 시각(확인용 글로 러너와 텔레그램 시계 차이를 맞춘다)
        for mid in range(probe - 1, max(0, probe - 1 - CHECK_BACK), -1):
            st, j, ex = tg_call(cfg, http, "forwardMessage", {"chat_id": cfg.dm, "from_chat_id": cfg.chat, "message_id": mid, "disable_notification": "true"}, wait=CHECK_HTTP)
            m = j.get("result") if isinstance(j, dict) else None
            if st == 200 and isinstance(m, dict):
                if isinstance(m.get("message_id"), int):
                    trash.append(m["message_id"])
                org = m.get("forward_origin") if isinstance(m.get("forward_origin"), dict) else {}
                who = org.get("sender_user") or m.get("forward_from") or {}
                if not org and not who:
                    return "dunno", "앞 글이 누구 것인지 못 읽음"
                if str(who.get("id")) != me or not (m.get("photo") or m.get("document")):
                    continue                          # 다른 사람 글이거나 그림이 아님
                when = org.get("date") or m.get("forward_date")
                if not isinstance(when, (int, float)):
                    return "dunno", "앞 그림의 시각을 못 읽음"
                if when < first:
                    old += 1
                    if old >= CHECK_OLD:
                        return "no", None
                    continue
                # 이번에 보낸 때부터 뒤에 올라온 봇 그림. 다른 실행이 그 사이 올린 다른 그림이 아닌지 지금 상태로 가린다
                # (어느 실행이든 올리기 전에 claimed 가 되고, 올린 뒤 번호를 적으므로 그림이 보이는 지금 읽으면 빠지는 것이 없다)
                o = other_images(cfg, http, sleep)
                if o is None:
                    return "dunno", "오늘 올린 글 번호를 못 읽음"
                if mid in o[0]:
                    continue
                return ("dunno", "다른 그림도 결과가 안 정해져 가리지 못함") if o[1] else ("yes", mid)
            desc = str((j or {}).get("description") or "") if isinstance(j, dict) else ""
            if st == 400 and re.search(r"not found|can.t be forwarded", desc, re.I):
                continue                              # 내 DM 쪽 번호, 지워진 글, 입장이나 고정 같은 안내 글
            return "dunno", f"앞 글을 못 봄(HTTP {st} {desc[:80]}{type(ex).__name__ if ex else ''})"
        return ("no", None) if old else ("dunno", f"앞 글 {CHECK_BACK}개 안에 봇이 올린 그림이 없음")
    finally:
        for t in trash:
            if tg_call(cfg, http, "deleteMessage", {"chat_id": cfg.dm, "message_id": t}, wait=CHECK_HTTP)[0] == 0:
                break                                 # 연결이 안 되면 그만(남은 확인용 글은 해가 없다)


ASK_AGAIN = "보내던 중 연결이 끊겨 올라갔는지 확인하지 못했습니다. 방에 그림이 없으면 클로드에게 '수급방 그림 다시 올려 줘'라고 말씀해 주십시오."


# ── 모드 ────────────────────────────────────────────────────────────────
def is_off_day(cfg: Cfg, http, now: dt.datetime, sleep) -> str:
    """주말이면 'weekend', 워커 휴장일 목록에 있으면 'holiday', 아니면 ''. 목록을 못 읽으면 영업일로 본다(올리는 쪽으로)."""
    if now.weekday() >= 5:
        return "weekend"
    day = now.strftime("%Y-%m-%d")
    st, j = worker(cfg, http, "GET", f"/api/ingest/holidays?from={day}", tries=2, sleep=sleep)
    if st == 200 and j and isinstance(j.get("closed"), list):
        return "holiday" if day in j["closed"] else ""
    log(f"휴장일 목록을 못 읽음(HTTP {st}) - 영업일로 보고 계속")
    return ""


def decode_png(c: dict):
    """claim 응답의 그림을 풀어 확인한다. (png 바이트, 오류 글 또는 None)"""
    try:
        png = base64.b64decode(c.get("png") or "", validate=True)
    except Exception:  # noqa: BLE001
        return b"", "png 가 base64 가 아님"
    if png_info(png) is None:
        return png, "png 가 PNG 가 아님"
    if not (0 < len(png) <= PNG_MAX):
        return png, "png 크기가 이상함"
    return png, None


def report_done(cfg, http, c: dict, result: str, mid=None, error: str = "", sleep=time.sleep) -> bool:
    """워커에 결과 보고. 올라간 뒤의 보고(sent)는 못 하면 중복 위험이라 오래 시도한다."""
    body = {"channel": cfg.channel, "claim_id": c.get("claim_id"), "h": c.get("h"), "result": result}
    if mid is not None:
        body["message_id"] = mid
    if error:
        body["error"] = safe(error)[:200]
    tries = 8 if result in ("sent", "unknown") else 3        # 8번이면 대기 합 약 2분(2+4+8+16+30+30+30)
    for i in range(tries):
        st, j = worker(cfg, http, "POST", "/api/ingest/chanstash/done", body, tries=1, sleep=sleep)
        if st == 200 and j and j.get("ok"):
            if not j.get("applied"):
                log(f"워커가 보고를 안 받음(applied false: {', '.join(k for k in ('stale', 'ignored', 'already') if j.get(k)) or '이유 없음'}, 상태 {j.get('state')})")
            return True
        log(f"보고 실패 HTTP {st} ({i + 1}/{tries})")
        if i + 1 < tries:
            sleep(min(30, 2 ** (i + 1)))
    return False


def minutes_of(t: dt.datetime) -> int:
    return t.hour * 60 + t.minute


def run_send(cfg: Cfg, http, now: dt.datetime, sleep, clock=None) -> int:
    off = is_off_day(cfg, http, now, sleep)
    if off:
        log(f"오늘은 {'주말' if off == 'weekend' else '휴장일'} - 올리지 않음")
        return 0
    final = cfg.final or (minutes_of(now) >= FINAL_MIN)
    attempt = 0
    busy_waits = 0
    polls = 0

    def keep_waiting(why: str) -> bool:
        """INS_WAIT 모드에서 08:35 전이면 잠깐 자고 True(다시 가져와 본다). 08:35 가 되면 final 을 켜고 한 번 더 본다."""
        nonlocal final, polls
        if not cfg.wait or final:
            return False
        polls += 1
        cur = (clock or kst_now)()
        if polls > WAIT_MAX_POLLS or minutes_of(cur) >= FINAL_MIN:
            final = True
            return True                      # 마지막으로 한 번 더 가져와 본다(final 이라 없으면 알림)
        if polls == 1 or polls % 20 == 0:
            log(f"{why} - {POLL_SEC}초마다 다시 봄(KST 08:35 까지, {polls}번째)")
        sleep(POLL_SEC)
        return True
    while True:
        st, c = worker(cfg, http, "POST", "/api/ingest/chanstash/claim", {"channel": cfg.channel, "lease_sec": LEASE_SEC}, sleep=sleep)
        if st != 200 or not c or not c.get("ok"):
            if (st == 0 or st >= 500) and keep_waiting(f"워커가 잠깐 응답하지 않음(HTTP {st})"):
                continue
            return fail_out(cfg, http, f"워커에서 가져오지 못함(HTTP {st}{', 업로드 키 확인' if st == 401 else ''})")
        state = c.get("state")
        log(f"보관 상태: {state} (rev {c.get('rev')})")
        if state == "sent":
            log(f"오늘 이미 올라감(message_id {c.get('message_id')})")
            return 0
        if state == "none":
            if final:
                return fail_out(cfg, http, f"KST 08:35 이후인데 오늘 보관된 {cfg.what} 그림이 없음(NCP 아침 보관 작업 확인)")
            if keep_waiting("아직 보관된 그림이 없음"):
                continue
            log("아직 보관된 그림이 없음 - 다음 회차에 다시 본다")
            return 0
        if state == "busy":
            # concurrency 묶음(ins-ch2) 때문에 다른 살아 있는 실행은 없다. 마지막 회차의 busy 는 앞 실행이 죽거나 claim 응답을 잃어 임대가 남은 것이라, 임대가 끝나길 기다려 다시 가져온다(다음 회차가 없다)
            ra = c.get("retry_after")
            if final and busy_waits < 2:
                busy_waits += 1
                wait = min(max(int(ra) if isinstance(ra, (int, float)) else LEASE_SEC, 1) + 3, LEASE_SEC + 10)
                log(f"마지막 회차인데 임대가 남아 있음(약 {ra}초) - {wait}초 기다린 뒤 다시 가져옴({busy_waits}/2)")
                sleep(wait)
                continue
            if final:
                return fail_out(cfg, http, f"마지막 회차인데 임대가 계속 남아 있어 못 가져옴(상태 busy, {ra}초). 수급방을 확인하고 필요하면 워커 reset")
            if keep_waiting(f"다른 실행이 올리는 중(약 {ra}초 뒤 임대 끝)"):
                continue
            log(f"다른 실행이 올리는 중(약 {ra}초 뒤 임대 끝) - 이 실행은 건너뜀")
            return 0
        if state == "unknown":
            log("이전에 올렸는지 모르는 상태(unknown) - 중복을 피해 다시 안 올림. 수급방을 확인하고 필요하면 워커 reset")
            if final:        # 마지막 회차는 한 번 더 알린다(앞 회차의 DM 이 못 갔을 수 있다)
                return fail_out(cfg, http, ASK_AGAIN)
            return 0
        if state == "exhausted":
            return fail_out(cfg, http, f"가져가 올리기를 {c.get('tries')}번 실패해 멈춤(워커 reset 으로 다시 열 수 있음)")
        if state != "claimed":
            return fail_out(cfg, http, f"모르는 보관 상태 {state}")
        if c.get("reclaimed"):
            log("주의: 이전 실행이 끝을 알리지 않고 멈춘 것을 이어받음(이미 올라갔다면 중복 글이 하나 더 나감)")
        png, bad = decode_png(c)
        if bad:
            report_done(cfg, http, c, "fail", error=bad, sleep=sleep)
            return fail_out(cfg, http, f"보관된 그림이 올릴 수 없는 꼴: {bad}")
        if not (cfg.tok and cfg.chat):
            report_done(cfg, http, c, "fail", error="봇2 토큰 또는 채널 id 설정 없음", sleep=sleep)
            return fail_out(cfg, http, "TELEGRAM_TOKEN2 또는 TELEGRAM_CHAT_ID2 설정이 없음")
        attempt += 1
        # 12-09 사용자 '밑에 글자 대신 이미지만': 수급방에는 그림만 올린다(보관된 설명 글은 쓰지 않음).
        t0 = time.time()
        res = tg_send_png(cfg, http, cfg.chat, png, "")
        if res[0] == "unknown":                     # 연결이 끊겨 갔는지 모름: 글 번호로 확인해 안 갔으면 다시 올린다(2026-12-24)
            log(f"올라갔는지 모름: {res[1]} - 글 번호로 확인")
            sleep(CHECK_WAIT_SEC)
            got, info = find_sent(cfg, http, t0, sleep)
            if got == "no":
                sleep(CHECK_AGAIN_SEC)
                got, info = find_sent(cfg, http, t0, sleep)
            log(f"확인 결과: {'올라가 있음' if got == 'yes' else '안 올라감' if got == 'no' else '확인 못 함(' + str(info) + ')'}")
            if got == "yes":
                res = ("sent", info)
            elif got == "no":
                res = ("fail", f"{res[1]}, 방에 안 올라간 것을 확인함", 5)
        if res[0] == "sent":
            log(f"수급방에 올림(message_id {res[1]})")
            if not report_done(cfg, http, c, "sent", mid=res[1], sleep=sleep):
                return fail_out(cfg, http, "수급방에는 올렸지만 워커에 알리지 못함. 임대(5분)가 끝나면 남은 회차가 같은 글을 한 번 더 올릴 수 있음(수급방을 보고, 중복이면 하나 지울 것)")
            return 0
        if res[0] == "unknown":
            log(f"올라갔는지 모름: {res[1]}")
            report_done(cfg, http, c, "unknown", error=res[1], sleep=sleep)
            return fail_out(cfg, http, ASK_AGAIN)
        why, wait = res[1], res[2]
        log(f"못 올림({attempt}/{SEND_TRIES}): {why}")
        report_done(cfg, http, c, "fail", error=why, sleep=sleep)
        if wait is None or attempt >= SEND_TRIES:
            hint = " (봇2 가 수급방 관리자인지, TELEGRAM_CHAT_ID2 를 확인)" if wait is None else ""
            return fail_out(cfg, http, f"수급방에 못 올림: {why}{hint}")
        sleep(min(wait, 30))


def fail_out(cfg: Cfg, http, why: str) -> int:
    log("실패: " + why)
    dm_alert(cfg, http, f"수급방 {cfg.what or cfg.channel} 글: " + why)
    return 1


def run_dm_test(cfg: Cfg, http, sleep) -> int:
    if not (cfg.tok and cfg.dm):
        log("TELEGRAM_TOKEN2 또는 TELEGRAM_DM_ID 가 없음")
        return 1
    st, j = worker(cfg, http, "GET", f"/api/ingest/chanstash?channel={cfg.channel}&png=1", sleep=sleep)
    if st != 200 or not j:
        log(f"워커에서 읽지 못함(HTTP {st})")
        return 1
    t = j.get("today")
    if not t:
        tg_call(cfg, http, "sendMessage", {"chat_id": cfg.dm, "text": "[점검 DM] 오늘 워커에 보관된 수급방 그림이 아직 없습니다."})
        log("오늘 보관된 그림 없음 - 안내 글만 DM 으로")
        return 0
    png, bad = decode_png(t)
    if bad:
        log(f"보관된 그림이 올릴 수 없는 꼴: {bad}")
        return 1
    res = tg_send_png(cfg, http, cfg.dm, png, "")                                  # 수급방과 같은 모양(그림만)
    log(f"DM 전송 결과: {res[0]}")
    return 0 if res[0] == "sent" else 1


def run_check(cfg: Cfg, http, sleep) -> int:
    rc = 0
    st, j = worker(cfg, http, "GET", f"/api/ingest/chanstash?channel={cfg.channel}&png=1", sleep=sleep)
    if st != 200 or not j:
        log(f"워커 읽기 실패 HTTP {st}")
        rc = 1
    else:
        t = j.get("today")
        if not t:
            log("오늘 보관된 그림 없음")
        else:
            png, bad = decode_png(t)
            wh = png_info(png)
            log(f"보관: 상태 {t.get('state')}, rev {t.get('rev')}, 시도 {t.get('tries')}, 그림 {len(png)}바이트 {wh}, 사진으로 가능 {photo_ok(png)}, 설명 {len(str(t.get('caption')))}자" + (f", 문제: {bad}" if bad else ""))
            rc = 1 if bad else rc
    if not (cfg.tok and cfg.chat):
        log("TELEGRAM_TOKEN2 또는 TELEGRAM_CHAT_ID2 설정 없음")
        return 1
    st, jme, ex = tg_call(cfg, http, "getMe", {})
    me = (jme or {}).get("result") or {}
    if not (st == 200 and me.get("id")):
        log(f"봇2 getMe 실패 HTTP {st}")
        return 1
    st, jc, ex = tg_call(cfg, http, "getChat", {"chat_id": cfg.chat})
    chat = (jc or {}).get("result") or {}
    if st != 200:
        log(f"getChat 실패 HTTP {st} {str((jc or {}).get('description') or '')[:100]}")
        return 1
    st, jm, ex = tg_call(cfg, http, "getChatMember", {"chat_id": cfg.chat, "user_id": me["id"]})
    mem = (jm or {}).get("result") or {}
    # 채널은 관리자에게 글 올리기 권한이 있어야 하고, 단체방(group, supergroup)은 일반 회원도 올릴 수 있다(방이 회원 글을 막지 않았을 때).
    # 12-09 첫 check 에서 수급방은 group, 봇2 는 member 였다(이 상태로 ETF 일일 글이 잘 올라가고 있었음).
    typ, status = chat.get("type"), mem.get("status")
    if typ == "channel":
        can = status == "creator" or (status == "administrator" and mem.get("can_post_messages") is True)
    elif status in ("creator", "administrator"):
        can = True
    elif status == "member":
        perms = chat.get("permissions") or {}
        can = perms.get("can_send_messages") is not False and perms.get("can_send_photos") is not False
    elif status == "restricted":
        can = mem.get("is_member") is not False and mem.get("can_send_messages") is True and mem.get("can_send_photos") is True
    else:
        can = False
    # 저장소가 공개라 Actions 로그도 공개다. 방 이름, 봇 이름은 찍지 않는다.
    log(f"수급방 확인: 종류 {chat.get('type')}, 봇2 상태 {mem.get('status')}, 글 올리기 권한 {can}")
    if cfg.dm:      # 끊김 확인 기능 점검(2026-12-24): 방에는 안 올리고 내 DM 에서만 해 본다
        a = find_sent(cfg, http, time.time(), sleep)                   # 방금 올린 것이 없으니 no 가 맞는 답
        b = find_sent(cfg, http, time.time() - 3 * 86400, sleep)       # 사흘 안에 올린 이 그림을 찾으라면 yes 와 이 그림의 글 번호가 맞는 답
        log(f"끊김 확인 점검: 방금 올린 것으로 물으면 {a[0]}{' ' + str(a[1]) if a[1] else ''}, 사흘 안에 올린 것으로 물으면 {b[0]}{' ' + str(b[1]) if b[1] else ''}")
    return rc if can else 1


def main(env=None, http=requests, now=None, sleep=time.sleep, clock=None) -> int:
    cfg = Cfg(env if env is not None else os.environ)
    if clock is None and now is not None:
        clock = (lambda t=now: t)    # 시험에서 시작 시각만 주고 시계를 안 넘기면 멈춘 시계(WAIT_MAX_POLLS 가 끝을 보장). 운영은 now 를 안 주므로 진짜 시계
    now = now or kst_now()
    if not (cfg.base and cfg.wtok):
        log("DASHBOARD_URL 또는 DASHBOARD_TOKEN 이 없음")
        return fail_out(cfg, http, "워커 주소 또는 업로드 키 설정이 없음") if cfg.mode == "send" else 1
    if cfg.channel not in CHANNELS:
        log(f"모르는 INS_CHANNEL {cfg.channel!r}(가능: {', '.join(CHANNELS)})")
        return 1
    log(f"모드 {cfg.mode}, 보관 키 {cfg.channel}({cfg.what})")
    if cfg.mode == "dm_test":
        return run_dm_test(cfg, http, sleep)
    if cfg.mode == "check":
        return run_check(cfg, http, sleep)
    if cfg.mode != "send":
        log(f"모르는 모드 {cfg.mode}")
        return 1
    return run_send(cfg, http, now, sleep, clock)


if __name__ == "__main__":
    sys.exit(main())
