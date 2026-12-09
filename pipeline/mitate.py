#!/usr/bin/env python3
"""見立て文の材料づくりと保存（BC気象アプリ）

python3 mitate.py digest
    pub/ にある今回の arc・fc から、地点×日（未明・午前・午後・夜）の集計を作り out/mitate_input.json に書く。
    AI（Muse）はこれを読んで見立て文を書き、pub/mitate/latest.json に保存する（形式は下の LATEST の例）。
python3 mitate.py merge [history_prev.json]
    pub/mitate/latest.json を、前回までの履歴（前回の mitate/history.json）に重ねて pub/mitate/history.json を作る。
    日ごとに「最後に書いた見立て」を残す（過去の日の振り返り用）。載せるファイルを pub/mitate_files.txt に書く。

LATEST の例：
{"run":"202611281752","written_at":"2026-11-28T17:58:00+09:00",
 "days":{"2026-11-28":{"overall":"…","sites":{"happo":"…","tanigawa":"…"}}, …}}
ページの「日」はカレンダー通り0時〜24時（日本時間）。キーはその日の日付。
"""
import base64, gzip, json, math, os, sys, datetime as dt

H, DAY = 3600, 86400
JST = dt.timezone(dt.timedelta(hours=9))
MODELS = ['jma', 'ecmwf', 'gfs']
PER = [('未明', 0, 6), ('午前', 6, 12), ('午後', 12, 18), ('夜', 18, 24)]
DIRS = ['北', '北北東', '北東', '東北東', '東', '東南東', '南東', '南南東', '南', '南南西', '南西', '西南西', '西', '西北西', '北西', '北北西']
WX = {0: '快晴', 1: '晴れ', 2: '晴れ時々曇り', 3: '曇り', 45: '霧', 48: '霧', 51: '霧雨', 53: '霧雨', 55: '霧雨', 56: '着氷性の霧雨', 57: '着氷性の霧雨',
      61: '雨', 63: '雨', 65: '強い雨', 66: '着氷性の雨', 67: '着氷性の雨', 71: '弱い雪', 73: '雪', 75: '強い雪', 77: '霧雪',
      80: 'にわか雨', 81: 'にわか雨', 82: '強いにわか雨', 85: 'にわか雪', 86: '強いにわか雪', 95: '雷雨', 96: '雷雨', 99: '雷雨'}


def load(p):
    s = open(p).read()
    return json.loads(gzip.decompress(base64.b64decode(s))) if p.endswith('.txt') else json.loads(s)


def day_key(t):
    return dt.datetime.fromtimestamp(t, JST).strftime('%Y-%m-%d')


def day_start(k):
    return int(dt.datetime.strptime(k + ' 00:00', '%Y-%m-%d %H:%M').replace(tzinfo=JST).timestamp())


def sum_in(arr, a, b):
    s, n = 0.0, 0
    for i, (t, v) in enumerate(arr):
        if t <= a or t > b or v is None:
            continue
        w = min(6, (t - arr[i - 1][0]) / H) if i > 0 else 1
        s += v * w
        n += 1
    return s if n else None


def vals(arr, a, b):
    return [v for t, v in arr if a < t <= b and v is not None]


def wx_pick(cs):
    if not cs:
        return None
    p = sorted(c for c in cs if c >= 45)
    if p:
        return p[len(p) // 2]
    cs = sorted(cs)
    return cs[len(cs) // 2]


def rng(xs, nd=0):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    a, b = round(min(xs), nd), round(max(xs), nd)
    return a if a == b else [a, b]


def agg(series, a, b):
    by = {}
    for m in MODELS:
        S = lambda v: series.get(v, {}).get(m, [])
        r = {'snow': sum_in(S('snowfall'), a, b), 'prec': sum_in(S('precipitation'), a, b)}
        tp = vals(S('temperature_2m'), a, b)
        r['tmin'], r['tmax'] = (min(tp), max(tp)) if tp else (None, None)
        # 風は「地上10m」と「稜線（地点の標高での上空の風）」の両方。山の上の地上10mは弱く出やすいので、稜線と合わせて読む
        for key, sv, dv in [('wind', 'wind_speed_10m', 'wind_direction_10m'), ('ridge', 'ridge_wind_speed', 'ridge_wind_direction')]:
            ws = [q for q in S(sv) if a < q[0] <= b and q[1] is not None]
            if ws:
                top = max(ws, key=lambda q: q[1])
                r[key] = top[1]
                dd = dict(S(dv)).get(top[0])
                r[key + 'dir'] = DIRS[round((dd % 360) / 22.5) % 16] if dd is not None else None
        v = vals(S('visibility'), a, b)
        r['vis'] = min(v) if v else None
        fz = vals(S('freezing_level_height'), a, b)
        r['fz'] = min(fz) if fz else None
        c = vals(S('cloud_cover_low'), a, b)
        r['cloud_low'] = sum(c) / len(c) if c else None
        wc = vals(S('weather_code'), a, b)
        r['wx'] = wx_pick(wc)
        if r['snow'] is not None or r['tmin'] is not None:
            by[m] = r
    R = lambda k: [r.get(k) for r in by.values()]
    wx = wx_pick([c for c in R('wx') if c is not None])
    top = max((r for r in by.values() if r.get('wind') is not None), key=lambda r: r['wind'], default=None)
    rtop = max((r for r in by.values() if r.get('ridge') is not None), key=lambda r: r['ridge'], default=None)
    return {
        'snow_cm': rng(R('snow')), 'snow_by_model': {m: (round(r['snow'], 1) if r['snow'] is not None else None) for m, r in by.items()},
        'precip_mm': rng(R('prec'), 1), 'temp_c': rng(R('tmin') + R('tmax')),
        'surface_wind_max_ms': rng(R('wind')), 'surface_wind_dir': top.get('winddir') if top else None,
        'ridge_wind_max_ms': rng(R('ridge')), 'ridge_wind_dir': rtop.get('ridgedir') if rtop else None,
        'freezing_level_m': rng(R('fz'), -2), 'visibility_min_km': rng(R('vis'), 1), 'cloud_low_pct': rng(R('cloud_low')),
        'weather': WX.get(wx) if wx is not None else None, 'models': list(by.keys()),
    }


def build_series(arc_site, fc_site, now_h):
    out = {}
    g_arc = (arc_site or {}).get('ground', {})
    g_fc = (fc_site or {}).get('ground', {})
    for v in set(g_arc) | set(g_fc):
        act = [q for q in (g_arc.get(v) or []) if q[0] <= now_h]
        f = g_fc.get(v, {})
        act += [q for q in f.get('jma', []) if q[0] <= now_h and q[0] > (act[-1][0] if act else 0)]
        o = {}
        for m in MODELS:
            o[m] = act + [q for q in f.get(m, []) if q[0] > now_h]
        out[v] = o
    return out


def digest():
    pubf = [l.strip() for l in open('pub/publish.txt') if l.strip()]
    arcp = next(p for p in pubf if p.startswith('arc/'))
    fcp = next(p for p in pubf if p.startswith('fc/'))
    ix = load('pub/index.json')
    arc, fc = load('pub/' + arcp), load('pub/' + fcp)
    now = int(dt.datetime.fromisoformat(fc['fetched_at']).timestamp())
    now_h = now // H * H
    k0 = day_key(now)
    days = [day_key(day_start(k0) + i * DAY + 3 * H) for i in range(10)]
    sites = {}
    for k, s in ix['sites'].items():
        a_s, f_s = arc['sites'].get(k, {}), fc['sites'].get(k, {})
        ser = build_series(a_s, f_s, now_h)
        w = a_s.get('warnings') or {}
        wni = a_s.get('wni') or {}
        an = (wni.get('snow_an') or [])
        rad = [q for q in (wni.get('radar') or []) if q[0] >= now - 3 * H]
        dd = {}
        for i, d in enumerate(days):
            a = day_start(d)
            e = {'day_total': agg(ser, a, a + DAY)}
            if i <= 3:
                e['periods'] = {p: agg(ser, a + h1 * H, a + h2 * H) for p, h1, h2 in PER}
            fcw = [q for q in f_s.get('wni_snow_fc', []) if a < q[0] <= a + DAY]
            if fcw:
                e['wni_snow_depth_end_cm'] = fcw[-1][1:3]
            dd[d] = e
        ins = (f_s.get('insight') or {}).get('jma', [])[:12]
        sites[k] = {
            'name': s['name'], 'elev_m': s['elev'],
            'warnings': {'items': w.get('items'), 'report': w.get('report'), 'stale': w.get('stale')},
            'wni_snow_depth_now_cm': an[-1][1:3] if an else None, 'wni_snow_depth_nearby_max_cm': an[-1][3:5] if an else None,
            'radar_last3h': [[dt.datetime.fromtimestamp(t, JST).strftime('%H:%M'), ty, lv] for t, ty, lv in rad],
            'radar_forecast_next12h': [[dt.datetime.fromtimestamp(t, JST).strftime('%m/%d %H時'), ty, lv] for t, ty, lv in (f_s.get('wni_radar_fc') or []) if now < t <= now + 12 * H],
            'upper_insight_next36h': [{'t': dt.datetime.fromtimestamp(r['t'], JST).strftime('%m/%d %H時'), **{x: r.get(x) for x in ('cl', 'st', 'gr', 'li', 'ad', 'fz', 'p')}, **(r.get('v') or {})} for r in ins],
            'days': dd,
        }
    out = {
        'run': fc['run'], 'fetched_at': fc['fetched_at'], 'init': fc.get('init'),
        'wind_note': '風は2種類：surface_wind（モデルの地上10m。山ではモデル地形が低く均されるため弱く出やすい）と ridge_wind（地点の標高での上空の風。925〜500hPaから高さで補間。稜線の風の目安）。見立てでは両方を踏まえ、稜線の強さを主に書く。値は3モデルの[最小,最大]と、最大のモデルの風向。突風の予報は使わない',
        'day_definition': '日はカレンダー通り0時〜24時（日本時間）。未明0–6時・午前6–12時・午後12–18時・夜18–24時。今日のうち過ぎた時間は実績（MSMの過去値）',
        'how_to_read': '値は3モデル（jma=気象庁MSM→GSM, ecmwf, gfs）の [最小, 最大]、1つなら同じ値。snow_cm は新雪（cm）、snow_by_model はモデル別。upper_insight の cl=雪雲の層数, st=安定度(0-2), gr=あられ, li=軽い雪, ad=寒気(-)/暖気(+), fz=凍結高度',
        'days': days, 'sites': sites,
    }
    os.makedirs('out', exist_ok=True)
    json.dump(out, open('out/mitate_input.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print('out/mitate_input.json', os.path.getsize('out/mitate_input.json'), 'bytes', len(sites), 'sites', len(days), 'days')


def merge(prev_path=None):
    lt = json.load(open('pub/mitate/latest.json'))
    assert lt.get('days'), 'latest.json に days がない'
    hist = {'days': {}}
    if prev_path and os.path.exists(prev_path):
        try:
            hist = json.load(open(prev_path))
        except Exception:
            pass
    for k, v in lt['days'].items():
        hist['days'][k] = {'run': lt.get('run'), 'written_at': lt.get('written_at'), 'overall': v.get('overall'), 'sites': v.get('sites', {})}
    hist['updated_at'] = lt.get('written_at')
    json.dump(hist, open('pub/mitate/history.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    open('pub/mitate_files.txt', 'w').write('mitate/latest.json\nmitate/history.json\n')
    print('history days', len(hist['days']))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'digest':
        digest()
    elif cmd == 'merge':
        merge(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        print(__doc__)
