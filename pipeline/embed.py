"""データをアプリのページに埋め込み、1つのHTMLファイルにする（手順書2-4・2-5）

使い方：python3 embed.py <site フォルダ> <app/index.html> <出力するHTML> [--maps-hours 時間]
- --maps-hours を付けると、天気図を「今からその時間先まで」に絞る（ページが重すぎるとき。docs/ai/wni_pro_maps.md）。
- index.html の最後の <script> の直前に、window.__FILES={…} を1つ入れる。アプリのコードはそれ以外変えない。
- 入れるもの：index.json、最後の取得から16日以内の回の実績（arc）、最新の予報（fc）、見立て（mitate/）、
  天気図の一覧（maps/index.json）と最新回のまとめファイル。過去分の天気図（maps/hist/・maps/past/）は入れない
  （アプリは、埋め込まれていない過去分を「過去分を読み込む」の対象から自動で外す）。
- できたファイルは、webアプリ（公開リンクのページ）にも、圏外用ファイルにも、そのまま使う。
"""
import json, os, sys
from datetime import datetime

args = [a for a in sys.argv[1:]]
MAXH = None
if "--maps-hours" in args:
    i = args.index("--maps-hours"); MAXH = float(args[i + 1]); del args[i:i + 2]
if len(args) != 3:
    sys.exit(__doc__)
site, app, out = args
F = {}
ix = json.load(open(f"{site}/index.json"))
F["index.json"] = ix
last = datetime.fromisoformat(ix["runs"][-1]["fetched_at"]).timestamp()
for r in ix["runs"]:
    if r.get("arc") and datetime.fromisoformat(r["fetched_at"]).timestamp() >= last - 16 * 86400 and os.path.exists(f"{site}/{r['arc']}"):
        F[r["arc"]] = open(f"{site}/{r['arc']}").read()
lf = [r for r in ix["runs"] if r.get("fc") and os.path.exists(f"{site}/{r['fc']}")][-1]
F[lf["fc"]] = open(f"{site}/{lf['fc']}").read()
for p in ["mitate/latest.json", "mitate/history.json", "maps/index.json"]:
    if os.path.exists(f"{site}/{p}"):
        F[p] = json.load(open(f"{site}/{p}"))
if "maps/index.json" in F:
    mi = F["maps/index.json"]
    if MAXH is not None:  # 天気図を今から MAXH 時間先までに絞る（一覧と画像の両方）
        lim = datetime.now().timestamp() + MAXH * 3600
        mi = dict(mi, items=[x for x in mi.get("items", []) if x["t"] <= lim], past=[])
        F["maps/index.json"] = mi
    keys = {}
    for x in mi.get("items", []):
        keys.setdefault(x["b"], set()).add(x["k"])
    for b, ks in sorted(keys.items()):
        if os.path.exists(f"{site}/{b}"):
            d = json.load(open(f"{site}/{b}"))
            F[b] = d if MAXH is None else {k: v for k, v in d.items() if k in ks}
h = open(app, encoding="utf-8").read()
i = h.rindex("<script>")
h = h[:i] + "<script>window.__FILES=" + json.dumps(F, ensure_ascii=False, separators=(",", ":")) + ";</script>\n" + h[i:]
open(out, "w", encoding="utf-8").write(h)
print(f"{out}：{os.path.getsize(out)//1024}KB・埋め込んだファイル {len(F)}個（実績 {sum(1 for k in F if k.startswith('arc/'))}回分）" + (f"・天気図は{MAXH:g}時間先まで" if MAXH is not None else ""))
