"""raw/ を表示用データ（out/data.json, out/data_upper.json）に加工する

取得に失敗した取得元（地点ごとの地上・上空、注意報）は飛ばし、data.json の sites.{地点}.missing に記録する。
archive.py が、その地点は前回の予報を引き継ぐ（取得元ごとの部分更新）。
"""
import json, glob, re, math, os
from datetime import datetime, timedelta, timezone
from lxml import html as LH
JST=timezone(timedelta(hours=9)); UTC=timezone.utc
M=json.load(open("raw/meta.json")); NOW=datetime.fromisoformat(M["fetched_at"])
MM=json.load(open("raw/model_meta.json")) if os.path.exists("raw/model_meta.json") else {}
def _init(m):
    v=(MM.get(m) or {}).get("init")
    return datetime.fromtimestamp(v,UTC) if isinstance(v,(int,float)) else NOW.astimezone(UTC).replace(hour=0,minute=0,second=0,microsecond=0)
INITS={"ecmwf":_init("ecmwf_ifs"),"ecmwf025":_init("ecmwf_ifs025"),"gfs":_init("ncep_gfs013"),"gfs025":_init("ncep_gfs025")}
NOWH=int(NOW.timestamp())//3600*3600
lead=lambda u,m="ecmwf":(u-INITS[m]).total_seconds()/3600
def keep(model,u,msm_end=None):
    if model=="jma": return u<=msm_end or u.hour%6==0
    if model=="ecmwf": return lead(u)<=90 or (lead(u)<=144 and u.hour%3==0) or u.hour%6==0
    if model=="ecmwf025": return (lead(u,"ecmwf025")<=144 and u.hour%3==0) or u.hour%6==0
    if model=="gfs": return lead(u,"gfs")<=120 or u.hour%3==0
    if model=="gfs025": return lead(u,"gfs025")<=120 or u.hour%3==0
    if model=="msm_p": return u.hour%3==0
    if model=="gsm_p": return u.hour%6==0
def pts(times,arr,f,conv=None):
    out=[[int(t.timestamp()),(conv(x) if (conv and x is not None) else x)] for t,x in zip(times,arr) if f(t.astimezone(UTC))]
    while out and out[-1][1] is None: out.pop()
    return out
def load(fn):
    h=json.load(open(fn)); hh=h["hourly"]; return [datetime.fromisoformat(t).replace(tzinfo=JST) for t in hh["time"]],hh,h
GVARS=["temperature_2m","relative_humidity_2m","precipitation","snowfall","wind_speed_10m","wind_direction_10m","cloud_cover","cloud_cover_low","cloud_cover_mid","cloud_cover_high","shortwave_radiation","visibility","weather_code"]
INITJ={m:(datetime.fromtimestamp(v["init"],UTC).isoformat() if isinstance(v.get("init"),(int,float)) else None) for m,v in MM.items()}
DATA=dict(fetched_at=M["fetched_at"],sites={},amedas={},log=M["log"],init=INITJ); UP=dict(fetched_at=M["fetched_at"],sites={})
# ---------- 地上
for k,s in M["sites"].items():
    if not os.path.exists(f"raw/ground_{k}.json"):
        DATA["sites"][k]=dict(name=s["name"],elev=s["elev"],kind="mountain",amedas=s["amedas"],grid_elev=None,msm_end=None,series={},missing=["地上"]); continue
    t,h,j=load(f"raw/ground_{k}.json")
    rad=h["shortwave_radiation_jma_seamless"]; idx=[i for i,x in enumerate(rad) if x is not None]; msm_end=t[idx[-1]].astimezone(UTC)
    ser={}
    for m,lab in [("jma_seamless","jma"),("ecmwf_ifs","ecmwf"),("gfs_global","gfs")]:
        for v in GVARS:
            a=h.get(f"{v}_{m}")
            if not a or all(x is None for x in a): continue
            ser.setdefault(v,{})[lab]=pts(t,a,lambda u:keep(lab,u,msm_end),(lambda x:round(x/1000,2)) if v=="visibility" else None)
    DATA["sites"][k]=dict(name=s["name"],elev=s["elev"],kind="mountain",amedas=s["amedas"],grid_elev=j.get("elevation"),msm_end=int(msm_end.timestamp()),series=ser,missing=[])
# ---------- 上空
def td(t,rh): a,b=17.62,243.12; g=math.log(max(rh,1)/100)+a*t/(b+t); return b*g/(a-g)
def fz(T,Z):
    (t1,z1),(t2,z2),(t3,z3)=zip(T,Z)
    if t1<=0: return max(0,round(z1+t1/0.0065))
    for (ta,za),(tb,zb) in [((t1,z1),(t2,z2)),((t2,z2),(t3,z3))]:
        if ta>0>=tb: return round(za+(zb-za)*ta/(ta-tb))
    return None
P=dict(winter_dir=[250,340],winter_t850=-3,yamayuki_ws=10,satoyuki_t500=-33,moist_dd=3,stab_mid=24,stab_high=28,light_t=[-18,-12],adv_deg=20,adv_ws=5,precip=0.2)
UVARS=["temperature","relative_humidity","wind_speed","wind_direction","geopotential_height"]
RLEV=[925,900,850,800,700,600,500]
for k,s in M["sites"].items():
    if not os.path.exists(f"raw/upper_{k}.json"):
        DATA["sites"][k]["missing"].append("上空"); continue
    t,h,_=load(f"raw/upper_{k}.json"); ser={}
    msm_last=max(i for i,x in enumerate(h["temperature_850hPa_jma_msm"]) if x is not None); msm_end=t[msm_last].astimezone(UTC)
    for l in [850,700,500]:
        for v in UVARS:
            key=f"{v}_{l}hPa"
            jm=[p for p in pts(t,h[f"{key}_jma_msm"],lambda u:keep("msm_p",u)) if p[1] is not None]
            jg=[p for p in pts(t,h[f"{key}_jma_gsm"],lambda u:keep("gsm_p",u)) if p[1] is not None and (not jm or p[0]>jm[-1][0])]
            ser.setdefault(key,{})["jma"]=jm+jg
            ser[key]["ecmwf"]=pts(t,h[f"{key}_ecmwf_ifs025"],lambda u:keep("ecmwf025",u))
            ser[key]["gfs"]=pts(t,h[f"{key}_gfs_global"],lambda u:keep("gfs025",u))
    heights={l:round(sum(x for x in h[f"geopotential_height_{l}hPa_jma_msm"] if x)/len([x for x in h[f"geopotential_height_{l}hPa_jma_msm"] if x])/10)*10 for l in [850,700,500]}
    G=DATA["sites"][k]["series"]; ELEV=s["elev"]
    def get(m,v,l=None):
        src=(ser if l else G).get(f"{v}_{l}hPa" if l else v,{}).get(m,[]); return {a:b for a,b in src if b is not None}
    def build(m):
        up={(v,l):get(m,v,l) for v in UVARS for l in [850,700,500]}; pr=get(m,"precipitation"); t2=get(m,"temperature_2m")
        out=[]
        for tt in sorted(set(up[("temperature",850)])&set(up[("temperature",500)])&set(up[("relative_humidity",700)])):
            try:
                T={l:up[("temperature",l)][tt] for l in [850,700,500]}; R={l:up[("relative_humidity",l)][tt] for l in [850,700,500]}
                W={l:up[("wind_speed",l)][tt] for l in [850,700]}; Dd={l:up[("wind_direction",l)][tt] for l in [850,700]}
                Z={l:up[("geopotential_height",l)].get(tt) for l in [850,700,500]}
            except KeyError: continue
            moist={l:(T[l]-td(T[l],R[l]))<=P["moist_dd"] for l in [850,700,500]}
            cl=0
            for i,l in enumerate([850,700,500]):
                if moist[l]: cl=i+1
                else: break
            winter=P["winter_dir"][0]<=Dd[850]<=P["winter_dir"][1] and T[850]<=P["winter_t850"]
            wt=("山雪型" if W[850]>=P["yamayuki_ws"] else ("里雪型" if T[500]<=P["satoyuki_t500"] else "冬型（弱）")) if winter else None
            dT=T[850]-T[500]; st=2 if dT>=P["stab_high"] else 1 if dT>=P["stab_mid"] else 0
            near=[pr[x] for x in range(tt-3600,tt+7200,3600) if x in pr]; p=max(near) if near else None; wet=p is not None and p>=P["precip"]
            gr=st==2 and cl>=2 and T[850]<=0 and wet
            lo,hi=P["light_t"]; li=any(moist[a] and moist[b] and min(T[a],T[b])<=hi and max(T[a],T[b])>=lo for a,b in [(850,700),(700,500)]) and wet and T[850]<=0
            ad=0
            if W[850]>=P["adv_ws"] and W[700]>=P["adv_ws"]:
                d=(Dd[700]-Dd[850]+540)%360-180; ad=1 if d>=P["adv_deg"] else -1 if d<=-P["adv_deg"] else 0
            f=fz([T[850],T[700],T[500]],[Z[850],Z[700],Z[500]]) if None not in Z.values() else None
            t2v=t2.get(tt); rm=(f is not None and f>ELEV and wet) or (t2v is not None and t2v>0.5)
            out.append(dict(t=tt,wt=wt,cl=cl,st=st,gr=gr,li=li,ad=ad,fz=f,p=p,rm=rm,v=dict(dir850=round(Dd[850]),ws850=round(W[850],1),t850=round(T[850],1),t500=round(T[500],1),dT=round(dT,1),t2=t2v)))
        return out
    j=build("jma"); ins=dict(actual=[r for r in j if r["t"]<=NOWH],jma=[r for r in j if r["t"]>NOWH])
    for m in ["ecmwf","gfs"]: ins[m]=[r for r in build(m) if r["t"]>NOWH]
    for r in ins["actual"]: r["layer"]=("あられ" if r["gr"] else None) or ("雨・融" if r["rm"] else None)
    # 凍結高度（計算値）を地上データへ：実績と3モデルの予報（どれも850・700・500hPaの気温と高度から同じ方法で計算）
    # 稜線の風：地点の標高をはさむ上下の気圧面（925〜500hPa）の風を、その時刻の高さ（ジオポテンシャル高度）で補間する。
    # 風は東西・南北の成分に分けて補間し、風速と風向に戻す。標高が一番下の面より低いときはその面の値、上の面より高いときは無し
    def ridge(suf,kp):
        out=[]
        for i,tt in enumerate(t):
            if not kp(tt.astimezone(UTC)): continue
            L=[]
            for l in RLEV:
                ws=(h.get(f"wind_speed_{l}hPa_{suf}") or [None]*len(t))[i]; wd=(h.get(f"wind_direction_{l}hPa_{suf}") or [None]*len(t))[i]; z=(h.get(f"geopotential_height_{l}hPa_{suf}") or [None]*len(t))[i]
                if None in (ws,wd,z): continue
                r=math.radians(wd); L.append((z,-ws*math.sin(r),-ws*math.cos(r)))
            if not L: continue
            L.sort(); lo=[q for q in L if q[0]<=ELEV]; hi=[q for q in L if q[0]>ELEV]
            if lo and hi:
                a,b=lo[-1],hi[0]; f=(ELEV-a[0])/(b[0]-a[0]); u_=a[1]+(b[1]-a[1])*f; v_=a[2]+(b[2]-a[2])*f
            elif hi: u_,v_=hi[0][1],hi[0][2]
            else: continue
            out.append([int(tt.timestamp()),round(math.hypot(u_,v_),1),round((math.degrees(math.atan2(-u_,-v_))+360)%360)])
        return out
    jr=ridge("jma_msm",lambda u:keep("msm_p",u)); jg=[q for q in ridge("jma_gsm",lambda u:keep("gsm_p",u)) if not jr or q[0]>jr[-1][0]]
    RW={"jma":jr+jg,"ecmwf":ridge("ecmwf_ifs025",lambda u:keep("ecmwf025",u)),"gfs":ridge("gfs_global",lambda u:keep("gfs025",u))}
    G["ridge_wind_speed"]={m:[[q[0],q[1]] for q in a] for m,a in RW.items()}
    G["ridge_wind_direction"]={m:[[q[0],q[2]] for q in a] for m,a in RW.items()}
    G["freezing_level_height"]={"jma":[[r["t"],r["fz"]] for r in j],**{m:[[r["t"],r["fz"]] for r in ins[m]] for m in ["ecmwf","gfs"]}}
    UP["sites"][k]=dict(name=s["name"],elev=ELEV,heights=heights,msm_end=int(msm_end.timestamp()),series=ser,insight=ins)
UP["params"]=P
# ---------- アメダス
num=lambda s:(0.0 if str(s).strip()=="--" else (lambda v:float(v) if re.fullmatch(r"-?\d+(\.\d+)?",v) else None)(re.sub(r"[)\]#*]","",str(s)).strip()))
DIRS="北 北北東 北東 東北東 東 東南東 南東 南南東 南 南南西 南西 西南西 西 西北西 北西 北北西".split()
for k,a in M["amedas"].items():
    rows={}
    for f in sorted(glob.glob(f"raw/etrn_{k}_*.html")):
        day=datetime.fromisoformat(f.split("_")[-1][:-5]).date(); tb=LH.fromstring(open(f).read()).xpath('//table[@id="tablefix1"]')
        if not tb: continue
        for tr in tb[0].xpath('.//tr[@class="mtx"]'):
            c=[x.text_content().strip() for x in tr.xpath('./td')]
            if not c or not c[0].isdigit(): continue
            ts=datetime(day.year,day.month,day.day,tzinfo=JST)+timedelta(hours=int(c[0]))
            rows[ts]=dict(temperature_2m=num(c[2]),precipitation=num(c[1]),relative_humidity_2m=num(c[5]),wind_speed_10m=num(c[6]),wind_direction_10m=DIRS.index(c[7])*22.5 if c[7] in DIRS else None,snowfall=num(c[9]),snow_depth=num(c[10]))
    for f in sorted(glob.glob(f"raw/bosai_{k}_*.json")):
        for key,o in json.load(open(f)).items():
            ts=datetime.strptime(key,"%Y%m%d%H%M%S").replace(tzinfo=JST)
            if ts.minute or ts in rows: continue
            g=lambda n:(o.get(n) or [None])[0]; wd=g("windDirection")
            rows[ts]=dict(temperature_2m=g("temp"),precipitation=g("precipitation1h"),relative_humidity_2m=g("humidity"),wind_speed_10m=g("wind"),wind_direction_10m=(wd%16)*22.5 if wd else None,snowfall=g("snow1h"),snow_depth=g("snow"))
    ser={v:[[int(t.timestamp()),r[v]] for t,r in sorted(rows.items())] for v in ["temperature_2m","precipitation","snowfall","snow_depth","wind_speed_10m","wind_direction_10m","relative_humidity_2m"]}
    ser={v:p for v,p in ser.items() if any(x[1] is not None for x in p)}
    DATA["amedas"][k]=dict(name=a["name"],elev=a["elev"],series=ser,hours=len(rows))
# ---------- 警報・注意報（2026年5月以降の新形式 warning/data/r8/{府県}.json：情報の種類ごとの最新報の一覧）
# コード→名称は旧体系の対応表を流用（白馬村の12＝大雪注意報が11/22の大雪と一致することで確認）。未知のコードは番号で表示
WC={"02":"暴風雪警報","03":"大雨警報","04":"洪水警報","05":"暴風警報","06":"大雪警報","10":"大雨注意報","12":"大雪注意報","13":"風雪注意報","14":"雷注意報","15":"強風注意報","17":"融雪注意報","18":"洪水注意報","20":"濃霧注意報","21":"乾燥注意報","22":"なだれ注意報","23":"低温注意報","24":"霜注意報","25":"着氷注意報","26":"着雪注意報","07":"波浪警報","08":"高潮警報","16":"波浪注意報","19":"高潮注意報","27":"その他の注意報","29":"土砂災害注意報"}
# 2026-05-28 からの新しい防災気象情報で増えたコードは、名前の分からないものは中身（危険度の種類）から名前を付ける。29 は「土砂災害危険度」を持つことから土砂災害注意報と判断
area=json.load(open("raw/area.json")) if os.path.exists("raw/area.json") else {"class20s":{}}; c20={v["name"]:c for c,v in area["class20s"].items()}
TOWN={k:s.get("town") for k,s in M["sites"].items()}  # 注意報を見る市町村（sites.json の town）
for k,s in M["sites"].items():
    wf=f"raw/warning_{s['pref']}.json"
    if not os.path.exists(wf) or not area["class20s"]:
        DATA["sites"][k]["warnings"]=dict(town=TOWN[k],code=None,report=None,items=[],recent=[],stale=True,failed=True); DATA["sites"][k]["missing"].append("注意報"); continue
    code=c20.get(TOWN[k]); reps=json.load(open(wf)); active=set(); last=None; recent=[]
    for r in reps if isinstance(reps,list) else []:
        rt=r.get("reportDatetime"); last=max(last,rt) if last else rt
        for it in (r.get("warning") or {}).get("class20Items",[]):
            if it.get("areaCode")!=code: continue
            for x in it.get("kinds",[]):
                if not x.get("code"): continue
                tp=[q.get("type","") for q in x.get("properties",[]) if q.get("type","").endswith("危険度")]
                nm=WC.get(x["code"]) or (tp[0].replace("危険度","")+"の情報（コード"+x["code"]+"）" if tp else "コード"+x["code"])
                if x.get("status") in ("発表","継続"): active.add(nm)
                elif x.get("status")=="解除": recent.append(f"{nm}（{rt[5:10].replace('-','/')} {rt[11:16]} 解除）")
    DATA["sites"][k]["warnings"]=dict(town=TOWN[k],code=code,report=last,items=sorted(active),recent=sorted(set(recent)),stale=(NOW-datetime.fromisoformat(last))>timedelta(days=30) if last else True)
DATA["notes"]=(["積雪深（WNI）・雨雪レーダー（WNI）：ウェザーニュースの公開地図の、地点の位置の色を凡例で値に読み替えたもの。積雪深は段階の範囲（例 60〜70cm）。地点の1点の値に加え、周り約±0.7kmの最大も参考として表示、レーダーは雨・みぞれ・雪の別と強さ5段階。積雪深は観測ではなくWNIの解析・予測"] if os.path.exists("raw/wni.json") else [])+[
 "取得時点より前は実績（気象庁MSMの過去値）の1本、後は日本・ヨーロッパ・アメリカの予報の3本",
 "日本はMSM→GSM（MSM区間1時間・GSM区間6時間）。ECMWFは90時間まで1時間・144時間まで3時間・以降6時間、GFSは120時間まで1時間・以降3時間ごとの点のみ（初期時刻はOpen-Meteoのモデル情報から）",
 "視程は実績なし。稜線の風は地点の標高での上空の風（925〜500hPaから高さで補間）。凍結高度は計算値（MSM→GSMの850・700・500hPaの気温から）","麓のアメダスは別グラフ（時別値、今日は10分値の毎正時）","降水量・降雪量は1時間あたり"]
UP["notes"]=["上空は850・700・500hPa。日本はMSM（3時間ごと）→GSM（6時間ごと）、欧州はECMWF 0.25°版、米国はGFS 0.25°版",
 "見立ての帯は計算値（基準値は仮）。冬型＝850hPaの風が西〜北北西かつ−3℃以下、山雪型＝その風が10m/s以上、里雪型＝風が弱く500hPaが−33℃以下。雪雲＝湿数3℃以下の面。安定度＝850と500hPaの気温差（24℃以上やや不安定、28℃以上不安定）。あられ＝不安定かつ700hPaまで雲かつ降水あり。軽い雪＝−12〜−18℃の層が雲の中で降雪あり。暖気・寒気＝850→700hPaで風向が20°以上時計回り／反時計回り。積雪の層＝過去のあられ、または凍結高度が地点より上で降水・地点の気温0.5℃超",
 "気圧面の高さは実績期間のMSMの平均"]
os.makedirs("out",exist_ok=True)

# ---- ウェザーニュースの公開タイル：地点の画素の色を値に読み替える（凡例の色から。値は段階の範囲）
# 積雪深の凡例（2026-11-28 確認）：灰色14段（0〜100cm）、青5段（100〜200cm）、紫3段（200cm〜）。10・100・200・300cmの区切りは凡例の目盛から、
# 段の中の区切り（2cm・10cm・20cm・50cmごと）は目盛の位置からの推定。
SNOW_PAL=[((250,250,250),0,2),((240,240,240),2,4),((230,230,230),4,6),((220,220,220),6,8),((210,210,210),8,10),
 ((180,180,180),10,20),((170,170,170),20,30),((160,160,160),30,40),((150,150,150),40,50),((140,140,140),50,60),((130,130,130),60,70),
 ((120,120,120),70,80),((110,110,110),80,90),((100,100,100),90,100),((87,119,176),100,120),((68,108,179),120,140),((42,93,183),140,160),
 ((26,81,179),160,180),((0,63,174),180,200),((137,85,179),200,250),((123,56,178),250,300),((100,16,170),300,None)]
# 雨雪レーダーの凡例：雨・みぞれ・雪 各5段（弱→強）
RAD_PAL=[((187,222,251),"雨",1),((100,181,246),"雨",2),((33,150,243),"雨",3),((25,118,210),"雨",4),((13,71,161),"雨",5),
 ((234,239,241),"みぞれ",1),((193,204,209),"みぞれ",2),((144,164,174),"みぞれ",3),((111,125,132),"みぞれ",4),((79,87,91),"みぞれ",5),
 ((248,187,208),"雪",1),((240,98,146),"雪",2),((233,30,99),"雪",3),((194,24,91),"雪",4),((136,14,79),"雪",5)]
def _near(c,pal):
    best=min(pal,key=lambda p:sum((a-b)**2 for a,b in zip(c,p[0])))
    return best if sum((a-b)**2 for a,b in zip(c,best[0]))<=300 else None
if os.path.exists("raw/wni.json"):
    from PIL import Image
    W=json.load(open("raw/wni.json")); bad=0
    for k in DATA["sites"]: DATA["sites"][k]["wni"]=dict(snow_an=[],snow_fc=[],radar=[],radar_fc=[])
    def _snow(px):
        if px[3]==0: return (0,0)  # 透明＝積雪なし
        m=_near(px[:3],SNOW_PAL); return (m[1],m[2]) if m else None
    R=3  # 周りの範囲：地点から±3画素（z9で約±0.7km）。タイルの端では内側だけ
    for x in W.get("snow",[]):
        try: im=Image.open(x["file"]).convert("RGBA")
        except Exception: continue
        c=_snow(im.getpixel((x["px"],x["py"])))
        if c is None: bad+=1; continue
        around=[_snow(im.getpixel((i,j))) for i in range(max(0,x["px"]-R),min(255,x["px"]+R)+1) for j in range(max(0,x["py"]-R),min(255,x["py"]+R)+1)]
        mx=max([a for a in around if a is not None],key=lambda a:a[0],default=c)
        # [時刻, 地点の下限, 地点の上限, 周りの最大の下限, 周りの最大の上限]
        DATA["sites"][x["site"]]["wni"]["snow_fc" if x["fc"] else "snow_an"].append([x["tm"],c[0],c[1],mx[0],mx[1]])
    for key in ("radar","radar_fc"):  # 実況と予測（予測も同じ凡例の色）
      for x in W.get(key,[]):
        try: px=Image.open(x["file"]).convert("RGBA").getpixel((x["px"],x["py"]))
        except Exception: continue
        if px[3]==0: v=[x["tm"],None,0]
        else:
            m=_near(px[:3],RAD_PAL)
            if not m: bad+=1; continue
            v=[x["tm"],m[1],m[2]]
        DATA["sites"][x["site"]]["wni"][key].append(v)
    for k in DATA["sites"]:
        for kk in DATA["sites"][k]["wni"]: DATA["sites"][k]["wni"][kk].sort()
    if bad: print("WNIタイル：凡例にない色", bad, "件")
json.dump(DATA,open("out/data.json","w"),ensure_ascii=False,separators=(",",":")); json.dump(UP,open("out/data_upper.json","w"),ensure_ascii=False,separators=(",",":"))
print("data.json",os.path.getsize("out/data.json")//1024,"KB / data_upper.json",os.path.getsize("out/data_upper.json")//1024,"KB")
for k,s in DATA["sites"].items(): print(k,"地上要素",len(s["series"]),"注意報",s["warnings"]["town"],s["warnings"]["code"],s["warnings"]["items"],"MSM終了",datetime.fromtimestamp(s["msm_end"],JST).strftime("%m/%d %H時") if s["msm_end"] else "—","取れなかったもの",s["missing"] or "なし")
for k,s in UP["sites"].items(): print(k,"高さ",s["heights"],"見立て件数",{m:len(v) for m,v in s["insight"].items()})
for k,a in DATA["amedas"].items(): print(k,"時間数",a["hours"],"要素",list(a["series"]))
