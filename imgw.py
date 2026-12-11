#!/usr/bin/env python3
"""Independent IMGW warnings, radar snapshot and observation-based verification."""
from collector import CITIES, FORECAST, TZ, UTC, now, iso, get_json, save, periods, valid
from datetime import datetime, date, timedelta
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import argparse, json, math

DISTRICTS = {"Częstochowa": "2464", "Gliwice": "2466", "Mstów": "2404"}
STATIONS = {"Częstochowa": ("12550", "Częstochowa", False),
            "Mstów": ("12550", "Częstochowa", True),
            "Gliwice": ("12560", "Katowice", True)}
API = 'https://danepubliczne.imgw.pl/api/data/'
RADAR = 'https://meteo.imgw.pl/api/radars/v1/list/sri'
METRICS = {'tmax_c': 'T maks. dzień', 'tmin_night_c': 'T min. noc',
           'wind_day_max_kmh': 'Wiatr maks. dzień', 'wind_night_max_kmh': 'Wiatr maks. noc'}

SHORT_FIELDS = (
    "temperature_2m", "precipitation", "rain", "showers", "snowfall", "weather_code",
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "pressure_msl",
    "relative_humidity_2m", "cloud_cover",
)
HOURLY_FIELDS = ("temperature_2m", "precipitation")
MAP_FIELDS = (
    "t-2-agl", "rh-2-agl", "press-0-amsl", "spd-10-agl", "gust-10-agl",
    "tcc-0-sfc", "ra-0-sfc", "sn-0-sfc", "precip-0-sfc",
)
MAP_CATALOG = "https://tilesources-a.imgw.pl/vector/tms.xml"


def short_forecast(stamp):
    """Use four consecutive 15-minute slots for the one-hour precipitation total."""
    variables = ",".join(SHORT_FIELDS)
    params = {
        "latitude": ",".join(str(city[1]) for city in CITIES),
        "longitude": ",".join(str(city[2]) for city in CITIES),
        "current": variables, "minutely_15": variables,
        "forecast_minutely_15": 6, "past_minutely_15": 1,
        "hourly": ",".join(HOURLY_FIELDS), "forecast_hours": 14,
        "timezone": "GMT", "timeformat": "unixtime", "wind_speed_unit": "kmh",
    }
    result = {"status": "error", "checked_utc": iso(stamp), "cities": {}}
    try:
        payload = get_json(FORECAST, params, retries=3)
        if not isinstance(payload, list) or len(payload) != len(CITIES):
            raise ValueError("unexpected list of locations")
        for (city, lat, lon), data in zip(CITIES, payload):
            if abs(data["latitude"] - lat) > .1 or abs(data["longitude"] - lon) > .1:
                continue
            hourly = data.get("hourly", {})
            outlook = [
                {"time": end, "temperature": temp if valid(temp) else None,
                 "precipitation": rain if valid(rain) and rain >= 0 else None}
                for end, temp, rain in zip(hourly.get("time", []),
                                           hourly.get("temperature_2m", []),
                                           hourly.get("precipitation", []))
                if isinstance(end, int) and not isinstance(end, bool)
            ]
            result["cities"][city] = {"hourly": outlook, "current": None, "next": None}
            current = data.get("current", {})
            base = current.get("time")
            if not isinstance(base, int) or current.get("interval") != 900:
                continue
            if abs(stamp.timestamp() - base) > 1800:
                continue
            slots = data.get("minutely_15", {})
            times = {value: i for i, value in enumerate(slots.get("time", []))}
            window = [times.get(base + step * 900) for step in range(1, 5)]

            def value_at(field, index):
                sequence = slots.get(field, [])
                if index is None or index >= len(sequence):
                    return None
                value = sequence[index]
                return value if valid(value) else None

            snapshot = {field: current[field] if valid(current.get(field)) else None for field in SHORT_FIELDS}
            snapshot.update(time_utc=iso(datetime.fromtimestamp(base, UTC)), minutes=15)
            future = None
            if all(index is not None for index in window):
                future = {field: value_at(field, window[-1]) for field in SHORT_FIELDS}
                for field in ("precipitation", "rain", "showers", "snowfall", "wind_gusts_10m"):
                    samples = [value_at(field, index) for index in window]
                    aggregate = max if field == "wind_gusts_10m" else sum
                    future[field] = round(aggregate(samples), 3) if None not in samples else None
                future["weather_codes"] = [value_at("weather_code", index) for index in window]
                future.update(time_utc=iso(datetime.fromtimestamp(base + 3600, UTC)), minutes=60)
            result["cities"][city].update(current=snapshot, next=future)
    except (RuntimeError, ValueError, TypeError, KeyError) as error:
        print("Open-Meteo short forecast unavailable:", error)
    if any(place["current"] or place["hourly"] for place in result["cities"].values()):
        result["status"] = "ok"
    return result


def map_catalog(stamp):
    result = {"status": "error", "checked_utc": iso(stamp), "frames": {}}
    hour = stamp.replace(minute=0, second=0, microsecond=0)
    try:
        with urlopen(Request(MAP_CATALOG, headers={"Accept": "application/xml"}), timeout=12) as response:
            xml = ET.fromstring(response.read(2_000_000))
        titles = {item.attrib.get("title") for item in xml.iter("TileMap")}
        for field in MAP_FIELDS:
            frames = {}
            for offset, label in ((0, "current"), (1, "next")):
                when = hour + timedelta(hours=offset)
                key = f"icon2k5-{field}-{when:%Y%m%dT%H%M%SZ}"
                if key in titles:
                    frames[label] = {"key": key, "valid_utc": iso(when)}
            result["frames"][field] = frames
        result["status"] = "ok"
    except (OSError, ValueError, ET.ParseError) as error:
        print("IMGW map catalogue unavailable:", error)
    return result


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
    with ThreadPoolExecutor(max_workers=5) as pool:
        w=pool.submit(warnings,stamp); r=pool.submit(radar,stamp); o=pool.submit(observations,stamp,state['observations'])
        short = pool.submit(short_forecast, stamp)
        maps = pool.submit(map_catalog, stamp)
        result={'short_forecast':short.result(), 'map_catalog':maps.result(), 'warnings':w.result(),'radar':r.result(),'observations':o.result(),
                'verification':scores(report,state['forecasts'],state['observations'],stamp),
                'districts':DISTRICTS,'station_map':{c:{'id':s[0],'name':s[1],'proxy':s[2]} for c,s in STATIONS.items()}}
    if result['short_forecast']['status'] != 'ok':
        try:
            previous = json.loads((p/'imgw.json').read_text(encoding='utf-8')).get('short_forecast', {})
            if previous.get('cities'):
                result['short_forecast'] = {**previous, 'status': 'fallback'}
        except (OSError, ValueError, TypeError):
            pass
    for k in ('warnings','radar','observations','short_forecast','map_catalog'): print(k,result[k]['status'])
    save(statepath,json.dumps(state,ensure_ascii=False,separators=(',',':'),allow_nan=False))
    save(p/'imgw.json',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__': main()
