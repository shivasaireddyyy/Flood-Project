"""FloodShield backend: flood risk, safe houses, SOS, custom-dataset model."""
import io, json, math, time
from pathlib import Path

import joblib
import pandas as pd
import requests
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.model_selection import train_test_split

BASE = Path(__file__).parent
MODEL_PATH = BASE / "model.joblib"
SOS_LOG = BASE / "sos_log.json"
HEADERS = {"User-Agent": "FloodShield-student-project"}
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]

app = FastAPI(title="FloodShield")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


@app.get("/api/geocode")
def geocode(q: str):
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": q, "count": 5}, timeout=15).json()
    return [{"name": f"{x['name']}, {x.get('admin1', '')}, {x.get('country', '')}".replace(", ,", ","),
             "lat": x["latitude"], "lon": x["longitude"]} for x in r.get("results", [])]


@app.get("/api/risk")
def risk(lat: float, lon: float):
    try:
        w = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": lat, "longitude": lon, "past_days": 3, "forecast_days": 4,
            "daily": "precipitation_sum", "hourly": "precipitation", "timezone": "auto"}, timeout=20).json()
        daily = [x or 0 for x in w["daily"]["precipitation_sum"]]  # 3 past days + today + 3 ahead
        hourly = [x or 0 for x in w["hourly"]["precipitation"]]
    except Exception:
        raise HTTPException(502, "Could not reach the weather service. Check your internet connection.")
    past3, next3, peak = sum(daily[:3]), sum(daily[3:6]), max(hourly[72:] or [0])
    ratio = None
    try:
        f = requests.get("https://flood-api.open-meteo.com/v1/flood", params={
            "latitude": lat, "longitude": lon, "forecast_days": 7,
            "daily": "river_discharge,river_discharge_mean"}, timeout=20).json()
        d = [x for x in f["daily"]["river_discharge"] if x is not None]
        m = [x for x in f["daily"]["river_discharge_mean"] if x is not None]
        if d and m and sum(m) > 0:
            ratio = max(d) / (sum(m) / len(m))
    except Exception:
        pass
    score = min(40, next3 / 150 * 40) + min(20, past3 / 100 * 20) + min(10, peak / 30 * 10)
    if ratio and ratio > 1:
        score += min(30, (ratio - 1) * 15)
    score = round(min(100, score))
    level = "Low" if score < 25 else "Moderate" if score < 50 else "High" if score < 75 else "Severe"
    alerts = []
    if next3 > 100: alerts.append(f"Heavy rain expected: about {next3:.0f} mm over the next 3 days.")
    if peak > 20: alerts.append(f"Intense rainfall of up to {peak:.0f} mm in one hour is forecast.")
    if past3 > 60: alerts.append(f"{past3:.0f} mm fell in the last 3 days, so the ground is saturated.")
    if ratio and ratio > 1.5: alerts.append(f"River discharge is forecast at {ratio:.1f}x its normal level.")
    if not alerts: alerts.append("No flood alerts for this location right now.")
    return {"score": score, "level": level, "sos": score >= 75, "alerts": alerts,
            "factors": {"Past 3 days rain (mm)": round(past3, 1), "Next 3 days rain (mm)": round(next3, 1),
                        "Peak hourly rain (mm)": round(peak, 1),
                        "River discharge vs normal": round(ratio, 2) if ratio else "n/a"}}


QUERIES = {
    "shelter": ['["amenity"="shelter"]', '["emergency"="assembly_point"]', '["amenity"="townhall"]', '["amenity"="community_centre"]'],
    "police": ['["amenity"="police"]'],
    "hospital": ['["amenity"="hospital"]'],
}


def nearby_places(lat, lon, kind, radius):
    body = "".join(f"nwr{t}(around:{radius},{lat},{lon});" for t in QUERIES[kind])
    q = f"[out:json][timeout:25];({body});out center 60;"
    for url in OVERPASS:
        try:
            els = requests.post(url, data={"data": q}, headers=HEADERS, timeout=30).json()["elements"]
            break
        except Exception:
            els = None
    if els is None:
        raise HTTPException(502, "Map data service is busy. Try again in a minute.")
    out = []
    for e in els:
        c = e.get("center") or e
        if "lat" not in c: continue
        t = e.get("tags", {})
        out.append({"name": t.get("name") or t.get("operator") or kind.title(), "type": t.get("amenity") or t.get("emergency"),
                    "phone": t.get("phone") or t.get("contact:phone"), "lat": c["lat"], "lon": c["lon"],
                    "km": round(km(lat, lon, c["lat"], c["lon"]), 1)})
    return sorted(out, key=lambda x: x["km"])[:8]


@app.get("/api/nearby")
def nearby(lat: float, lon: float, kind: str = "shelter", radius: int = 15000):
    if kind not in QUERIES: raise HTTPException(400, "kind must be shelter, police or hospital")
    return nearby_places(lat, lon, kind, radius)


class SOS(BaseModel):
    lat: float
    lon: float
    score: int = 0
    auto: bool = False


@app.post("/api/sos")
def sos(s: SOS):
    log = json.loads(SOS_LOG.read_text()) if SOS_LOG.exists() else []
    log.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **s.model_dump()})
    SOS_LOG.write_text(json.dumps(log, indent=2))
    try:
        stations = nearby_places(s.lat, s.lon, "police", 20000)[:3]
    except HTTPException:
        stations = []
    return {"stations": stations, "emergency_number": "112"}


@app.post("/api/train")
async def train(file: UploadFile = File(...), target: str = Form("")):
    df = pd.read_csv(io.BytesIO(await file.read()))
    cols = {c.lower(): c for c in df.columns}
    t = cols.get(target.lower()) if target else next((cols[k] for k in ("flood", "floods", "label", "target", "floodprobability") if k in cols), df.columns[-1])
    if t is None: raise HTTPException(400, f"Column '{target}' not found. Columns: {list(df.columns)}")
    X = df.drop(columns=[t]).select_dtypes("number")
    if X.shape[1] == 0: raise HTTPException(400, "No numeric feature columns found.")
    med = X.median()
    X = X.fillna(med)
    y = df[t]
    if y.dtype == object: y = y.astype(str).str.lower().isin(["1", "yes", "true", "flood", "high"]).astype(int)
    regression = y.nunique() > 10
    y = y.fillna(y.median() if regression else 0)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42)
    model = (RandomForestRegressor if regression else RandomForestClassifier)(n_estimators=150, random_state=42, n_jobs=-1).fit(Xtr, ytr)
    joblib.dump({"model": model, "features": list(X.columns), "median": med.to_dict(), "regression": regression,
                 "lo": float(y.min()), "hi": float(y.max())}, MODEL_PATH)
    return {"target": t, "features": list(X.columns), "defaults": med.round(2).to_dict(), "rows": len(df),
            "metric": "R2" if regression else "Accuracy", "score": round(float(model.score(Xte, yte)), 3)}


class Features(BaseModel):
    values: dict


@app.post("/api/predict-model")
def predict_model(f: Features):
    if not MODEL_PATH.exists(): raise HTTPException(400, "Train a model first by uploading a dataset.")
    m = joblib.load(MODEL_PATH)
    row = pd.DataFrame([{k: float(f.values.get(k, m["median"][k])) for k in m["features"]}])
    if m["regression"]:
        p = float(m["model"].predict(row)[0])
        pct = (p - m["lo"]) / ((m["hi"] - m["lo"]) or 1) * 100
    else:
        proba = m["model"].predict_proba(row)[0]
        pct = float(proba[list(m["model"].classes_).index(1)] * 100) if 1 in m["model"].classes_ else 0.0
    pct = round(max(0, min(100, pct)))
    return {"score": pct, "level": "Low" if pct < 25 else "Moderate" if pct < 50 else "High" if pct < 75 else "Severe"}


# Must stay last so the /api routes above take priority
app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")
