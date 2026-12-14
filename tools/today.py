import gzip, json, urllib.request
from datetime import datetime, timedelta, timezone
NOW=datetime.now(timezone.utc); TZ=timezone(timedelta(hours=1))
def get(u):
    r=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"powder-tracker"}),timeout=60).read()
    try: r=gzip.decompress(r)
    except OSError: pass
    return r.decode("utf-8","replace")
def smet(urls, want=("TA","PSUM","HS")):
    pick=next((u for p in ("/woche/","/winter/","/jahr/") for u in urls if p in u and "smet" in u),None)
    if not pick: return []
    fields=[];nod=-777;tz=0;data=False;rows=[]
    for line in get(pick).splitlines():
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
        if t<NOW-timedelta(hours=40): continue
        rec={"t":t}
        for f in want:
            if f in fields:
                try:
                    v=float(p[fields.index(f)])
                    if v!=nod: rec[f]=v
                except ValueError: pass
        rows.append(rec)
    return rows
d=json.loads(get("https://static.avalanche.report/eaws_weather_stations/linea.geojson"))
pts=[]
for f in d["features"]:
    pr=f["properties"];g=f["geometry"]["coordinates"]
    if len(g)<3 or not (46.95<=g[1]<=47.8 and 12.3<=g[0]<=14.0): continue
    ta=pr.get("TA")
    if ta is None: continue
    ta=float(ta); ta=ta-273.15 if ta>200 else ta
    pts.append((g[2],ta,pr["name"],pr.get("date")))
# Nullgradgrenze jetzt (lineare Regression)
import statistics
xs=[p[0] for p in pts if p[0]>600]; ys=[p[1] for p in pts if p[0]>600]
mx,my=statistics.mean(xs),statistics.mean(ys)
b=sum((x-mx)*(y-my) for x,y in zip(xs,ys))/sum((x-mx)**2 for x in xs); a=my-b*mx
print(f"JETZT: n={len(xs)} Gradient {b*100:.2f} K/100m, Nullgradgrenze ~{-a/b:.0f} m, T(1000m)={a+b*1000:.1f} T(1500)={a+b*1500:.1f} T(2000)={a+b*2000:.1f}")
for lo in range(600,3200,300):
    band=[p for p in pts if lo<=p[0]<lo+300]
    if band: print(f"  {lo}-{lo+300}m n={len(band):2} T jetzt median {statistics.median([p[1] for p in band]):5.1f} min {min(p[1] for p in band):5.1f} max {max(p[1] for p in band):5.1f}")
names=["Bad Gastein","Grossarltal","Kolm-Saigurn","Stubnerkogel/Berg","Oebb Feuersang Hauptmessfeld","Hasseck_Schnee","Thomaseck Schnee","Sportgastein/Bockartsee","Schmittenhoehe","Loferer Alm","Obertauern","Rauris","Basis Böckstein","Sonnblick","St.Veit im Pongau"]
print("\nSTUNDENVERLAUF (°C / Niederschlag mm je 3 h / HS):")
for f in d["features"]:
    pr=f["properties"]
    if pr["name"] not in names: continue
    names.remove(pr["name"])
    rows=smet(pr.get("dataURLs") or [])
    if not rows: continue
    alt=f["geometry"]["coordinates"][2]
    line=[]
    start=NOW.replace(minute=0,second=0,microsecond=0)-timedelta(hours=36)
    for k in range(0,37,3):
        t0=start+timedelta(hours=k); t1=t0+timedelta(hours=3)
        seg=[r for r in rows if t0<=r["t"]<t1]
        ta=[r["TA"] for r in seg if "TA" in r]; ps=sum(r.get("PSUM",0) for r in seg); hs=[r["HS"] for r in seg if "HS" in r]
        tv=(sum(ta)/len(ta)) if ta else None
        if tv is not None and tv>200: tv-=273.15
        line.append(f"{t0.astimezone(TZ):%d.%H}h:{'' if tv is None else f'{tv:+.1f}'}{'' if ps<0.2 else f'/{ps:.1f}mm'}{'' if not hs else f'/HS{hs[-1]*100:.0f}'}")
    print(f"{pr['name'][:28]:28} {alt:5.0f}m  "+"  ".join(line))
