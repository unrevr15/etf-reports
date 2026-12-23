# -*- coding: utf-8 -*-
"""회사 이름이 바뀐 종목을 같은 종목으로 이어 비교한다 (2026-12-23).

운용사 PDF와 snapshots.json 은 종목을 이름으로만 적는다. 그래서 회사 이름이 바뀌면 가만히 들고 있던 종목이
'편출'(옛 이름)과 '신규편입'(새 이름)으로 나왔다(12-21 KoAct 코스닥액티브: 동국제약 135주, DK센텔리안 135주).
이름이 바뀌어도 종목코드는 그대로다. 종목마스터를 받을 때마다 {이름: 코드}를 stock_codes.json 에 쌓아 두고,
비교할 때만 옛 이름을 같은 코드의 지금 이름으로 바꿔 읽는다. snapshots.json 에는 운용사가 적은 이름이 그대로 남는다.
ETF마다 새 이름으로 바꾸는 날이 달라 며칠은 두 이름이 섞여 나온다.

잇지 않는 때(전처럼 다른 종목으로 본다)
  - 옛 이름을 지금 다른 종목이 쓴다(회사를 나누며 이름을 넘겨준 경우)
  - 코드를 모르는 이름이다(운용사 표기가 종목마스터와 다름)
수량이 같은 것끼리 잇지는 않는다. 같은 날 같은 수량으로 갈아탄 다른 회사가 있었다(12-15 엘앤케이바이오, 압타바이오).
"""
import io, json, os, re, urllib.request, zipfile

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stock_codes.json")
# 쌓기 전에 바뀐 종목. 이 표와 파일 모두 같은 코드의 이름은 먼저 쓰던 것부터 적고, 마지막 것이 지금 이름이다.
RENAMED = {"동국제약": "086450", "DK센텔리안": "086450", "파수": "150900", "파수AI": "150900",
           "넥써쓰": "205500", "원": "205500", "케이카": "381970", "KG모빌리티플랫폼": "381970"}
_MASTER = "https://new.real.download.dws.co.kr/common/master/{}_code.mst.zip"
_ALIAS = None      # {옛 이름: 지금 이름}
_TRIED = False     # 종목마스터는 한 번 실행에 한 번만 받는다(대기 루프가 몇 분마다 다시 부른다)
_SAID = set()


def read_master():
    """{종목명: 코드}, 한국투자 종목마스터(공개 파일). 한 시장이라도 못 읽으면 {}.
    반쪽 표로는 옛 이름을 지금 다른 종목이 쓰는지 알 수 없다."""
    out, dup = {}, set()
    for mk, tail in (("kospi", 228), ("kosdaq", 222)):
        try:
            with urllib.request.urlopen(_MASTER.format(mk), timeout=30) as r:
                z = zipfile.ZipFile(io.BytesIO(r.read()))
            raw = z.read(z.namelist()[0]).decode("cp949", "replace")
        except Exception as e:
            print(f"[이름] 종목마스터({mk}) 실패, 쌓아 둔 이름표로 잇는다: {type(e).__name__}: {e}", flush=True)
            return {}
        n = len(out)
        for line in raw.splitlines():
            head = line[:len(line) - tail] if len(line) > tail else ""
            code, name = head[:9].strip(), head[21:].strip()
            if not re.fullmatch(r"[0-9A-Z]{6}", code) or not name: continue   # 0220W0 같은 새 꼴 코드도 받는다
            if out.setdefault(name, code) != code: dup.add(name)
        if len(out) == n:
            print(f"[이름] 종목마스터({mk})에서 종목을 읽지 못함, 쌓아 둔 이름표로 잇는다", flush=True)
            return {}
    return {n: c for n, c in out.items() if n not in dup}


def _read():
    """쌓아 둔 {이름: 그 이름을 마지막으로 쓴 종목의 코드}."""
    try:
        with open(FILE, encoding="utf-8") as f: d = json.load(f)
        if isinstance(d, dict): return {n: c for n, c in d.items() if isinstance(c, str)}
        print(f"[이름] {os.path.basename(FILE)} 꼴이 달라 새로 쌓는다", flush=True)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print(f"[이름] {os.path.basename(FILE)} 을 못 읽어 새로 쌓는다: {type(e).__name__}: {e}", flush=True)
    return {}


def _link(known):
    last = {c: n for n, c in known.items()}
    return {n: last[c] for n, c in known.items() if last[c] != n}


def refresh():
    """종목마스터로 이름표를 새로 쌓는다. 매일 리포트가 시작할 때 부른다. 실패해도 전에 쌓은 것으로 잇는다."""
    global _ALIAS, _TRIED
    if _TRIED: return
    _TRIED = True
    seen = _read()
    known = {**RENAMED, **seen}
    last = {c: n for n, c in known.items()}
    for n, c in read_master().items():
        if last.get(c) != n:            # 새 종목이거나 이름이 바뀐 종목 → 맨 뒤로(마지막 것이 지금 이름)
            known.pop(n, None); known[n] = c; last[c] = n
    _ALIAS = _link(known)
    if list(known.items()) == list(seen.items()): return
    try:
        with open(FILE + ".tmp", "w", encoding="utf-8") as f: json.dump(known, f, ensure_ascii=False, indent=0)
        os.replace(FILE + ".tmp", FILE)
    except OSError as e:
        print(f"[이름] {os.path.basename(FILE)} 을 못 적었다: {type(e).__name__}: {e}", flush=True)


def aliases():
    """{옛 이름: 지금 이름}. refresh() 전이면 쌓아 둔 파일로만 만든다(네트워크를 쓰지 않는다)."""
    global _ALIAS
    if _ALIAS is None: _ALIAS = _link({**RENAMED, **_read()})
    return _ALIAS


def now(name):
    return aliases().get(name, name)


def current(table):
    """{종목명: 값}의 옛 이름을 지금 이름으로 바꾼 표. 지금 이름이 이미 있으면 그 줄은 그대로 둔다."""
    out = {}
    for n, v in table.items():
        k = now(n)
        if k in table or k in out: k = n
        if k != n and n not in _SAID:
            _SAID.add(n); print(f"[이름] {n} → {k}: 이름이 바뀐 같은 종목으로 비교한다", flush=True)
        out[k] = v
    return out
