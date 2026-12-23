# -*- coding: utf-8 -*-
"""이름이 바뀐 종목 잇기 시험. 네트워크와 실제 데이터 없이 돈다: python cloud/test_stock_names.py"""
import io, json, os, subprocess, sys, tempfile, zipfile

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP); sys.path.insert(0, os.path.join(APP, "cloud"))
os.environ.pop("KRX_API_KEY", None)
import stock_names as SN
import pdf_change as P

TMP = tempfile.mkdtemp(prefix="stock_names_")
bad = 0

def check(what, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"\n     나온 값 {got}\n     맞는 값 {want}"))

def start(master, saved=None, seed=None):
    """새 실행처럼 되돌린다. master=None 이면 종목마스터를 못 받은 날."""
    SN.FILE = os.path.join(TMP, "codes.json"); SN._ALIAS = None; SN._TRIED = False; SN._SAID.clear()
    SN.RENAMED = seed or {}
    if os.path.exists(SN.FILE): os.remove(SN.FILE)
    if saved is not None:
        with open(SN.FILE, "w", encoding="utf-8") as f: f.write(saved if isinstance(saved, str) else json.dumps(saved, ensure_ascii=False))
    SN.read_master = lambda: dict(master or {})
    SN.refresh()

def saved():
    with open(SN.FILE, encoding="utf-8") as f: return json.load(f)

def moves(t, p):
    return sorted((r["종목명"], r["구분"], r["변화"]) for r in P.diff(t, p) if r["구분"] != "유지")

real_read = SN.read_master

# 1) 이름만 바뀐 종목
start({"새이름": "000001", "그대로": "000002"}, {"옛이름": "000001", "그대로": "000002"})
check("수량이 같으면 변화 없음", moves({"새이름": [10, 5], "그대로": [3, 1]}, {"옛이름": [10, 5], "그대로": [3, 1]}), [])
check("수량이 줄면 새 이름의 수량축소", moves({"새이름": [7, 5]}, {"옛이름": [10, 5]}), [("새이름", "수량축소", -3.0)])
check("아직 옛 이름으로 적는 ETF도 지금 이름으로 나온다", moves({"옛이름": [12, 5]}, {"옛이름": [10, 5]}), [("새이름", "수량확대", 2.0)])
check("한 표에 두 이름이 다 있으면 합치지 않는다", SN.current({"옛이름": 1, "새이름": 2}), {"옛이름": 1, "새이름": 2})
check("이름표에 새 이름이 쌓이고 옛 이름은 남는다", saved(), {"옛이름": "000001", "그대로": "000002", "새이름": "000001"})
before = os.stat(SN.FILE).st_mtime_ns; SN._TRIED = False; SN.refresh()
check("바뀐 것이 없으면 파일을 다시 쓰지 않는다", os.stat(SN.FILE).st_mtime_ns, before)

# 2) 잇지 않는 경우
start({"다른회사": "000009", "새이름": "000001"}, {"옛이름": "000001", "없어진회사": "000008"})
check("수량이 같아도 코드가 다르면 편출과 신규편입", moves({"다른회사": [10, 5]}, {"없어진회사": [10, 5]}),
      [("다른회사", "신규편입", 10.0), ("없어진회사", "편출", -10.0)])
for names in ({"가나홀딩스": "000001", "가나": "000002"}, {"가나": "000002", "가나홀딩스": "000001"}):
    start(names, {"가나": "000001"})
    check("옛 이름을 지금 다른 종목이 쓰면 잇지 않는다", SN.aliases(), {})
start({"지금이름": "000001"}, {"표기가다름": "000007"})
check("코드를 모르는 이름은 그대로", moves({"모르는새이름": [1, 1]}, {"모르는옛이름": [1, 1]}),
      [("모르는새이름", "신규편입", 1.0), ("모르는옛이름", "편출", -1.0)])

# 3) 되돌린 이름, 두 번 바뀐 이름
start({"처음": "000001"}, {"처음": "000001", "중간": "000001"})
check("원래 이름으로 돌아오면 그 이름이 지금 이름", SN.aliases(), {"중간": "처음"})
start({"셋째": "000001"}, {"첫째": "000001", "둘째": "000001"})
check("두 번 바뀌어도 마지막 이름으로", SN.aliases(), {"첫째": "셋째", "둘째": "셋째"})

# 4) 종목마스터를 못 받은 날, 파일이 깨진 날
start(None, {"옛이름": "000001", "새이름": "000001"})
check("못 받은 날에도 쌓아 둔 이름표로 잇는다", SN.aliases(), {"옛이름": "새이름"})
start(None)
check("이름표가 없고 못 받아도 멈추지 않는다", moves({"새이름": [10, 5]}, {"옛이름": [10, 5]}), [("새이름", "신규편입", 10.0), ("옛이름", "편출", -10.0)])
start({"새이름": "000001"}, "{깨진", seed={"옛이름": "000001", "새이름": "000001"})
check("파일이 깨졌으면 새로 쌓는다", (SN.aliases(), saved()), ({"옛이름": "새이름"}, {"옛이름": "000001", "새이름": "000001"}))
start({"새이름": "000001"}, {"옛이름": "000001", "이상한줄": ["000001"], "빈줄": None})
check("손으로 고치다 틀린 줄은 건너뛴다", (SN.aliases(), saved()), ({"옛이름": "새이름"}, {"옛이름": "000001", "새이름": "000001"}))
SN._ALIAS = None; SN._TRIED = False; SN.read_master = lambda: 1 / 0
check("refresh 없이 읽으면 네트워크를 쓰지 않는다(토요일 주간 그림)", SN.now("옛이름"), "새이름")

# 5) 재편입, 거래량, 종가
start({"새이름": "000001"}, {"옛이름": "000001"})
check("옛 이름으로 들고 있던 날도 직전 보유로 본다", P.last_held({"20261201": {"옛이름": [5, 1]}, "20261202": {}}, "20261203", "새이름"), ("20261201", 5.0))
os.environ["KRX_API_KEY"] = "x"
P._krx_get = lambda url, params, tries=3: {"OutBlock_1": [{"ISU_NM": "옛이름 ", "ACC_TRDVOL": "1,000", "TDD_CLSPRC": "2,000"}]}
P._KRX_VOL_CACHE.clear(); P._KRX_PX_CACHE.clear()
check("거래량이 옛 이름으로 적힌 날도 센다", P.volume_ratio("새이름", 500, ["20261201"]), (0.5, 1000.0))
check("종가가 옛 이름으로 적혀 있어도 찾는다", (P._px("새이름", None), P._px("옛이름", None)), (2000.0, 2000.0))
os.environ.pop("KRX_API_KEY")

# 6) 종목마스터 읽기
def fake_master(kospi, kosdaq):
    def opener(url, timeout=0):
        rows, tail = (kospi, 228) if "kospi" in url else (kosdaq, 222)
        if rows is None: raise OSError("못 받음")
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("m.mst", "\n".join(f"{c:<9}KR7{c}000{n:<30}" + "0" * tail for c, n in rows).encode("cp949"))
        b.seek(0); return b
    return opener
SN.read_master = real_read
SN.urllib.request.urlopen = fake_master([("005930", "가전자"), ("Q50001", "겹침"), ("Q500001", "증권상품")], [("0220W0", "새상장"), ("000009", "겹침")])
check("코스피와 코스닥, 영문 섞인 코드까지 읽고 겹치는 이름은 뺀다", SN.read_master(), {"가전자": "005930", "새상장": "0220W0"})
SN.urllib.request.urlopen = fake_master([("005930", "가전자")], None)
check("한 시장이라도 못 받으면 쓰지 않는다", SN.read_master(), {})

# 7) 이름표가 리포트와 함께 저장소에 남는다
def git(cwd, *a):
    return subprocess.run(("git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.quotepath=false") + a, cwd=cwd, check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout
hub, one = os.path.join(TMP, "hub.git"), os.path.join(TMP, "one")
git(TMP, "init", "-q", "--bare", "-b", "main", hub); git(TMP, "clone", "-q", hub, one)
for name, text in ((".gitignore", "*.json\n"), ("snapshots.json", '{"a": {"1": {}}}')):
    with open(os.path.join(one, name), "w") as f: f.write(text)
git(one, "add", "-f", "."); git(one, "commit", "-qm", "0"); git(one, "push", "-q", "origin", "HEAD:main")
env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
def runner(): return subprocess.run([sys.executable, os.path.join(APP, "cloud", "commit_push.py")], cwd=one, env=env, capture_output=True, text=True, encoding="utf-8")
check("바뀐 것이 없으면 올리지 않는다", (runner().returncode, git(hub, "rev-list", "--count", "main").strip()), (0, "1"))
for text in ('{"가": "000001"}', '{"가": "000001", "나": "000001"}'):
    with open(os.path.join(one, "stock_codes.json"), "w", encoding="utf-8") as f: f.write(text)
    r = runner()
    check("새로 생긴 이름표와 늘어난 이름표를 올린다", (r.returncode, git(hub, "show", "main:stock_codes.json")), (0, text))

print("\n모두 통과" if not bad else f"\n실패 {bad}개")
sys.exit(1 if bad else 0)
