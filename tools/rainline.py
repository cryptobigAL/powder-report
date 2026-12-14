"""Regen-/Schneefallgrenze: wertet TA, HS, PSUM der letzten 48 h aller EAWS-Stationen im Gebiet aus."""
import gzip, json, sys, urllib.request, statistics
from datetime import datetime, timedelta, timezone
NOW = datetime.now(timezone.utc)
BOX = (46.95, 47.80, 12.30, 14.00)
def get(u):
    r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "powder-tracker"}), timeout=60).read()
    try: r = gzip.decompress(r)
    except OSError: pass
    return r.decode("utf-8", "replace")
def smet(urls):
    pick = next((u for p in ("/woche/", "/winter/", "/jahr/", "/all/") for u in urls if p in u and "smet" in u), None)
    if not pick: return None
    txt = get(pick); fields=[]; nod=-777; tz=0; data=False; rows=[]
    for line in txt.splitlines():
        line=line.strip()
        if not line: continue
        if line.upper().startswith("[DATA]"): data=True; continue
        if not data:
            if "=" in line:
                k,v=[x.strip() for x in line.split("=",1)]
                if k.lower()=="fields": fields=v.split()
                if k.lower()=="nodata": nod=float(v)
                if k.lower()=="tz": tz=float(v)
            continue
        p=line.split()
        if len(p)!=len(fields): continue
        try: t=datetime.fromisoformat(p[0])
        except ValueError: continue
        if t.tzinfo is None: t=t.replace(tzinfo=timezone(timedelta(hours=tz)))
        t=t.astimezone(timezone.utc)
        if t < NOW-timedelta(hours=60): continue
        rec={"t":t}
        for f in ("TA","HS","PSUM","RH"):
            if f in fields:
                try:
                    v=float(p[fields.index(f)])
                    if v!=nod: rec[f]=v
                except ValueError: pass
        rows.append(rec)
    return rows, fields
d = json.loads(get("https://static.avalanche.report/eaws_weather_stations/linea.geojson"))
out=[]; shown=False
for f in d["features"]:
    pr=f["properties"]; g=f["geometry"]["coordinates"]
    lat,lon=g[1],g[0]; alt=g[2] if len(g)>2 else None
    if not (BOX[0]<=lat<=BOX[1] and BOX[2]<=lon<=BOX[3]) or not alt or alt<700: continue
    try: res=smet(pr.get("dataURLs") or [])
    except Exception as e: continue
    if not res: continue
    rows,fields=res
    if not shown: print("FIELDS", fields); shown=True
    def at(h):
        tgt=NOW-timedelta(hours=h); c=[r for r in rows if "HS" in r and abs((r["t"]-tgt).total_seconds())<3*3600]
        return min(c,key=lambda r:abs((r["t"]-tgt).total_seconds()))["HS"]*100 if c else None
    ta=[r["TA"] for r in rows if "TA" in r and r["t"]>=NOW-timedelta(hours=48)]
    ps=[r.get("PSUM",0) for r in rows if r["t"]>=NOW-timedelta(hours=48)]
    hsmax=max([r["HS"]*100 for r in rows if "HS" in r and r["t"]>=NOW-timedelta(hours=48)] or [None]) if any("HS" in r for r in rows) else None
    h0,h24,h48=at(0),at(24),at(48)
    wet=[r["TA"] for r in rows if r["t"]>=NOW-timedelta(hours=48) and r.get("PSUM",0)>0.1 and "TA" in r]
    out.append(dict(name=pr["name"],alt=round(alt),lat=lat,lon=lon,op=str(pr.get("operator"))[:14],
        hs=None if h0 is None else round(h0), d24=None if None in (h0,h24) else round(h0-h24), d48=None if None in (h0,h48) else round(h0-h48),
        hsmax=None if hsmax is None else round(hsmax),
        tmax=round(max(ta),1) if ta else None, tmean=round(sum(ta)/len(ta),1) if ta else None,
        hrs_plus=round(sum(1 for x in ta if x>0.5)*(48/len(ta)),0) if ta else None,
        psum=round(sum(ps),1), twet=round(sum(wet)/len(wet),1) if wet else None))
out.sort(key=lambda x:x["alt"])
reg=lambda s: "GASTEIN/GROSSARL" if 47.0<=s["lat"]<=47.35 and 12.95<=s["lon"]<=13.35 else ""
print(f"{'Station':34} {'Betr.':14} {'Höhe':>5} {'HS':>4} {'d24':>4} {'d48':>4} {'Tmax':>5} {'Tmit':>5} {'h>0':>4} {'Nied':>5} {'T@Nied':>6}")
for s in out:
    print(f"{s['name'][:34]:34} {s['op']:14} {s['alt']:5} {str(s['hs']):>4} {str(s['d24']):>4} {str(s['d48']):>4} {str(s['tmax']):>5} {str(s['tmean']):>5} {str(s['hrs_plus']):>4} {str(s['psum']):>5} {str(s['twet']):>6} {reg(s)}")
print("\nHÖHENBÄNDER (Median):")
for lo in range(700,3200,300):
    b=[s for s in out if lo<=s["alt"]<lo+300]
    if not b: continue
    med=lambda k: statistics.median([s[k] for s in b if s[k] is not None]) if any(s[k] is not None for s in b) else None
    print(f"{lo}-{lo+300} m: n={len(b):2}  ΔHS48 {med('d48')}  Tmax {med('tmax')}  Tmittel {med('tmean')}  Std>0°C {med('hrs_plus')}  T bei Niederschlag {med('twet')}")
