"""Havalimanı verisi, arama ve alternatif havalimanı seçimi."""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data" / "airports.json"

# Google Flights tek aramada her tarafta en fazla 7 havalimanı kabul ediyor.
MAX_PER_SIDE = 7

# Schengen bölgesi: alternatif havalimanı başka ülkedeyse, iki ülke de burada olmalı.
# Böylece Berlin için Prag/Poznań önerilir, İzmir için Yunanistan (Sisam, Sakız) önerilmez.
SCHENGEN = {
    "AT", "BE", "BG", "HR", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IS", "IT",
    "LV", "LI", "LT", "LU", "MT", "NL", "NO", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "CH",
}

_SRC = "ıİşŞğĞüÜöÖçÇâÂîÎûÛéÉèáàäëïóòúùñłŁńśźżčřšžýíå"
_DST = "iissgguuooccaaiiuueeeaaaeiooounlLnszzcrszyia"
assert len(_SRC) == len(_DST)
_TR = str.maketrans(_SRC, _DST)


def norm(s: str) -> str:
    """Türkçe ve aksanlı harfleri sadeleştirip küçük harfe çevirir."""
    return (s or "").translate(_TR).casefold().strip()


@lru_cache(maxsize=1)
def all_airports() -> dict[str, dict]:
    with open(DATA, encoding="utf-8") as f:
        rows = json.load(f)
    for a in rows:
        a["_search"] = norm(" ".join([a["iata"], a["name"], a["city"], a.get("kw", ""), a["country"]]))
        a["_city"] = norm(a["city"])
    return {a["iata"]: a for a in rows}


def public(a: dict, **extra) -> dict:
    out = {k: a[k] for k in ("iata", "name", "city", "cc", "country", "lat", "lon", "size", "routes")}
    out.update(extra)
    return out


def search(q: str, limit: int = 10) -> list[dict]:
    """Otomatik tamamlama için havalimanı/şehir arama."""
    qn = norm(q)
    if not qn:
        return []
    db = all_airports()
    if len(qn) == 3 and qn.upper() in db:
        exact = [db[qn.upper()]]
    else:
        exact = []
    scored = []
    for a in db.values():
        if a in exact:
            continue
        s = a["_search"]
        if qn not in s:
            continue
        score = 0
        if a["_city"].startswith(qn):
            score += 30
        if (" " + s).find(" " + qn) >= 0:
            score += 20
        score += a["size"] * 5 + min(a["routes"], 300) / 10
        scored.append((score, a))
    scored.sort(key=lambda t: -t[0])
    return [public(a) for a in exact + [a for _, a in scored]][:limit]


def km(a: dict, b: dict) -> float:
    r = 6371.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def border_ok(home: dict, other: dict) -> bool:
    return home["cc"] == other["cc"] or (home["cc"] in SCHENGEN and other["cc"] in SCHENGEN)


def candidates(iata: str, radius_km: float, cross_border: bool = True) -> list[dict]:
    """Seçilen havalimanına yakın alternatifler.

    Sıralama: önce seçilen havalimanı, sonra "önem" puanı. Puan, havalimanının
    rota sayısının logaritmasından mesafe cezası düşülerek hesaplanır: çok
    seferli ama biraz uzak bir havalimanı, yakın ama neredeyse seferi olmayan
    birinin önüne geçer. Hepsi döner; ilk MAX_PER_SIDE tanesi varsayılan olarak
    işaretlidir, kullanıcı arayüzden değiştirebilir.
    """
    db = all_airports()
    home = db[iata.upper()]
    out = []
    for a in db.values():
        if a["iata"] == home["iata"]:
            continue
        d = km(home, a)
        if d > radius_km:
            continue
        if not (border_ok(home, a) if cross_border else a["cc"] == home["cc"]):
            continue
        out.append((a, d))
    def score(t):
        a, d = t
        return math.log1p(a["routes"]) - 1.5 * (d / max(radius_km, 1))

    out.sort(key=score, reverse=True)
    result = [public(home, km=0, selected=True, primary=True)]
    for i, (a, d) in enumerate(out):
        result.append(public(a, km=round(d), selected=len(result) < MAX_PER_SIDE, primary=False))
    return result
