#!/usr/bin/env python3
"""Powder Tracker: holt offizielle Schneehöhen-Messwerte (GeoSphere Austria TAWES,
Lawinenwarndienst Tirol/Euregio), führt einen Verlauf und baut einen Tagesreport.
Nur Standardbibliothek. Läuft per GitHub Actions täglich."""
import csv, json, math, os, re, sys, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Vienna")
ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")
BBOX = dict(lat_min=46.75, lat_max=47.95, lon_min=9.50, lon_max=14.30)
GS = "https://dataset.api.hub.geosphere.at/v1/station"
LWD_GEOJSON = [  # (url, quelle, link)
    ("https://static.avalanche.report/weather_stations/stations.geojson", "LWD Tirol", "https://lawinen.report/weather/stations"),
]
SBG_JS = "https://www.salzburg.gv.at/lawine/Station.js"
OOE_XML = "https://www.bogner-lehner.eu/content/stationen/weatherStationOoe.xml"
NOW = datetime.now(timezone.utc)
LOG = []


def log(*a):
    msg = " ".join(str(x) for x in a)
    LOG.append(msg)
    print(msg, flush=True)


def get_text(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "powder-tracker/1.0 (private snow log)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"GET failed {url[:140]}: {last}")


def get_json(url):
    return json.loads(get_text(url))


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = 0.5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2
    return 12742 * math.asin(math.sqrt(a))


def in_bbox(lat, lon):
    return BBOX["lat_min"] <= lat <= BBOX["lat_max"] and BBOX["lon_min"] <= lon <= BBOX["lon_max"]


def parse_ts(s):
    if not s:
        return None
    s = str(s).replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=TZ)
    return d.astimezone(timezone.utc)


def num(v):
    try:
        if v is None or v == "":
            return None
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- GeoSphere
def geosphere():
    """Returns {station_key: {...meta, series:[(utc, hs)]}} for TAWES stations with snow depth."""
    out = {}
    meta = get_json(f"{GS}/historical/tawes-v1-10min/metadata")
    params = meta.get("parameters", [])
    snow = None
    for p in params:
        if p.get("name", "").upper() in ("SH", "HS", "SCHNEE", "SCHNEEHOEHE"):
            snow = p["name"]
            break
    if not snow:
        for p in params:
            txt = (str(p.get("long_name", "")) + " " + str(p.get("desc", ""))).lower()
            if ("schneeh" in txt or "snow depth" in txt or "snow height" in txt) and "neu" not in txt:
                snow = p["name"]
                break
    log("GeoSphere Schnee-Parameter:", snow, "| verfügbar:", [p.get("name") for p in params][:60])
    if not snow:
        return out
    stations = [s for s in meta.get("stations", []) if s.get("is_active", True)
                and num(s.get("lat")) and in_bbox(float(s["lat"]), float(s["lon"]))]
    log("GeoSphere Stationen im Gebiet:", len(stations))
    start = (NOW - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M")
    end = NOW.strftime("%Y-%m-%dT%H:%M")
    for i in range(0, len(stations), 25):
        chunk = stations[i:i + 25]
        q = urllib.parse.urlencode({"parameters": snow, "station_ids": ",".join(str(s["id"]) for s in chunk),
                                    "start": start, "end": end, "output_format": "geojson"})
        try:
            d = get_json(f"{GS}/historical/tawes-v1-10min?{q}")
        except Exception as e:  # noqa
            log("GeoSphere Datenabruf Fehler:", e)
            continue
        ts = [parse_ts(t) for t in d.get("timestamps", [])]
        for f in d.get("features", []):
            pr = f.get("properties", {})
            sid = str(pr.get("station"))
            vals = (pr.get("parameters", {}).get(snow, {}) or {}).get("data", [])
            series = [(t, num(v)) for t, v in zip(ts, vals) if t and num(v) is not None and num(v) >= 0]
            if not series:
                continue
            m = next((s for s in chunk if str(s["id"]) == sid), {})
            out["gs-" + sid] = dict(source="GeoSphere", id=sid, name=str(m.get("name", sid)).title(),
                                    alt=num(m.get("altitude")), lat=float(m.get("lat")), lon=float(m.get("lon")),
                                    series=series,
                                    link="https://data.hub.geosphere.at/dataset/tawes-v1-10min")
    log("GeoSphere Stationen mit Schneehöhe:", len(out))
    return out


# ---------------------------------------------------------------- Lawinenwarndienste
def lwd_entry(src, link, sid, name, lat, lon, alt, v, t):
    hs = num(v.get("HS"))
    if hs is None or not in_bbox(lat, lon):
        return None
    return dict(source=src, id=str(sid), name=str(name), alt=alt, lat=lat, lon=lon, hs=max(0.0, hs),
                hsd24=num(v.get("HSD24")), hsd48=num(v.get("HSD48")), hsd72=num(v.get("HSD72")),
                time=t, link=link)


def lwd_geojson():
    out = {}
    for url, src, link in LWD_GEOJSON:
        try:
            d = get_json(url)
        except Exception as e:  # noqa
            log(src, "Fehler:", e)
            continue
        n = 0
        for f in d.get("features", []):
            pr = f.get("properties", {})
            g = (f.get("geometry") or {}).get("coordinates") or []
            if len(g) < 2:
                continue
            alt = num(g[2]) if len(g) > 2 else None
            sid = pr.get("LWD-Nummer") or f.get("id") or pr.get("name")
            e = lwd_entry(src, link, sid, pr.get("name", sid), float(g[1]), float(g[0]), alt, pr, parse_ts(pr.get("date")))
            if e:
                out[f"{src}-{sid}"] = e
                n += 1
        log(src, "Stationen mit Schneehöhe im Gebiet:", n)
    return out


def lwd_salzburg():
    out = {}
    txt = get_text(SBG_JS)
    body = txt[txt.index("{"): txt.rindex("}") + 1]
    d = json.loads(body)
    for region, lst in d.items():
        for st in lst:
            v = (st.get("measuredData") or {}).get("values") or {}
            end = (st.get("measuredData") or {}).get("hsEnd")
            t = datetime.fromtimestamp(end / 1000, timezone.utc) if end else None
            name = re.sub(r"\s*\(\d+ ?m\)\s*$", "", str(st.get("title") or st.get("name")))
            e = lwd_entry("LWD Salzburg", "https://www.salzburg.gv.at/lawine/#/table", st.get("id"), name,
                          float(st["latitude"]), float(st["longitude"]), num(st.get("altitude")), v, t)
            if e:
                out[f"sbg-{st.get('id')}"] = e
    log("LWD Salzburg Stationen mit Schneehöhe:", len(out))
    return out


def lwd_ooe():
    """LWD OÖ (CAAML-XML). Nimmt nur Stationen mit aktueller Schneehöhe."""
    out = {}
    txt = get_text(OOE_XML)
    sites = re.findall(r"<Site>(.*?)</Site>", txt, re.S)
    hs_tags = 0
    for site in sites:
        name = re.search(r"<ObsPoint><name>(.*?)</name>", site)
        pos = re.search(r"<gml:pos>([\d.]+) ([\d.]+)</gml:pos>", site)
        elev = re.search(r"<position>([\d.]+)</position>", site)
        when = re.search(r"<dateTimeReport>(.*?)</dateTimeReport>", site)
        hs = re.search(r"<(?:\w+:)?(?:hS|HS|snowHeight|HeightSnow)[^>]*>\s*([\d.]+)", site)
        if not (name and pos and hs):
            continue
        hs_tags += 1
        lat, lon = float(pos.group(1)), float(pos.group(2))
        e = lwd_entry("LWD OÖ", "https://www.land-oberoesterreich.gv.at/lawinenwarndienst.htm", name.group(1), name.group(1),
                      lat, lon, num(elev.group(1)) if elev else None, {"HS": hs.group(1)}, parse_ts(when.group(1) if when else None))
        if e:
            out["ooe-" + name.group(1)] = e
    log("LWD OÖ:", len(sites), "Stationen im XML,", hs_tags, "mit Schneehöhe")
    if sites and not hs_tags:
        log("LWD OÖ Tags:", sorted(set(re.findall(r"<([\w:]+)[ >]", txt)))[:80])
    return out


def dedupe(stations):
    """Gleiche Station aus mehreren Quellen nur einmal: LWD vor GeoSphere."""
    prio = {"LWD Salzburg": 0, "LWD Tirol": 1, "LWD Steiermark": 2, "LWD OÖ": 3, "GeoSphere": 4}
    keep = {}
    for k, s in sorted(stations.items(), key=lambda kv: prio.get(kv[1]["source"], 9)):
        dup = any(km(s["lat"], s["lon"], o["lat"], o["lon"]) < 0.4 and abs((s["alt"] or 0) - (o["alt"] or 0)) < 60
                  for o in keep.values())
        if not dup:
            keep[k] = s
    log("Stationen nach Abgleich:", len(keep), "von", len(stations))
    return keep


# ---------------------------------------------------------------- Verlauf
DAILY = os.path.join(DATA, "tageswerte.csv")
FIELDS = ["datum", "station_key", "quelle", "station", "seehoehe", "hs_cm", "messzeit"]


def load_daily():
    rows = {}
    if os.path.exists(DAILY):
        with open(DAILY, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                rows[(r["datum"], r["station_key"])] = r
    return rows


def save_daily(rows):
    os.makedirs(DATA, exist_ok=True)
    with open(DAILY, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for k in sorted(rows):
            w.writerow(rows[k])


def value_near(series, target, tol_min=90):
    best = None
    for t, v in series:
        dt = abs((t - target).total_seconds()) / 60
        if dt <= tol_min and (best is None or dt < best[0]):
            best = (dt, v, t)
    return best


def morning(day):  # 07:00 Ortszeit als Tagesstichwert
    return datetime(day.year, day.month, day.day, 7, 0, tzinfo=TZ).astimezone(timezone.utc)


def update_daily(rows, stations):
    today = NOW.astimezone(TZ).date()
    for key, s in stations.items():
        if s["source"] == "GeoSphere":
            for back in range(0, 15):
                day = today - timedelta(days=back)
                hit = value_near(s["series"], morning(day))
                if hit:
                    rows[(day.isoformat(), key)] = dict(datum=day.isoformat(), station_key=key, quelle=s["source"],
                                                        station=s["name"], seehoehe=s["alt"] or "", hs_cm=round(hit[1]),
                                                        messzeit=hit[2].astimezone(TZ).strftime("%Y-%m-%d %H:%M"))
        else:
            t = s.get("time")
            if t and (NOW - t) < timedelta(hours=30):
                day = t.astimezone(TZ).date()
                prev = rows.get((day.isoformat(), key))
                if prev and prev.get("messzeit"):
                    try:
                        pt = datetime.strptime(prev["messzeit"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ).astimezone(timezone.utc)
                        if abs((pt - morning(day)).total_seconds()) <= abs((t - morning(day)).total_seconds()):
                            continue  # Morgenwert (07:00) behalten
                    except ValueError:
                        pass
                rows[(day.isoformat(), key)] = dict(datum=day.isoformat(), station_key=key, quelle=s["source"],
                                                    station=s["name"], seehoehe=s["alt"] or "", hs_cm=round(s["hs"]),
                                                    messzeit=t.astimezone(TZ).strftime("%Y-%m-%d %H:%M"))
    return rows


def history(rows, key, days=14):
    today = NOW.astimezone(TZ).date()
    out = []
    for back in range(days - 1, -1, -1):
        day = (today - timedelta(days=back)).isoformat()
        r = rows.get((day, key))
        out.append([day, int(float(r["hs_cm"])) if r and r["hs_cm"] != "" else None])
    return out


# ---------------------------------------------------------------- Kennzahlen
def metrics(key, s, rows):
    hist = history(rows, key)
    if s["source"] == "GeoSphere":
        last_t, last_v = s["series"][-1]

        def delta(h):
            hit = value_near(s["series"], last_t - timedelta(hours=h), 60)
            return None if not hit else round(last_v - hit[1])
        hs, d24, d48, d72, t = round(last_v), delta(24), delta(48), delta(72), last_t
    else:
        hs, t = round(s["hs"]), s.get("time")
        d24, d48, d72 = [None if s.get(k) is None else round(s[k]) for k in ("hsd24", "hsd48", "hsd72")]
    vals = [v for _, v in hist[-8:]]
    new7 = sum(max(0, b - a) for a, b in zip(vals, vals[1:]) if a is not None and b is not None)
    stale = t is None or (NOW - t) > timedelta(hours=12)
    return dict(hs=hs, d24=d24, d48=d48, d72=d72, new7=new7, hist=hist,
                time=t.astimezone(TZ).strftime("%d.%m. %H:%M") if t else "?", stale=stale)


def assign(areas, stations):
    res = []
    for a in areas:
        cands = []
        for key, s in stations.items():
            if "laserscanner" in s["name"].lower():  # Hang-Scanner, kein Messfeld
                continue
            dist = km(a["lat"], a["lon"], s["lat"], s["lon"])
            if dist <= 18:
                cands.append((dist, key, s))
        berg = [c for c in cands if (c[2]["alt"] or 0) >= 1300 and (c[2]["alt"] or 0) <= a["top"] + 500 and c[0] <= 14]
        no_d24 = lambda st: st["source"] != "GeoSphere" and st.get("hsd24") is None
        tier = lambda d: 0 if d <= 5 else (1 if d <= 10 else 2)
        zero = lambda st: (st.get("hs") if st["source"] != "GeoSphere" else st["series"][-1][1]) == 0
        berg.sort(key=lambda c: (no_d24(c[2]), zero(c[2]), tier(c[0]), -(c[2]["alt"] or 0), c[0]))
        if a.get("prefer"):  # manuell gewählte Hauptstation (Name enthält ...)
            pref = [c for c in cands if a["prefer"].lower() in c[2]["name"].lower()]
            berg = pref + [c for c in berg if c not in pref]
        rest = sorted(cands, key=lambda c: c[0])
        chosen, seen = [], set()
        for c in berg[:2] + rest:
            if c[1] not in seen and len(chosen) < 3:
                chosen.append(c)
                seen.add(c[1])
        res.append((a, chosen))
    return res


# ---------------------------------------------------------------- Report
def build(areas, stations, rows):
    report = []
    for a, chosen in assign(areas, stations):
        sts = []
        for dist, key, s in chosen:
            m = metrics(key, s, rows)
            sts.append(dict(key=key, name=s["name"], alt=s["alt"], source=s["source"], link=s["link"],
                            dist=round(dist, 1), lat=round(s["lat"], 5), lon=round(s["lon"], 5), **m))
        main = next((x for x in sts if not x["stale"] and (x["alt"] or 0) >= 1300), sts[0] if sts else None)
        report.append(dict(area=a, main=main, stations=sts))
    def score(r):
        m = r["main"]
        if not m or m["stale"]:
            return (-1, -1, -1)
        return (m["d24"] or 0, m["d72"] or 0, m["hs"] or 0)
    report.sort(key=score, reverse=True)
    return report


def write_outputs(report, stations):
    os.makedirs(DOCS, exist_ok=True)
    stamp = NOW.astimezone(TZ)
    payload = dict(generated=stamp.strftime("%Y-%m-%d %H:%M"), areas=report, log=LOG[-40:],
                   all_stations=sorted([dict(name=s["name"], alt=s["alt"], source=s["source"],
                                             hs=metrics(k, s, ROWS)["hs"], d24=metrics(k, s, ROWS)["d24"])
                                        for k, s in stations.items()], key=lambda x: -(x["alt"] or 0)))
    with open(os.path.join(DOCS, "data.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)
    with open(os.path.join(ROOT, "template.html"), encoding="utf-8") as fh:
        tpl = fh.read()
    html = tpl.replace("/*__DATA__*/null", json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/"))
    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    os.makedirs(os.path.join(DATA, "reports"), exist_ok=True)
    with open(os.path.join(DATA, "reports", stamp.strftime("%Y-%m-%d") + ".json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    with open(os.path.join(ROOT, "skigebiete.json"), encoding="utf-8") as fh:
        AREAS = json.load(fh)
    stations = {}
    for fn in (lwd_salzburg, lwd_geojson, geosphere):
        try:
            stations.update(fn())
        except Exception as e:  # noqa
            log(fn.__name__, "FEHLER:", e)
    if not stations:
        log("Keine Stationsdaten erhalten – Abbruch ohne Überschreiben.")
        sys.exit(1)
    fresh = {}
    for k, s in stations.items():
        t = s.get("time") or (s["series"][-1][0] if s.get("series") else None)
        if t and NOW - t < timedelta(hours=36):
            fresh[k] = s
    log("Aktuelle Stationen (<36 h):", len(fresh), "von", len(stations))
    stations = dedupe(fresh)
    ROWS = update_daily(load_daily(), stations)
    save_daily(ROWS)
    write_outputs(build(AREAS, stations, ROWS), stations)
    log("Fertig:", len(stations), "Stationen,", len(AREAS), "Skigebiete")
