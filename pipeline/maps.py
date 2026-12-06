"""ウェザーニュースPro天気図の取得結果から、アプリに載せる天気図ファイルを作る（任意機能・同意制）

利用者がMuseとのチャットで同意し、options.json の wni_pro_maps.enabled が true のときだけ使う。
画像の取得は docs/ai/wni_pro_maps.md のとおり（利用者の非公開リポジトリの GitHub Actions：fetch-maps.mjs。Museは pipeline/wni_pro/github_maps.py で起動・受け取り）。
どちらも、次の形の manifest.json と画像を1つのフォルダに置く。

manifest.json：
{"finished_at": "ISO時刻", "status": "ok", "errors": [],
 "files": [{"model": "MSM|ECMWF|GFS25", "element": "SfcPres|Temp850|Temp700|Temp500",
            "init_utc": "YYYY-MM-DD HH:MM", "target_utc": "YYYY-MM-DD HH:MM", "ft_hours": 12, "file": "画像のファイル名"}]}

使い方：python3 maps.py <manifest.json のあるフォルダ> [前回の maps/index.json]
出力（pub/maps/）：
- latest_{モデル}_{要素}.json … 最新回のすべての画像（ファイル名→base64）。毎回上書き
- hist/{モデル}_{要素}_{実行時刻UTC YYYYMMDDHH}.json … 今回から次の更新までの間の画像（過去を途切れずにさかのぼる用）。15日より古いものは消す
- past/{モデル}_{初期時刻UTC YYYYMMDDHH}.json … その回のいちばん早い対象時刻の画像だけ
- index.json … 画像の一覧
古い画像を自動で消す：途切れない過去は15日で消す（同意の条件「古い画像は自動で削除」）。
"""
import base64, json, os, sys, time
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
SRC = sys.argv[1]
PREV = json.load(open(sys.argv[2])) if len(sys.argv) > 2 and os.path.exists(sys.argv[2]) else {}
M = json.load(open(os.path.join(SRC, "manifest.json")))
ts = lambda s: int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=UTC).timestamp())
jst = lambda t: (datetime.fromtimestamp(t, UTC) + timedelta(hours=9)).strftime("%m/%d %H時")
NOW = int(time.time())
KEEP_HIST = 15 * 86400  # 途切れずに残す期間
HIST_AHEAD = 11 * 3600  # 次の更新（約12時間後）の少し前まで

os.makedirs("pub/maps/past", exist_ok=True)
os.makedirs("pub/maps/hist", exist_ok=True)
files = M.get("files", [])
latest_items, bundles, past_bundles, hist_bundles = [], {}, {}, {}
for f in files:
    m, e, init, t = f["model"], f["element"], ts(f["init_utc"]), ts(f["target_utc"])
    b64 = base64.b64encode(open(os.path.join(SRC, f["file"]), "rb").read()).decode()
    key = f"{e}/{t}"
    bundles.setdefault((m, e), {})[key] = b64  # モデル×要素ごとに1ファイル（1ファイル20MBの上限に余裕を持たせる）
    latest_items.append(dict(m=m, e=e, init=init, t=t, ft=f["ft_hours"], b=f"maps/latest_{m}_{e}.json", k=key))

# その回のいちばん早い対象時刻（要素ごと）を、ずっと残す過去用に
past_items = []
first = {}
for x in latest_items:
    k = (x["m"], x["e"])
    if k not in first or x["t"] < first[k]["t"]:
        first[k] = x
for (m, e), x in first.items():
    name = f"maps/past/{m}_{datetime.fromtimestamp(x['init'], UTC).strftime('%Y%m%d%H')}.json"
    past_bundles.setdefault(name, {})[x["k"]] = bundles[(m, e)][x["k"]]
    past_items.append(dict(x, b=name, past=True))

# 今回から次の更新までの時刻を、途切れずにさかのぼる過去用に
run_tag = datetime.fromtimestamp(NOW, UTC).strftime("%Y%m%d%H")
hist_items = []
for x in latest_items:
    if x["t"] < NOW + HIST_AHEAD:
        name = f"maps/hist/{x['m']}_{x['e']}_{run_tag}.json"
        hist_bundles.setdefault(name, {})[x["k"]] = bundles[(x["m"], x["e"])][x["k"]]
        hist_items.append(dict(x, b=name, past=True, hist=True))

for (m, e), d in bundles.items():
    json.dump(d, open(f"pub/maps/latest_{m}_{e}.json", "w"), separators=(",", ":"))
for name, d in {**past_bundles, **hist_bundles}.items():
    json.dump(d, open(f"pub/{name}", "w"), separators=(",", ":"))

models_now = {m for m, _ in bundles}
new_files = set(past_bundles) | set(hist_bundles)
# 前回までの一覧：同じファイルは今回で置き換え、取得をやめたモデル（GSM）は外す
old = [x for x in PREV.get("past", []) if x["b"] not in new_files and x["m"] in models_now]
# 途切れない過去（hist）は15日より古い分を外し、そのファイルを消す
old_hist = [x for x in old if x.get("hist")]
old_keep = [x for x in old if not x.get("hist")]
by_file = {}
for x in old_hist:
    by_file.setdefault(x["b"], []).append(x)
remove = []
for b, xs in by_file.items():
    if max(x["t"] for x in xs) < NOW - KEEP_HIST:
        remove.append(b)
    else:
        old_keep += xs
# 初期時刻付近の過去も15日より古い分は外し、そのファイルを消す（古い画像は残さない）
_old_past = [x for x in old_keep if not x.get("hist")]
_drop = {x["b"] for x in _old_past if x["t"] < NOW - KEEP_HIST}
_keep_b = {x["b"] for x in _old_past if x["t"] >= NOW - KEEP_HIST}
remove += sorted(_drop - _keep_b)
old_keep = [x for x in old_keep if x.get("hist") or x["b"] not in (_drop - _keep_b)]
latest = {}
for x in latest_items:
    latest[x["m"]] = max(latest.get(x["m"], 0), x["init"])
IDX = dict(
    updated_at=datetime.now(UTC).isoformat(), fetched_at=M.get("finished_at"),
    status=M.get("status"), errors=M.get("errors", []), missing_ft=M.get("missing_ft", {}),
    latest={m: dict(init=v, init_jst=jst(v)) for m, v in latest.items()},
    items=sorted(latest_items, key=lambda x: (x["m"], x["e"], x["t"])),
    # 途切れない過去を先に（同じ時刻なら、初期時刻に近い回よりこちらを使う）
    past=sorted(hist_items + [x for x in old_keep if x.get("hist")], key=lambda x: (x["m"], x["e"], x["t"]))
    + sorted(past_items + [x for x in old_keep if not x.get("hist")], key=lambda x: (x["m"], x["e"], x["t"])),
)
json.dump(IDX, open("pub/maps/index.json", "w"), ensure_ascii=False, separators=(",", ":"))
out = sorted([f"maps/latest_{m}_{e}.json" for m, e in bundles] + list(new_files))
open("pub/maps_files.txt", "w").write("\n".join(out + ["maps/index.json"]))
# 以前の形式（モデルごとに1ファイル）と、取得をやめたモデル（GSM）のファイル、15日より古い途切れない過去は消す
legacy = [f"maps/latest_{m}.json" for m in ["MSM", "GSM", "ECMWF", "GFS25"]] + [f"maps/latest_GSM_{e}.json" for e in ["SfcPres", "Temp850", "Temp700", "Temp500"]]
open("pub/maps_remove.txt", "w").write("\n".join(legacy + sorted(remove)))
sz = sum(os.path.getsize("pub/" + p) for p in out) // 1024
print(f"天気図：最新回 {len(latest_items)}枚・途切れない過去 {len(hist_items)}枚・初期時刻付近 {len(past_items)}枚・"
      f"載せるファイル {len(out)+1}個（{sz}KB）・消す古い過去 {len(remove)}個")
