#!/usr/bin/env python3
"""Independent IMGW warnings, radar snapshot and observation-based verification."""
from collector import TZ, UTC, now, iso, get_json, save, periods, valid
from datetime import datetime, date, timedelta
from pathlib import Path
from urllib.parse import urlparse
import argparse, json, math

DISTRICTS = {"Częstochowa": "2464", "Gliwice": "2466", "Mstów": "2404"}
STATIONS = {"Częstochowa": ("12550", "Częstochowa", False),
            "Mstów": ("12550", "Częstochowa", True),
            "Gliwice": ("12560", "Katowice", True)}
API = 'https://danepubliczne.imgw.pl/api/data/'
RADAR = 'https://meteo.imgw.pl/api/radars/v1/list/sri'
METRICS = {'tmax_c': 'T maks. dzień', 'tmin_night_c': 'T min. noc',
           'wind_day_max_kmh': 'Wiatr maks. dzień', 'wind_night_max_kmh': 'Wiatr maks. noc'}

def local_time(value):
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)

def parse_warnings(raw, stamp):
    if not isinstance(raw, list): raise ValueError('Nieoczekiwany format ostrzeżeń')
    out = {city: [] for city in DISTRICTS}
    for item in raw:
        codes = item['teryt']
        if not isinstance(codes, list) or not codes or any(not isinstance(c,str) or not c.isdigit() or len(c)!=4 for c in codes):
            raise ValueError('Nieprawidłowe kody TERYT')
        start, end = local_time(item['obowiazuje_od']), local_time(item['obowiazuje_do'])
        if end <= start: raise ValueError('Nieprawidłowa ważność ostrzeżenia')
        if end <= stamp: continue
        entry = {'id': str(item['id']), 'name': str(item['nazwa_zdarzenia']),
                 'level': str(item['stopien']), 'probability': str(item.get('prawdopodobienstwo','')),
                 'start': start.isoformat(), 'end': end.isoformat(), 'description': str(item['tresc'])}
        for city, code in DISTRICTS.items():
            if code in codes and not any(w['id']==entry['id'] for w in out[city]):
                out[city].append(entry)
    return {c: sorted(items,key=lambda w: (w['start'],w['id'])) for c,items in out.items()}

def warnings(stamp):
    try:
        return {'status':'ok','checked_utc':iso(stamp),'cities':parse_warnings(get_json(API+'warningsmeteo'),stamp)}
    except Exception as e:
        print('IMGW warnings unavailable:',e)
        return {'status':'error','checked_utc':iso(stamp),'cities':{}}

def radar(stamp):
    try:
        frames = get_json(RADAR,retries=1)['sri']['list']
        frame = max(frames,key=lambda f: f['date'])
        u = urlparse(frame['url'])
        if u.hostname != 'res4.imgw.pl' or not u.path.endswith('.png') or not u.path.startswith('/products/radars/'):
            raise ValueError('Nieoczekiwany adres radaru')
        return {'status':'ok','image_url':'https://res4.imgw.pl'+u.path,
                'image_utc':iso(datetime.fromtimestamp(frame['date'],UTC)),'checked_utc':iso(stamp)}
    except Exception as e:
        print('IMGW radar unavailable:', e)
        return {'status':'error','checked_utc':iso(stamp)}

def number(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None

def observations(stamp, history):
    try:
        raw = get_json(API+'synop')
        if not isinstance(raw,list): raise ValueError('Nieoczekiwany format SYNOP')
        current={}
        for item in raw:
            sid=str(item.get('id_stacji'))
            if sid not in {s[0] for s in STATIONS.values()}: continue
            t=datetime.fromisoformat(item['data_pomiaru']).replace(tzinfo=UTC)+timedelta(hours=int(item['godzina_pomiaru']))
            if not timedelta(minutes=-5) <= stamp-t <= timedelta(hours=4): continue
            speed=number(item.get('predkosc_wiatru'))
            sample={'time_utc':iso(t),'temperature_c':number(item.get('temperatura')),
                    'wind_kmh':round(speed*3.6,2) if speed is not None and speed>=0 else None}
            history.setdefault(sid,{})[iso(t)] = sample
            current[sid]=sample
        if not current: raise ValueError('Brak aktualnych pomiarów dopasowanych stacji')
        return {'status':'ok','checked_utc':iso(stamp),'stations':current}
    except Exception as e:
        print('IMGW SYNOP unavailable:',e)
        return {'status':'error','checked_utc':iso(stamp),'stations':{}}

def value(v): return v.get('p50') if isinstance(v,dict) else v

def archive_forecast(report, history):
    # First available snapshot per local day: compare target date D+1 consistently.
    issued = report['start_date']
    target=(date.fromisoformat(issued)+timedelta(days=1)).isoformat()
    if issued in history: return
    models={}
    for m in report['models']:
        if m['status']=='error': continue
        cities={}
        for c in m.get('cities',[]):
            r=next((x for x in c['rows'] if x['date']==target),None)
            if r: cities[c['name']]={k:value(r.get(k)) for k in METRICS}
        models[m['name']]=cities
    history[issued]={'target':target,'generated_utc':report['generated_utc'],'models':models}

def observed_metric(obs, target, key):
    a,b,c=periods(date.fromisoformat(target))
    start,end=(b,c) if 'night' in key else (a,b)
    metric='temperature_c' if key.startswith('t') else 'wind_kmh'
    values=[]
    for i in range(int((end-start).total_seconds()//3600)+1):
        v=obs.get(iso(start+timedelta(hours=i)),{}).get(metric)
        if not valid(v): return None
        values.append(v)
    return min(values) if key=='tmin_night_c' else max(values)

def scores(report, history, obs, stamp):
    result={}
    labels=[m['name'] for m in report['models']]
    for city,(sid,station,proxy) in STATIONS.items():
        fields=[]
        for key,label in METRICS.items():
            errors={name:[] for name in labels}
            for data in history.values():
                target=data['target']
                if periods(date.fromisoformat(target))[-1]>stamp: continue
                actual=observed_metric(obs.get(sid,{}),target,key)
                predicted={m:data['models'].get(m,{}).get(city,{}).get(key) for m in labels}
                # Same complete dates for every model, no ranking from unequal sample sizes.
                if actual is None or not all(valid(v) for v in predicted.values()): continue
                for m,v in predicted.items(): errors[m].append(v-actual)
            rows=[{'model':m,'n':len(e),'mae':round(sum(map(abs,e))/len(e),2),'bias':round(sum(e)/len(e),2)}
                  for m,e in errors.items() if e]
            fields.append({'key':key,'label':label,'unit':'°C' if key.startswith('t') else 'km/h',
                           'rows':sorted(rows,key=lambda r:r['mae']), 'n':len(next(iter(errors.values()),[]))})
        result[city]={'station':station,'proxy':proxy,'station_id':sid,'metrics':fields}
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',default='.')
    parser.add_argument('--self-test',action='store_true')
    a=parser.parse_args()
    if a.self_test:
        stamp=datetime(2026,12,11,8,tzinfo=UTC)
        fixture={'id':'1','nazwa_zdarzenia':'Test','stopien':'2','prawdopodobienstwo':'80','obowiazuje_od':'2026-12-11 08:00:00','obowiazuje_do':'2026-12-11 20:00:00','tresc':'Test','teryt':['2464','2404']}
        w=parse_warnings([fixture],stamp)
        assert len(w['Częstochowa'])==len(w['Mstów'])==1 and not w['Gliwice']
        assert not parse_warnings([dict(fixture,obowiazuje_do='2026-12-11 08:30:00')],stamp)['Mstów']
        try: parse_warnings([dict(fixture,teryt='2464')],stamp)
        except ValueError: pass
        else: raise AssertionError('Malformed data accepted')
        a,b,c=periods(date(2026,12,11))
        obs={iso(a+timedelta(hours=i)):{'temperature_c':i,'wind_kmh':10+i} for i in range(25)}
        assert observed_metric(obs,'2026-12-11','tmax_c')==12
        assert observed_metric(obs,'2026-12-11','tmin_night_c')==12
        del obs[iso(b)]
        assert observed_metric(obs,'2026-12-11','tmax_c') is None
        print('PASS IMGW: TERYT, ważność, błędne dane, pełne okna pomiarów')
        return
    p=Path(a.output); stamp=now()
    report=json.loads((p/'latest.json').read_text(encoding='utf-8'))
    statepath=p/'verification.json'
    state=json.loads(statepath.read_text(encoding='utf-8')) if statepath.exists() else {'forecasts':{},'observations':{}}
    cutoff=(stamp.astimezone(TZ).date()-timedelta(days=90)).isoformat()
    state['forecasts']={k:v for k,v in state['forecasts'].items() if k>=cutoff}
    state['observations']={sid:{k:v for k,v in data.items() if k[:10]>=cutoff} for sid,data in state['observations'].items()}
    archive_forecast(report,state['forecasts'])
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        w=pool.submit(warnings,stamp); r=pool.submit(radar,stamp); o=pool.submit(observations,stamp,state['observations'])
        result={'warnings':w.result(),'radar':r.result(),'observations':o.result(),
                'verification':scores(report,state['forecasts'],state['observations'],stamp),
                'districts':DISTRICTS,'station_map':{c:{'id':s[0],'name':s[1],'proxy':s[2]} for c,s in STATIONS.items()}}
    for k in ('warnings','radar','observations'): print(k,result[k]['status'])
    save(statepath,json.dumps(state,ensure_ascii=False,separators=(',',':'),allow_nan=False))
    save(p/'imgw.json',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__': main()
