#!/usr/bin/env python3
"""SLASK Weather Collector — Open-Meteo, explicit models, 14 local day/night periods."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from pathlib import Path
import argparse, json, math, re, sys, time

TZ = ZoneInfo('Europe/Warsaw')
UTC = timezone.utc
CITIES = [('Częstochowa', 50.81, 19.12), ('Gliwice', 50.29, 18.67), ('Mstów', 50.8320, 19.2895)]
MODELS = [
    ('GFS', 'ncep_gfs_global', 'ncep_gfs025', False, 1),
    ('ECMWF IFS', 'ecmwf_ifs', 'ecmwf_ifs', False, 1),
    ('GEFS', 'gfs05', 'ncep_gefs05', True, 31),
    ('ECMWF ENS', 'ecmwf_ifs025', 'ecmwf_ifs025_ensemble', True, 51),
    ('ICON-EU', 'icon_eu', 'dwd_icon_eu', False, 1),
    ('Ogólna', 'best_match', None, False, 1),
]
BASE = ['temperature_2m', 'precipitation', 'snowfall']
EXTRA = ['snow_depth', 'weather_code']
WIND_VARIABLES = ['wind_speed_10m', 'wind_gusts_10m']
WIND_KEYS = ('wind_day_max_kmh','wind_night_max_kmh','gust_day_max_kmh','gust_night_max_kmh')
CORE = ('tmax_c', 'tmin_night_c', 'precip_day_mm', 'precip_night_mm')
REPORT_DAYS = 14
FORECAST = 'https://api.open-meteo.com/v1/forecast'
SINGLE = 'https://single-runs-api.open-meteo.com/v1/forecast'
ENSEMBLE = 'https://ensemble-api.open-meteo.com/v1/ensemble'

def now(): return datetime.now(UTC)
def iso(t): return t.astimezone(UTC).isoformat(timespec='seconds')
def valid(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
def get_json(url, params=None, retries=2):
    if params: url += '?' + urlencode(params)
    for attempt in range(retries):
        try:
            with urlopen(Request(url, headers={'User-Agent':'SLASK-Weather-Collector/2.0','Accept':'application/json'}), timeout=22) as resp:
                result = json.load(resp)
            if isinstance(result, dict) and result.get('error'): raise ValueError(result.get('reason','API error'))
            return result
        except HTTPError as e:
            details = e.read(500).decode('utf-8','replace')
            if e.code < 500 and e.code != 429: raise RuntimeError(f'HTTP {e.code}: {details}') from e
            if attempt == retries-1: raise RuntimeError(f'HTTP {e.code}: {details}') from e
        except (URLError, TimeoutError, ValueError) as e:
            if attempt == retries-1: raise RuntimeError(str(e)) from e
        time.sleep(2**(attempt+1))

def metadata(domain, ens):
    host = 'ensemble-api' if ens else 'api'
    try:
        m = get_json(f'https://{host}.open-meteo.com/data/{domain}/static/meta.json', retries=1)
        return {k: m.get(k) for k in ('last_run_initialisation_time','last_run_availability_time','temporal_resolution_seconds')}
    except Exception as e: return {'error': str(e)}

def meta_run(m):
    x = m.get('last_run_initialisation_time')
    return iso(datetime.fromtimestamp(x,UTC)) if valid(x) else None

def periods(day):
    return tuple(
        datetime.combine(d, dtime(h), TZ).astimezone(UTC)
        for d, h in ((day, 7), (day, 19), (day + timedelta(days=1), 7))
    )

def window_indices(times, start, end, accumulated=False):
    # Instantaneous temp: include both endpoints. Accumulations refer to preceding hour.
    return [i for i,t in enumerate(times) if (start<t<=end if accumulated else start<=t<=end)]

def metric(arr, idx, fn, expected):
    if not arr or len(idx)!=expected or any(i>=len(arr) or not valid(arr[i]) for i in idx): return None
    return round(fn([arr[i] for i in idx]),2)

def snowdepth(arr, times, when):
    if not arr or when not in times: return None
    i=times.index(when)
    return round(arr[i]*100,2) if i<len(arr) and valid(arr[i]) else None

def kind(codes, idx, precip, snow):
    if precip is not None and precip<0.05 and (snow is None or snow<0.05): return 'brak'
    c={int(codes[i]) for i in idx if codes and i<len(codes) and valid(codes[i])}
    parts=[]
    if c & {56,57,66,67}: parts.append('marznący opad')
    if c & {71,73,75,77,85,86} or (snow is not None and snow>=0.1): parts.append('śnieg')
    if c & {51,53,55,61,63,65,80,81,82}: parts.append('deszcz/mżawka')
    if c & {95,96,99}: parts.append('burza')
    return '+'.join(parts) or ('opad – typ niepotwierdzony' if precip is not None and precip>=0.05 else None)

def member_suffixes(h):
    suffixes=[]
    for key in h:
        m=re.fullmatch(r'temperature_2m(_member\d+)?',key)
        if m: suffixes.append(m.group(1) or '')
    return sorted(set(suffixes))

def row(h,times,day,suffix=''):
    a,b,c=periods(day)
    def get(v): return h.get(v+suffix)
    td=window_indices(times,a,b); tn=window_indices(times,b,c)
    pd=window_indices(times,a,b,True); pn=window_indices(times,b,c,True)
    day_hours = int((b-a).total_seconds() // 3600)
    night_hours = int((c-b).total_seconds() // 3600)
    r={'date':day.isoformat(),'tmax_c':metric(get('temperature_2m'),td,max,day_hours+1),
       'tmin_night_c':metric(get('temperature_2m'),tn,min,night_hours+1),
       'precip_day_mm':metric(get('precipitation'),pd,sum,day_hours),
       'precip_night_mm':metric(get('precipitation'),pn,sum,night_hours),
       'snow_day_cm':metric(get('snowfall'),pd,sum,day_hours),
       'snow_night_cm':metric(get('snowfall'),pn,sum,night_hours),
       'snow_depth_next_07_cm':snowdepth(get('snow_depth'),times,c),
       'wind_day_max_kmh':metric(get('wind_speed_10m'),td,max,day_hours+1),
       'wind_night_max_kmh':metric(get('wind_speed_10m'),tn,max,night_hours+1),
       'gust_day_max_kmh':metric(get('wind_gusts_10m'),pd,max,day_hours),
       'gust_night_max_kmh':metric(get('wind_gusts_10m'),pn,max,night_hours),
       'precip_probability_max_day_pct':metric(get('precipitation_probability'),pd,max,day_hours),
       'precip_probability_max_night_pct':metric(get('precipitation_probability'),pn,max,night_hours)}
    r['type_day']=kind(get('weather_code'),pd,r['precip_day_mm'],r['snow_day_cm'])
    r['type_night']=kind(get('weather_code'),pn,r['precip_night_mm'],r['snow_night_cm'])
    return r

def quantile(values,p):
    a=sorted(values); x=(len(a)-1)*p; i=int(x); j=min(i+1,len(a)-1)
    return round(a[i]+(a[j]-a[i])*(x-i),2)

def aggregate_ensemble(rows, expected):
    result={'date':rows[0]['date'] if rows else None,'members_expected':expected,'members_received':len(rows)}
    for key in ('tmax_c','tmin_night_c','precip_day_mm','precip_night_mm','snow_day_cm','snow_night_cm','snow_depth_next_07_cm',*WIND_KEYS):
        values=[r[key] for r in rows if valid(r.get(key))]
        result[key]={'n':len(values),'p10':quantile(values,.1),'p50':quantile(values,.5),'p90':quantile(values,.9)} if values else None
    cold=[r['tmin_night_c'] for r in rows if valid(r.get('tmin_night_c'))]
    snow=[r['snow_day_cm']+r['snow_night_cm'] for r in rows if valid(r.get('snow_day_cm')) and valid(r.get('snow_night_cm'))]
    result['p_tmin_below_minus10_pct']=round(100*sum(v< -10 for v in cold)/len(cold),1) if cold else None
    result['p_snow_at_least_0_1cm_pct']=round(100*sum(v>=.1 for v in snow)/len(snow),1) if snow else None
    result['n_cold']=len(cold); result['n_snow']=len(snow)
    return result

def request_data(url, model, run=None):
    params = {
        'latitude': ','.join(str(city[1]) for city in CITIES),
        'longitude': ','.join(str(city[2]) for city in CITIES),
        'models': model, 'timezone': 'Europe/Warsaw', 'timeformat': 'unixtime', 'wind_speed_unit': 'kmh',
    }
    params['forecast_days'] = 5 if model == 'icon_eu' else REPORT_DAYS + 1
    if run:
        params['run'] = run
    preferred = BASE+EXTRA+(['precipitation_probability'] if model == 'best_match' else [])
    variable_sets = [
        preferred+WIND_VARIABLES, preferred+WIND_VARIABLES[:1], preferred,
        BASE+WIND_VARIABLES, BASE+WIND_VARIABLES[:1], BASE, BASE[:2],
    ]
    for index, variables in enumerate(variable_sets):
        try:
            result = get_json(url, {**params, 'hourly': ','.join(variables)})
        except RuntimeError as err:
            if not str(err).startswith('HTTP 400:') or index == len(variable_sets)-1:
                raise
            continue
        if not isinstance(result, list) or len(result) != len(CITIES):
            raise ValueError('Oczekiwano odpowiedzi dla wszystkich lokalizacji')
        for data, city in zip(result, CITIES):
            if abs(data['latitude']-city[1]) > .8 or abs(data['longitude']-city[2]) > .8:
                raise ValueError('Nieoczekiwane współrzędne punktu siatki')
        return result, variables

def build_cities(data, day, ensemble, expected):
    days = [day + timedelta(days=i) for i in range(REPORT_DAYS)]
    cities = []
    for city, payload in zip(CITIES, data):
        hourly = payload['hourly']
        timestamps = hourly['time']
        if not timestamps or any(not isinstance(t, int) for t in timestamps):
            raise ValueError('Brak prawidłowej osi UTC')
        if any(b-a != 3600 for a,b in zip(timestamps,timestamps[1:])):
            raise ValueError('Nieciągłe znaczniki godzinowe UTC')
        times = [datetime.fromtimestamp(t, UTC) for t in timestamps]
        if ensemble:
            suffixes = member_suffixes(hourly)
            if not suffixes:
                raise ValueError('Brak członków wiązki')
            rows = [aggregate_ensemble([row(hourly,times,d,s) for s in suffixes],expected) for d in days]
        else:
            rows = [row(hourly,times,d) for d in days]
        cities.append({'name':city[0],'requested_latitude':city[1],'requested_longitude':city[2],
                       'grid_latitude':payload['latitude'],'grid_longitude':payload['longitude'],
                       'rows':rows})
    return cities

def complete_rows(cities, expected):
    def complete(value):
        if isinstance(value, dict):
            return value['n'] >= expected
        return expected == 1 and valid(value)
    return {
        city['name']: sum(all(complete(r.get(key)) for key in CORE) for r in city['rows'])
        for city in cities
    }

def collect_model(spec, day):
    label, model, domain, ensemble, expected = spec
    before = metadata(domain, ensemble) if domain else {}
    errors = []
    exact_run = None
    mode = 'operational' if domain else 'best_match'
    source = ENSEMBLE if ensemble else FORECAST
    selected_model = model
    cities = None
    if not ensemble and domain and label != 'ICON-EU':
        cycle = now()-timedelta(hours=6)
        cycle = cycle.replace(hour=cycle.hour//6*6,minute=0,second=0,microsecond=0)
        if meta_run(before) and valid(before.get('last_run_availability_time')) and (now().timestamp()-before['last_run_availability_time'] >= 600):
            cycle = datetime.fromisoformat(meta_run(before))
        if timedelta(0) <= now()-cycle <= timedelta(hours=24):
            archive_model = 'gfs025' if label == 'GFS' else model
            try:
                trial, variables = request_data(SINGLE, archive_model, cycle.strftime('%Y-%m-%dT%H:%M'))
                candidate = build_cities(trial,day,False,1)
                if min(complete_rows(candidate,1).values()) != REPORT_DAYS:
                    raise ValueError('Brak całego zakresu temperatury i opadów w pojedynczym przebiegu')
                cities, source, mode = candidate, SINGLE, 'single_run'
                exact_run, selected_model = iso(cycle), archive_model
            except (RuntimeError, ValueError, KeyError) as err:
                errors.append(f'single_run {iso(cycle)}: {err}')
    if cities is None:
        try:
            payload, variables = request_data(source,model)
            cities = build_cities(payload,day,ensemble,expected)
        except (RuntimeError, ValueError, KeyError) as err:
            return {'name':label,'model_id':model,'status':'error','errors':errors+[str(err)],'cities':[]}
    coverage = complete_rows(cities,expected)
    has_temperature = any(r.get('tmax_c') is not None or r.get('tmin_night_c') is not None
                          for city in cities for r in city['rows'])
    status = 'ok' if min(coverage.values()) == REPORT_DAYS else 'partial' if has_temperature else 'error'
    return {'name':label,'model_id':selected_model,'status':status,'source_url':source,
            'mode':mode,'exact_run_utc':exact_run,'metadata_latest_run_before_utc':meta_run(before),
            'variables_requested':variables,'errors':errors,'cities':cities,
            'complete_core_days':coverage,'members_expected':expected}

def render(report):
    def f(v):
        if isinstance(v,dict):return f"{v['p50']} [{v['p10']}; {v['p90']}] (n={v['n']})"
        return '—' if v is None else str(v)
    out=['# Śląsk – prognozy modeli','',f"Pobrano UTC: {report['generated_utc']}",f"Daty od {report['start_date']}; okresy 07–19 i 19–07 CET/CEST.", 'Źródło: Open-Meteo (NOAA / ECMWF / DWD), https://open-meteo.com/','']
    for m in report['models']:
        out.extend([f"## {m['name']} – {m['status']}",f"Model: `{m['model_id']}`; tryb: {m.get('mode','—')}; dokładny run: {m.get('exact_run_utc') or 'niepotwierdzony'}; ostatni run wg metadanych: {m.get('metadata_latest_run_before_utc') or '—'}."])
        if m.get('complete_core_days'):out.append('Kompletne dni (temperatura i opady): '+str(m['complete_core_days']))
        if m.get('errors'):out.append('Diagnostyka: '+' | '.join(m['errors']))
        for city in m.get('cities',[]):
            ens=m['name'] in ('GEFS','ECMWF ENS');out.append(f"\n### {city['name']}")
            if ens:out.append('Wartości: P50 [P10; P90], n = liczba kompletnych członków.')
            out.extend(['| Data | Tmax °C | Tmin noc °C | Opad dzień mm | Opad noc mm | Śnieg dzień cm | Śnieg noc cm | Pokrywa 07 cm | '+('P(Tmin<-10) % | P(śnieg>=0,1 cm) %' if ens else 'Typ dzień | Typ noc')+' |','|---|'+'---|'*9])
            keys=['date','tmax_c','tmin_night_c','precip_day_mm','precip_night_mm','snow_day_cm','snow_night_cm','snow_depth_next_07_cm']+(['p_tmin_below_minus10_pct','p_snow_at_least_0_1cm_pct'] if ens else ['type_day','type_night'])
            if m['name'] == 'Ogólna':
                out[-2] += ' Maks. godz. szansa dzień % | Maks. godz. szansa noc % |'
                out[-1] += '---|---|'
                keys += ['precip_probability_max_day_pct','precip_probability_max_night_pct']
            out[-2] += ' Wiatr maks. dzień km/h | Wiatr maks. noc km/h | Poryw maks. dzień km/h | Poryw maks. noc km/h |'
            out[-1] += '---|---|---|---|'
            keys += list(WIND_KEYS)
            for r in city['rows']:out.append('| '+' | '.join(f(r.get(k)) for k in keys)+' |')
    return '\n'.join(out)+'\n'

def self_test():
    day=date(2026,12,6)
    start=datetime.combine(day,dtime(0),TZ).astimezone(UTC)
    times=[start+timedelta(hours=i) for i in range(48)]
    h={'temperature_2m':[float(i) for i in range(48)],'precipitation':[1.0]*48,
       'snowfall':[.5]*48,'snow_depth':[.2]*48,'weather_code':[71]*48,
       'wind_speed_10m':[15]*48,'wind_gusts_10m':[35]*48}
    r=row(h,times,day)
    assert r['tmax_c']==19 and r['tmin_night_c']==19 and r['precip_day_mm']==12
    assert r['precip_night_mm']==12 and r['snow_depth_next_07_cm']==20
    assert r['wind_day_max_kmh']==15 and r['gust_night_max_kmh']==35
    e=aggregate_ensemble([r,dict(r,tmin_night_c=-15,gust_night_max_kmh=45)],31)
    assert e['gust_night_max_kmh']['p50']==40
    assert e['p_tmin_below_minus10_pct']==50 and e['p_snow_at_least_0_1cm_pct']==100
    assert e['tmin_night_c']['p50']==2
    h['precipitation'][8]=None
    assert row(h,times,day)['precip_day_mm'] is None
    for changed_day, hours in ((date(2026,3,28),11),(date(2026,10,24),13)):
        a,b,c=periods(changed_day)
        axis=[a+timedelta(hours=i) for i in range(27)]
        assert row({'precipitation':[1]*27},axis,changed_day)['precip_night_mm']==hours
        assert int((c-b).total_seconds()/3600)==hours
    assert complete_rows([{'name':'Test','rows':[dict(r,precip_night_mm=None),r]}],1)=={'Test':1}
    print('PASS: granice dzień/noc, DST, brak danych, jednostki śniegu, statystyki wiązek')

def save(path, content):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(content,encoding='utf-8')
    tmp.replace(path)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--output',default='.')
    args=parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    day=now().astimezone(TZ).date()
    def safe_collect(spec):
        try:
            return collect_model(spec,day)
        except (ValueError, KeyError, TypeError, OSError, RuntimeError) as err:
            return {'name':spec[0],'model_id':spec[1],'status':'error','errors':[str(err)],'cities':[]}
    with ThreadPoolExecutor(max_workers=len(MODELS)) as pool:
        models=list(pool.map(safe_collect, MODELS))
    for model in models:
        print(model['name'],model['status'],model.get('complete_core_days'),model['errors'],flush=True)
    report={'schema_version':2,'generated_utc':iso(now()),'start_date':day.isoformat(),
            'timezone':'Europe/Warsaw','source':'Open-Meteo (NOAA, ECMWF and DWD data)','models':models}
    p=Path(args.output)
    p.mkdir(parents=True,exist_ok=True)
    if all(m['status']=='error' for m in models):
        print('Brak odpowiedzi zawierających dane. Poprzedni raport pozostaje dostępny.',file=sys.stderr)
        return 1
    previous = p/'latest.json'
    if previous.exists():
        try:
            last = json.loads(previous.read_text(encoding='utf-8'))
            if last.get('start_date','') < report['start_date'] and last.get('schema_version') == 2:
                save(p/'previous.md',render(last))
        except (ValueError, KeyError, TypeError) as err:
            print(f'Nie można odczytać poprzedniego raportu: {err}',file=sys.stderr)
    save(p/'latest.json',json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    save(p/'latest.md',render(report))
    for city_index, filename in enumerate(('czestochowa.md','gliwice.md','mstow.md')):
        subset = {**report, 'models': [
            {**model, 'cities':model.get('cities',[])[city_index:city_index+1]}
            for model in models
        ]}
        save(p/filename,render(subset))
    return 0

if __name__=='__main__':
    sys.exit(main())

