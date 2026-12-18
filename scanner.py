"""Tarama motoru.

Algoritma
---------
1. Her yön (gidiş, isteğe bağlı dönüş) için tarih penceresindeki her gün
   Google Flights'a TEK sorgu atılır: kalkış tarafındaki tüm seçili
   havalimanları × varış tarafındaki tüm seçili havalimanları (Google her
   tarafta 7'ye kadar kabul ediyor). ±14 gün iki yönde ≈ 58 sorgu.
2. Gelen bütün uçuşlar tek tabloya düşer. Her (tarih, kalkış, varış) için
   en ucuz uçuş tutulur.
3. "Normal süre" = asıl rotadaki (ör. ADB→BER) en kısa uçuş süresi; asıl
   rotada uçuş yoksa bütün sonuçlardaki en kısa süre. Bunun 2 katından
   uzun süren uçuşlar elenir (arayüzde istenirse görülebilir).
4. Gidiş ve dönüş bağımsız: dönüş başka bir havalimanından olabilir.
   İki yön birden aranırsa "en ucuz kombinasyon" ayrıca hesaplanır
   (dönüş, gidişin varış gününden sonra olmalı).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

log = logging.getLogger("ucuzucus")

CACHE_DIR = Path(os.environ.get("UCUZUCUS_CACHE", Path(__file__).resolve().parent.parent / ".cache"))
CACHE_VERSION = 2  # satır biçimi değişince artır: eski önbellek kayıtları kullanılmaz
CACHE_TTL = int(os.environ.get("UCUZUCUS_CACHE_TTL", 3 * 3600))  # saniye
WORKERS = int(os.environ.get("UCUZUCUS_WORKERS", 4))
MOCK = os.environ.get("UCUZUCUS_MOCK") == "1"
GOOGLE_COUNTRY = os.environ.get("UCUZUCUS_COUNTRY", "TR")  # fiyatın hangi ülkeden bakılmış gibi gösterileceği
LINK_LANG = os.environ.get("UCUZUCUS_LANG", "tr")  # açılan Google Flights sayfasının dili
SEARCH_LANG = "en"  # sayfayı İngilizce çekiyoruz: fli'nin ayrıştırıcısı bununla test ediliyor


# ---------------------------------------------------------------- günlük sorgu

def _hhmm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


# fli'nin havayolu kod tablosundaki eski/yanlış eşlemeler
AIRLINE_FIX = {"VF": "AJet"}


def _row_from_result(r, direction: str, day: str, currency: str, adults: int) -> dict | None:
    from fli.search import SearchFlights

    if r.price is None or not r.legs:
        return None
    first, last = r.legs[0], r.legs[-1]
    airlines = []
    for leg in r.legs:
        code = getattr(leg.airline, "name", "").lstrip("_")
        name = AIRLINE_FIX.get(code) or getattr(leg.airline, "value", str(leg.airline))
        if name not in airlines:
            airlines.append(name)
    # tek havayolu varsa Google'ın kendi gösterdiği adı tercih et (kütüphanenin kod tablosu bazen eski)
    if len(airlines) == 1 and getattr(r, "primary_airline_name", None):
        airlines = [r.primary_airline_name]
    try:
        url = SearchFlights().build_flight_booking_url(
            r, currency=currency, language=LINK_LANG, country=GOOGLE_COUNTRY,
            passenger_info=_passengers(adults),
        )
    except Exception:  # link kurulamazsa genel arama linki yeterli
        url = None
    code = lambda a: getattr(a, "name", str(a)).lstrip("_")  # noqa: E731
    return {
        "dir": direction,
        "date": day,
        "from": code(first.departure_airport),
        "to": code(last.arrival_airport),
        "price": float(r.price),
        "currency": r.currency or currency,
        "duration": int(r.duration),
        "stops": int(r.stops),
        "airlines": airlines,
        "dep": _hhmm(first.departure_datetime),
        "arr": _hhmm(last.arrival_datetime),
        "arr_date": last.arrival_datetime.date().isoformat(),
        "via": [code(leg.arrival_airport) for leg in r.legs[:-1]],
        "self_transfer": bool(r.self_transfer),
        "url": url,
    }


def _passengers(adults: int):
    from fli.models import PassengerInfo

    return PassengerInfo(adults=max(1, adults))


def fetch_day(direction: str, origins: list[str], dests: list[str], day: str,
              currency: str, adults: int) -> list[dict]:
    """Bir gün için tek Google Flights sorgusu → normalize edilmiş satırlar."""
    if MOCK:
        return _mock_day(direction, origins, dests, day, currency)

    from fli.models import Airport, FlightSearchFilters, FlightSegment
    from fli.models.google_flights.base import SortBy, TripType

    seg = FlightSegment(
        departure_airport=[[getattr(Airport, c), 0] for c in origins],
        arrival_airport=[[getattr(Airport, c), 0] for c in dests],
        travel_date=day,
    )
    filters = FlightSearchFilters(
        trip_type=TripType.ONE_WAY,
        passenger_info=_passengers(adults),
        flight_segments=[seg],
        sort_by=SortBy.CHEAPEST,
    )
    from fli.search import SearchFlights

    results = SearchFlights().search(filters, currency=currency, language=SEARCH_LANG, country=GOOGLE_COUNTRY) or []
    rows = []
    for r in results:
        row = _row_from_result(r, direction, day, currency, adults)
        if row:
            rows.append(row)
    return rows


def _mock_day(direction, origins, dests, day, currency) -> list[dict]:
    """Google'a gitmeden test için sahte ama tutarlı veri."""
    rnd = random.Random(f"{direction}{day}{origins}{dests}")
    time.sleep(0.05)
    rows = []
    for o in origins:
        for d in dests:
            if rnd.random() < 0.35:
                continue
            for _ in range(rnd.randint(1, 3)):
                stops = rnd.choice([0, 0, 1, 1, 2])
                dur = 180 + stops * rnd.randint(90, 420)
                base = 2500 if currency == "TRY" else 70
                price = round(base * (0.6 + rnd.random() * 2.2) * (1 + 0.15 * stops), 0)
                rows.append({
                    "dir": direction, "date": day, "from": o, "to": d, "price": price, "currency": currency,
                    "duration": dur, "stops": stops, "airlines": [rnd.choice(["Pegasus", "AJet", "SunExpress", "Turkish Airlines", "Wizz Air"])],
                    "dep": f"{rnd.randint(5, 22):02d}:{rnd.choice(['05', '30', '45'])}", "arr": "—", "arr_date": day,
                    "via": ["IST"] * stops, "self_transfer": False,
                    "url": f"https://www.google.com/travel/flights?q=Flights%20from%20{o}%20to%20{d}%20on%20{day}",
                })
    return rows


# ---------------------------------------------------------------- önbellek

class Cache:
    def __init__(self, folder: Path, ttl: int):
        self.folder, self.ttl = folder, ttl
        self.lock = threading.Lock()
        folder.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.folder / (hashlib.sha1(key.encode()).hexdigest() + ".json")

    def get(self, key: str):
        p = self._path(key)
        try:
            if time.time() - p.stat().st_mtime > self.ttl:
                return None
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return None

    def put(self, key: str, value) -> None:
        p = self._path(key)
        tmp = p.with_suffix(".tmp")
        with self.lock:
            tmp.write_text(json.dumps(value))
            tmp.replace(p)


CACHE = Cache(CACHE_DIR, CACHE_TTL)


# ---------------------------------------------------------------- iş (job)

@dataclass
class Job:
    id: str
    params: dict
    total: int = 0
    done: int = 0
    failed: int = 0
    status: str = "running"  # running | done | error
    message: str = ""
    errors: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    result: dict | None = None
    started: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "id": self.id, "status": self.status, "message": self.message,
                "total": self.total, "done": self.done, "failed": self.failed,
                "errors": self.errors[:5], "elapsed": round(time.time() - self.started, 1),
                "result": self.result,
            }


JOBS: dict[str, Job] = {}


def date_window(center: str, flex: int) -> list[str]:
    from fli.models.google_flights.base import earliest_searchable_date

    c = date.fromisoformat(center)
    first_ok = earliest_searchable_date()
    days = [c + timedelta(days=i) for i in range(-flex, flex + 1)]
    return [d.isoformat() for d in days if d >= first_ok and d <= date.today() + timedelta(days=330)]


def start_scan(params: dict) -> Job:
    job = Job(id=uuid.uuid4().hex[:10], params=params)
    JOBS[job.id] = job
    # eski işleri temizle
    for k in [k for k, j in JOBS.items() if time.time() - j.started > 6 * 3600]:
        JOBS.pop(k, None)
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def _run(job: Job) -> None:
    p = job.params
    tasks = []  # (direction, froms, tos, day)
    for day in date_window(p["date"], p["flex"]):
        tasks.append(("out", p["origins"], p["dests"], day))
    if p.get("return_date"):
        for day in date_window(p["return_date"], p["flex"]):
            tasks.append(("ret", p["dests"], p["origins"], day))
    job.total = len(tasks)
    if not tasks:
        job.status, job.message = "error", "Seçilen tarih aralığında aranabilir gün yok (geçmiş tarih olabilir)."
        return

    def one(t):
        direction, froms, tos, day = t
        key = json.dumps([CACHE_VERSION, direction, sorted(froms), sorted(tos), day, p["currency"], p["adults"], GOOGLE_COUNTRY, MOCK])
        cached = CACHE.get(key)
        if cached is not None:
            return cached
        rows = fetch_day(direction, froms, tos, day, p["currency"], p["adults"])
        CACHE.put(key, rows)
        return rows

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(one, t): t for t in tasks}
        for fut in as_completed(futs):
            t = futs[fut]
            try:
                rows = fut.result()
                with job.lock:
                    job.rows.extend(rows)
                    job.done += 1
            except Exception as e:  # tek günün hatası taramayı durdurmasın
                log.warning("gün başarısız %s %s: %s", t[0], t[3], e)
                with job.lock:
                    job.done += 1
                    job.failed += 1
                    msg = f"{t[3]}: {type(e).__name__}: {str(e)[:160]}"
                    if len(job.errors) < 20:
                        job.errors.append(msg)

    if job.failed == job.total:
        job.status = "error"
        job.message = ("Hiçbir gün için sonuç alınamadı. Google isteği engellemiş ya da sayfa yapısı değişmiş olabilir. "
                       "Birkaç dakika sonra tekrar dene; sorun sürerse README'deki «Sorun giderme» adımıyla fli kütüphanesini güncelle.")
        return
    try:
        job.result = analyze(job.rows, p)
        job.status = "done"
        if job.failed:
            job.message = f"{job.failed} gün için sonuç alınamadı; sonuçlar eksik olabilir."
    except Exception as e:
        log.exception("analiz hatası")
        job.status, job.message = "error", f"Analiz hatası: {e}"


# ---------------------------------------------------------------- analiz

def analyze(rows: list[dict], p: dict) -> dict:
    out = {"out": _analyze_dir([r for r in rows if r["dir"] == "out"], p["primary_origin"], p["primary_dest"], p["date"])}
    if p.get("return_date"):
        out["ret"] = _analyze_dir([r for r in rows if r["dir"] == "ret"], p["primary_dest"], p["primary_origin"], p["return_date"])
        target = (date.fromisoformat(p["return_date"]) - date.fromisoformat(p["date"])).days
        out["combo"] = _best_combo(out["out"]["best"], out["ret"]["best"], target)
    out["currency"] = p["currency"]
    return out


def _analyze_dir(rows: list[dict], home_from: str, home_to: str, center: str) -> dict:
    if not rows:
        return {"best": [], "too_long": [], "days": [], "pairs": [], "normal": None, "baseline": None, "baseline_day": None}
    # 1) normal süre: asıl rotadaki en kısa uçuş, yoksa genel en kısa
    primary = [r for r in rows if r["from"] == home_from and r["to"] == home_to]
    normal = min(r["duration"] for r in (primary or rows))
    limit = 2 * normal

    # 2) her (tarih, kalkış, varış) için en ucuz — süre sınırına uyanlar ve uymayanlar ayrı
    def cheapest(rs):
        best = {}
        for r in rs:
            k = (r["date"], r["from"], r["to"])
            if k not in best or r["price"] < best[k]["price"]:
                best[k] = r
        return sorted(best.values(), key=lambda r: (r["price"], r["duration"]))

    ok = cheapest([r for r in rows if r["duration"] <= limit])
    too_long = cheapest([r for r in rows if r["duration"] > limit])[:50]

    # 3) gün şeridi: her günün en ucuzu
    days = {}
    for r in ok:
        if r["date"] not in days or r["price"] < days[r["date"]]["price"]:
            days[r["date"]] = r
    # 4) havalimanı çiftleri: her çiftin pencere içindeki en ucuzu
    pairs = {}
    for r in ok:
        k = (r["from"], r["to"])
        if k not in pairs or r["price"] < pairs[k]["price"]:
            pairs[k] = r
    # 5) karşılaştırma: asıl rota, seçilen günde ve pencere içinde
    prim_ok = [r for r in ok if r["from"] == home_from and r["to"] == home_to]
    baseline_day = next((r for r in prim_ok if r["date"] == center), None)
    baseline = prim_ok[0] if prim_ok else None
    return {
        "best": ok[:300],
        "too_long": too_long,
        "days": sorted(days.values(), key=lambda r: r["date"]),
        "pairs": sorted(pairs.values(), key=lambda r: r["price"]),
        "normal": normal,
        "limit": limit,
        "baseline": baseline,
        "baseline_day": baseline_day,
    }


COMBO_STAY_SLACK = 7  # planlanan kalış süresinden en fazla bu kadar gece sapabilir


def _best_combo(outs: list[dict], rets: list[dict], target_nights: int) -> dict | None:
    """En ucuz gidiş + dönüş; kalış süresi planlanan sürenin ±COMBO_STAY_SLACK gece çevresinde."""
    lo, hi = max(1, target_nights - COMBO_STAY_SLACK), target_nights + COMBO_STAY_SLACK
    best = None
    for o in outs[:200]:
        for r in rets[:200]:
            if r["date"] <= o["arr_date"]:
                continue
            nights = (date.fromisoformat(r["date"]) - date.fromisoformat(o["arr_date"])).days
            if not lo <= nights <= hi:
                continue
            total = o["price"] + r["price"]
            if best is None or total < best["total"]:
                best = {"out": o, "ret": r, "total": total, "nights": nights}
    return best
