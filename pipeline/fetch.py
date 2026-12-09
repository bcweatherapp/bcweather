"""データ一式を取得し raw/ に保存する（加工はしない）

作業フォルダ（raw/ out/ pub/ を作ったフォルダ）で実行する。同じフォルダに次を置く：
  sites.json   … 地点とアメダスの設定（config/sites.json）。必須
  options.json … 任意機能の設定（config/options.json）。無ければすべて無効
  state.json   … 前回の pub/index.json（無ければ初回＝15日分を取得）
"""
import json, time, requests, sys
from datetime import datetime, timedelta, timezone
JST=timezone(timedelta(hours=9)); NOW=datetime.now(JST)
S=requests.Session(); S.headers["User-Agent"]="personal-bc-weather-app/0.1"
LOG=[]
import os
os.makedirs("raw",exist_ok=True)
OPT=json.load(open("options.json")) if os.path.exists("options.json") else {}
WNI_PUBLIC=bool((OPT.get("wni_public_maps") or {}).get("enabled"))
# 前回までの蓄積状態（ページの index.json を state.json として置く。無ければ初回＝15日分）
ST=json.load(open("state.json")) if os.path.exists("state.json") else {}
AM_LAST=(ST.get("state") or {}).get("amedas_last",{})
WNI_LAST=(ST.get("state") or {}).get("wni_last",{})  # 地点ごとに保存済みの最終時刻（積雪深の解析・雨雪レーダー）。それより前は取り直さない
def get(name,url,params=None):
    t=time.time(); st=None
    for i in range(4):
        try:
            r=S.get(url,params=params,timeout=60); st=r.status_code
            if st==429: time.sleep(10*(i+1)); continue
            break
        except Exception as e: st=str(e)[:60]; time.sleep(3)
    LOG.append(dict(name=name,status=st,kb=round(len(r.content)/1024,1) if hasattr(r,'content') else 0,sec=round(time.time()-t,2),retries=i))
    return r if st==200 else None
# ---- Open-Meteo：上限に達していない出口に当たった接続を使い続ける
# 出口のIPは接続ごとに変わり、上限はIPごとに数えられる。小さな試し要求で通る接続を探し、その接続で本番の要求を送る。
OM_URL="https://api.open-meteo.com/v1/forecast"
OM=None; OM_TRIES=0
def om_probe(max_try=200):
    global OM,OM_TRIES
    for i in range(max_try):
        s=requests.Session(); s.headers["User-Agent"]=S.headers["User-Agent"]; OM_TRIES+=1
        try:
            r=s.get(OM_URL,params=dict(latitude=36.7,longitude=137.8,hourly="temperature_2m",forecast_days=1),timeout=20)
            if r.status_code==200: OM=s; return True
        except Exception: pass
        s.close(); time.sleep(0.7)
    OM=None; return False
def om_get(name,url,params=None):
    t=time.time(); st=None; n=0
    for n in range(4):
        if OM is None and not om_probe(): st="probe_failed"; break
        try:
            r=OM.get(url,params=params,timeout=90); st=r.status_code
        except Exception as e: st=str(e)[:60]; r=None
        if st==200: break
        OM_reset()
    LOG.append(dict(name=name,status=st,kb=round(len(r.content)/1024,1) if (st==200 and r is not None) else 0,sec=round(time.time()-t,2),retries=n,probes=OM_TRIES))
    return r if st==200 else None
def OM_reset():
    global OM
    if OM: OM.close()
    OM=None
# 地点とアメダスは sites.json で決める。地点の追加はこのファイルに1件足すだけ（docs/ai/add_site.md）
if not os.path.exists("sites.json"): sys.exit("sites.json がありません（config/sites.json を作業フォルダに置いてください）")
_SJ=json.load(open("sites.json"))
SITES=_SJ["sites"]; AMEDAS=_SJ["amedas"]
GV="temperature_2m,relative_humidity_2m,precipitation,snowfall,wind_speed_10m,wind_direction_10m,cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,shortwave_radiation,visibility,weather_code"
UV=",".join(f"{v}_{l}hPa" for v in ["temperature","relative_humidity","wind_speed","wind_direction","geopotential_height"] for l in [925,900,850,800,700,600,500])  # 925〜600は稜線の風（地点の標高での上空の風）の補間に使う。3000m級の地点にも対応
for k,s in SITES.items():
    base=dict(latitude=s["lat"],longitude=s["lon"],elevation=s["elev"],past_days=15,forecast_days=16,timezone="Asia/Tokyo",wind_speed_unit="ms")
    r=om_get(f"地上 {s['name']}",OM_URL,dict(base,hourly=GV,models="jma_seamless,ecmwf_ifs,gfs_global"))
    if r: open(f"raw/ground_{k}.json","w").write(r.text)
    time.sleep(1)
    r=om_get(f"上空 {s['name']}",OM_URL,dict(base,hourly=UV,models="jma_msm,jma_gsm,ecmwf_ifs025,gfs_global"))
    if r: open(f"raw/upper_{k}.json","w").write(r.text)
    time.sleep(1)
for k,a in AMEDAS.items():
    last=AM_LAST.get(k)
    # 前回の最終時刻の日（重なりとして含める）から昨日まで。初回・新しい観測所は15日分
    nd=15 if not last else max(1,min(15,(NOW.date()-datetime.fromtimestamp(last,JST).date()).days))
    for d in range(nd,0,-1):
        day=(NOW-timedelta(days=d)).date()
        r=get(f"アメダス {a['name']} {day}",f"https://www.data.jma.go.jp/stats/etrn/view/hourly_a1.php?prec_no={a['prec']}&block_no={a['block']}&year={day.year}&month={day.month}&day={day.day}&view=")
        if r: r.encoding="utf-8"; open(f"raw/etrn_{k}_{day}.html","w").write(r.text)
        time.sleep(0.4)
    ymd=NOW.strftime("%Y%m%d")
    for hh in range(0,NOW.hour+1,3):
        r=get(f"アメダス {a['name']} 今日{hh:02d}時台",f"https://www.jma.go.jp/bosai/amedas/data/point/{a['id']}/{ymd}_{hh:02d}.json")
        if r: open(f"raw/bosai_{k}_{ymd}_{hh:02d}.json","w").write(r.text)
        time.sleep(0.3)
# 各モデルの最新の初期時刻（Open-Meteoのモデル情報）
META={}
for m in ["jma_msm","jma_gsm","ecmwf_ifs","ecmwf_ifs025","ncep_gfs013","ncep_gfs025"]:
    r=om_get(f"初期時刻 {m}",f"https://api.open-meteo.com/data/{m}/static/meta.json")
    if r:
        j=r.json(); META[m]=dict(init=j.get("last_run_initialisation_time"),end=j.get("data_end_time"),avail=j.get("last_run_availability_time"))
json.dump(META,open("raw/model_meta.json","w"))
r=get("市町村コード表","https://www.jma.go.jp/bosai/common/const/area.json")
if r: open("raw/area.json","w").write(r.text)
for code in sorted({s["pref"] for s in SITES.values()}):
    r=get(f"注意報 {code}",f"https://www.jma.go.jp/bosai/warning/data/r8/{code}.json")  # 2026年5月以降の新しい防災気象情報の取得先
    if r: open(f"raw/warning_{code}.json","w").write(r.text)

# ---- ウェザーニュースの公開タイル（ログイン不要）：積雪深（解析＋72時間予測）と雨雪レーダー（過去24時間の実況）
# 任意機能。利用者がMuseとのチャットで同意し、options.json の wni_public_maps.enabled が true のときだけ取得する
# 地点を含む z9 のタイル（256px）を取り、process.py で地点の画素の色を値に読み替える
import math, os as _os
def _wni_public():
    def _tile(lat,lon,z=9):
        n=2**z; x=(lon+180)/360*n; y=(1-math.log(math.tan(math.radians(lat))+1/math.cos(math.radians(lat)))/math.pi)/2*n
        return int(x),int(y),int((x%1)*256),int((y%1)*256)
    _os.makedirs("raw/wni",exist_ok=True)
    WNI={"snow":[],"radar":[],"radar_fc":[]}
    r=get("WNI 積雪深 一覧","https://tile.weathernews.jp/1/json/snowdepth.json")
    if r:
        for t in r.json().get("tile",[]):
            for k,s in SITES.items():
                if not t.get("isForecast",False) and t["tm"]<=(WNI_LAST.get(k) or {}).get("snow",0): continue
                x,y,px,py=_tile(s["lat"],s["lon"])
                f=f"raw/wni/snow_{t['tm']}_{k}.png"
                rr=get(f"WNI 積雪深 {k}",f"{t['d']}/9_{x}_{y}.png")
                if rr: open(f,"wb").write(rr.content); WNI["snow"].append(dict(tm=t["tm"],fc=t.get("isForecast",False),site=k,file=f,px=px,py=py))
    r=get("WNI 雨雪レーダー 一覧","https://tile.weathernews.jp/4/json/ameyuki_1800.json")
    if r:
        an=[t for t in r.json().get("tile",[]) if not t.get("isForecast")]
        sel=[t for t in an if t["tm"]%3600==0] + ([an[-1]] if an and an[-1]["tm"]%3600 else [])  # 1時間ごと＋最新
        for t in sel:
            for k,s in SITES.items():
                if t["tm"]<=(WNI_LAST.get(k) or {}).get("radar",0): continue
                x,y,px,py=_tile(s["lat"],s["lon"])
                f=f"raw/wni/radar_{t['tm']}_{k}.png"
                rr=get(f"WNI 雨雪レーダー {k}",f"{t['d']}/9_{x}_{y}.png")
                if rr: open(f,"wb").write(rr.content); WNI["radar"].append(dict(tm=t["tm"],site=k,file=f,px=px,py=py))
        # 予測（5分ごと・約30時間先まで）は1時間ごとに取る
        fcs=[t for t in r.json().get("tile",[]) if t.get("isForecast") and t["tm"]%3600==0]
        for t in fcs:
            for k,s in SITES.items():
                x,y,px,py=_tile(s["lat"],s["lon"])
                f=f"raw/wni/radarfc_{t['tm']}_{k}.png"
                rr=get(f"WNI 雨雪レーダー予測 {k}",f"{t['d']}/9_{x}_{y}.png")
                if rr: open(f,"wb").write(rr.content); WNI["radar_fc"].append(dict(tm=t["tm"],site=k,file=f,px=px,py=py))
    json.dump(WNI,open("raw/wni.json","w"))
if WNI_PUBLIC: _wni_public()
elif _os.path.exists("raw/wni.json"): _os.remove("raw/wni.json")
json.dump(dict(fetched_at=NOW.isoformat(),sites=SITES,amedas=AMEDAS,log=LOG),open("raw/meta.json","w"),ensure_ascii=False,indent=1)
ok=sum(1 for l in LOG if l["status"]==200)
print(f"{NOW:%H:%M} 要求{len(LOG)}件 成功{ok} 失敗{len(LOG)-ok} 合計{sum(l['kb'] for l in LOG):.0f}KB 再試行{sum(l['retries'] for l in LOG)}回")
for l in LOG:
    if l["status"]!=200 or l["name"].startswith(("地上","上空","注意報","市町村","WNI 積雪深 一覧","WNI 雨雪レーダー 一覧")): print(l)
