"""out/data.json・out/data_upper.json を、蓄積用のファイルに分けて pub/ に書く（追加専用）

pub/arc/{run}.json  … その回の実績の差分（MSM実績・上空実績・見立て実績・凍結高度実績・アメダス・注意報）
pub/fc/{run}.json   … その回の予報一式（地上・上空・見立て、3提供元、15日先まで）と初期時刻
pub/index.json      … 回の一覧と、地点・観測所の情報、次回の取得に使う状態

前回の index.json は state.json として置く（無ければ初回）。
使い方：python3 archive.py [前回の予報ファイル fc/{回}.txt]
  地上・上空の取得に失敗した地点は、前回の予報ファイルからその部分を引き継ぎ、どの回の分かを記録する（取得元ごとの部分更新）。
  取得元ごとの成否と最後に成功した時刻を index.json の sources に書く（アプリの「取得状況」に出る）。
重なり：実績は前回の取得時刻の48時間前から後を毎回入れ直す（気象庁が値を直すことがあるため）。ページ側で新しい回を優先する。
"""
import json, os, gzip, base64, sys
from datetime import datetime, timedelta, timezone
JST = timezone(timedelta(hours=9))
D = json.load(open("out/data.json")); U = json.load(open("out/data_upper.json"))
ST = json.load(open("state.json")) if os.path.exists("state.json") else {"runs": []}
NOW = datetime.fromisoformat(D["fetched_at"]); NOWH = int(NOW.timestamp()) // 3600 * 3600
RUN = NOW.strftime("%Y%m%d%H%M")
prev = ST["runs"][-1] if ST.get("runs") else None
CUT = (int(datetime.fromisoformat(prev["fetched_at"]).timestamp()) // 3600 * 3600 - 48 * 3600) if prev else None
KNOWN = set((ST.get("sites") or {}).keys())
_gv = (ST.get("state") or {}).get("ground_vars")
KNOWN_V = set(_gv) if _gv else {v for s_ in D["sites"].values() for v in s_["series"]} - {"ridge_wind_speed", "ridge_wind_direction"}  # 前回までにあった地上の要素  # 前回までにある地点。新しく足した地点は取れた過去（15日分）をすべて実績に残す
past = lambda p, cut=CUT: [q for q in p if q[0] <= NOWH and (cut is None or q[0] > cut)]
fut = lambda p: [q for q in p if q[0] > NOWH]

def load_gz(path):
    s = open(path).read()
    return json.loads(gzip.decompress(base64.b64decode(s))) if path.endswith(".txt") else json.loads(s)
FC_PREV = load_gz(sys.argv[1]) if len(sys.argv) > 1 and os.path.exists(sys.argv[1]) else None

arc = dict(run=RUN, fetched_at=D["fetched_at"], cut=CUT, sites={}, amedas={})
fc = dict(run=RUN, fetched_at=D["fetched_at"], init=D.get("init", {}), sites={})
for k, s in D["sites"].items():
    u = U["sites"].get(k, {})
    cut = CUT if k in KNOWN or not KNOWN else None
    # 前回までに無かった要素（例：稜線の風）は、取れた過去15日分をすべて実績に残す
    g_act = {v: past(m["jma"], cut if v in KNOWN_V else None) for v, m in s["series"].items() if m.get("jma")}
    g_fc = {v: {mm: (fut(p) if mm == "jma" else p) for mm, p in m.items()} for v, m in s["series"].items()}
    u_act = {v: past(m["jma"], cut) for v, m in u.get("series", {}).items() if m.get("jma")}
    u_fc = {v: {mm: (fut(p) if mm == "jma" else p) for mm, p in m.items()} for v, m in u.get("series", {}).items()}
    ins = u.get("insight", {})
    arc["sites"][k] = dict(ground={v: p for v, p in g_act.items() if p}, upper={v: p for v, p in u_act.items() if p},
                           insight=[r for r in ins.get("actual", []) if cut is None or r["t"] > cut], warnings=s.get("warnings"),
                           wni=dict(snow_an=[q for q in (s.get("wni") or {}).get("snow_an", []) if cut is None or q[0] > cut],
                                    radar=[q for q in (s.get("wni") or {}).get("radar", []) if cut is None or q[0] > cut]))
    fc["sites"][k] = dict(msm_end=s.get("msm_end"), ground=g_fc, upper=u_fc, heights=u.get("heights"), upper_msm_end=u.get("msm_end"),
                          insight={m: ins.get(m, []) for m in ["jma", "ecmwf", "gfs"]},
                          wni_snow_fc=(s.get("wni") or {}).get("snow_fc", []), wni_radar_fc=(s.get("wni") or {}).get("radar_fc", []))
    # 取得に失敗した部分は、前回の予報を引き継ぐ（今より前になった時刻は落とす）
    miss = s.get("missing") or []
    pf = ((FC_PREV or {}).get("sites") or {}).get(k)
    stale = {}
    if pf:
        keepf = lambda d: {v: {mm: [q for q in p if q[0] > NOWH] for mm, p in m.items()} for v, m in (d or {}).items()}
        if "地上" in miss:
            fz = fc["sites"][k]["ground"].get("freezing_level_height")
            fc["sites"][k]["ground"] = keepf(pf.get("ground"))
            if fz and "上空" not in miss: fc["sites"][k]["ground"]["freezing_level_height"] = fz
            fc["sites"][k]["msm_end"] = pf.get("msm_end"); stale["地上"] = FC_PREV.get("fetched_at")
        if "上空" in miss:
            fc["sites"][k].update(upper=keepf(pf.get("upper")), heights=pf.get("heights"), upper_msm_end=pf.get("upper_msm_end"),
                                  insight={m: [r for r in (pf.get("insight") or {}).get(m, []) if r["t"] > NOWH] for m in ["jma", "ecmwf", "gfs"]})
            fzp = ((pf.get("ground") or {}).get("freezing_level_height"))
            if fzp: fc["sites"][k]["ground"]["freezing_level_height"] = keepf({"f": fzp})["f"]
            stale["上空"] = FC_PREV.get("fetched_at")
    if miss: fc["sites"][k]["stale"] = stale  # 例：{"地上": "前回の取得時刻"}。空なら引き継げる前回分がなかった
    if "注意報" in miss: arc["sites"][k]["warnings"] = None
for k, a in D["amedas"].items():
    arc["amedas"][k] = a["series"]  # 取得した分（差分）だけが入っている

os.makedirs("pub/arc", exist_ok=True); os.makedirs("pub/fc", exist_ok=True)
# 圧縮して保存：JSONをgzipで圧縮し、base64の文字列として .txt に入れる（ページ側で元に戻す）。約4分の1になる
def save_gz(obj, path):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    open(path, "w").write(base64.b64encode(gzip.compress(raw, 9)).decode())
save_gz(arc, f"pub/arc/{RUN}.txt")
save_gz(fc, f"pub/fc/{RUN}.txt")

# 次回の取得用の状態：観測所ごとの最終時刻
am_last = dict((ST.get("state") or {}).get("amedas_last", {}))
# WNI：地点ごとに保存済みの最終時刻（次回はそれより後だけ取る）
wni_last = dict((ST.get("state") or {}).get("wni_last", {}))
for k, s in D["sites"].items():
    w = s.get("wni") or {}; o = dict(wni_last.get(k) or {})
    for key, src in [("snow", "snow_an"), ("radar", "radar")]:
        ts = [q[0] for q in w.get(src, [])]
        if ts: o[key] = max(max(ts), o.get(key, 0))
    wni_last[k] = o
for k, a in D["amedas"].items():
    ts = [q[0] for p in a["series"].values() for q in p if q[1] is not None]
    if ts: am_last[k] = max(max(ts), am_last.get(k, 0))
runs = [r for r in ST.get("runs", []) if r["run"] != RUN] + [dict(run=RUN, fetched_at=D["fetched_at"], arc=f"arc/{RUN}.txt", fc=f"fc/{RUN}.txt",
        init=D.get("init", {}), ok=sum(1 for x in D["log"] if x["status"] == 200), n=len(D["log"]))]
# 予報は直近7日に取得した分だけ残す（2026-11-28 決定）。実績はすべて残す
KEEP_FC = 7 * 86400
remove = []
for r in runs:
    if r.get("fc") and NOW.timestamp() - datetime.fromisoformat(r["fetched_at"]).timestamp() > KEEP_FC:
        remove.append(r["fc"]); r["fc"] = None
# 取得元ごとの成否（地点の地上・上空、アメダスの観測所、注意報、ウェザーニュース）
LOGS = D["log"]
def grp(prefix):
    xs = [x for x in LOGS if x["name"].startswith(prefix)]
    return None if not xs else all(x["status"] == 200 for x in xs)
groups = []
for k, s in D["sites"].items():
    groups += [(f"地上 {s['name']}", grp(f"地上 {s['name']}")), (f"上空 {s['name']}", grp(f"上空 {s['name']}"))]
for k, a in D["amedas"].items():
    groups.append((f"アメダス {a['name']}", grp(f"アメダス {a['name']}")))
groups.append(("注意報", grp("注意報")))
w = grp("WNI")
if w is not None: groups.append(("ウェザーニュース公開地図", w))
last_ok = dict((ST.get("state") or {}).get("sources_last", {}))
sources = []
for name, ok in groups:
    if ok is None: continue
    if ok: last_ok[name] = D["fetched_at"]
    sources.append(dict(name=name, ok=ok, last_ok=last_ok.get(name)))
IDX = dict(version=2, updated_at=D["fetched_at"], runs=runs,
           sites={k: dict(name=s["name"], elev=s["elev"], kind=s.get("kind"), amedas=s.get("amedas"), grid_elev=s.get("grid_elev")) for k, s in D["sites"].items()},
           amedas={k: dict(name=a["name"], elev=a["elev"]) for k, a in D["amedas"].items()} | {k: v for k, v in (ST.get("amedas") or {}).items() if k not in D["amedas"]},
           notes=D.get("notes", []), upper_notes=U.get("notes", []), params=U.get("params"), log=D["log"],
           sources=sources, state=dict(amedas_last=am_last, sources_last=last_ok, wni_last=wni_last, ground_vars=sorted({v for s in D["sites"].values() for v in s["series"]})))
json.dump(IDX, open("pub/index.json", "w"), ensure_ascii=False, separators=(",", ":"))
open("pub/publish.txt", "w").write("\n".join([f"arc/{RUN}.txt", f"fc/{RUN}.txt", "index.json"]))
open("pub/remove.txt", "w").write("\n".join(remove))
sz = lambda f: os.path.getsize(f) // 1024
bad = [x["name"] for x in sources if not x["ok"]]
print("取得できなかった取得元：" + ("、".join(bad) if bad else "なし"))
print(f"回 {RUN}：arc {sz(f'pub/arc/{RUN}.txt')}KB・fc {sz(f'pub/fc/{RUN}.txt')}KB・index {sz('pub/index.json')}KB・蓄積 {len(runs)}回分・消す予報 {len(remove)}件")
