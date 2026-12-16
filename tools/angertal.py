import gzip, json, urllib.request
from datetime import datetime, timedelta, timezone
NOW=datetime.now(timezone.utc); TZ=timezone(timedelta(hours=1)); H=150
def get(u):
    r=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"powder-tracker"}),timeout=60).read()
    try: r=gzip.decompress(r)
    except OSError: pass
    return r.decode("utf-8","replace")
def smet(urls):
    pick=next((u for p in ("/winter/","/jahr/","/woche/") for u in urls if p in u and "smet" in u),None)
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
        if t<NOW-timedelta(hours=H): continue
        rec={"t":t}
        for f in ("TA","PSUM","HS","RH"):
            if f in fields:
                try:
                    v=float(p[fields.index(f)])
                    if v!=nod: rec[f]=v
                except ValueError: pass
        rows.append(rec)
    return rows
d=json.loads(get("https://static.avalanche.report/eaws_weather_stations/linea.geojson"))
want=["Bad Gastein","Basis Böckstein","Stubnerkogel/Tal","Bad Hofgastein","Schlossalm","Stubnerkogel/Berg","Thomaseck Schnee","Kolm-Saigurn","Grossarltal","Rauris","Sportgastein/Bockartsee"]
seen=set()
for f in d["features"]:
    pr=f["properties"]; n=pr["name"]
    if not any(n.startswith(w) for w in want) or n in seen: continue
    seen.add(n)
    rows=smet(pr.get("dataURLs") or [])
    if not rows: print("--",n,"keine Reihe"); continue
    alt=f["geometry"]["coordinates"][2]
    start=NOW.replace(minute=0,second=0,microsecond=0)-timedelta(hours=H-6)
    out=[]
    for k in range(0,H-5,6):
        t0=start+timedelta(hours=k); t1=t0+timedelta(hours=6)
        seg=[r for r in rows if t0<=r["t"]<t1]
        ta=[r["TA"] for r in seg if "TA" in r]
        ta=[x-273.15 if x>200 else x for x in ta]
        ps=sum(r.get("PSUM",0) for r in seg); hs=[r["HS"]*100 for r in seg if "HS" in r]
        s=f"{t0.astimezone(TZ):%d.%Hh}:"
        if ta: s+=f"{min(ta):+.0f}..{max(ta):+.0f}°"
        if 0.2<=ps<200: s+=f"/{ps:.0f}mm"
        if hs: s+=f"/HS{hs[-1]:.0f}"
        out.append(s)
    print(f"\n{n} ({alt:.0f} m)\n   "+"  ".join(out))
