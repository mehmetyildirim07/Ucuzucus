"""Web sunucusu: arayüzü ve küçük bir JSON API'si sunar."""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from . import airports as A
from . import scanner as S

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
app = FastAPI(title="Ucuz Uçuş Avcısı")
STATIC = Path(__file__).parent / "static"


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/airports")
def api_airports(q: str = Query("", max_length=60)):
    return A.search(q, 10)


@app.get("/api/candidates")
def api_candidates(iata: str, radius: int = Query(300, ge=0, le=1000), cross: bool = True):
    if iata.upper() not in A.all_airports():
        raise HTTPException(404, "Havalimanı bulunamadı")
    return A.candidates(iata, radius, cross)


class ScanRequest(BaseModel):
    origins: list[str] = Field(min_length=1, max_length=A.MAX_PER_SIDE)
    dests: list[str] = Field(min_length=1, max_length=A.MAX_PER_SIDE)
    primary_origin: str
    primary_dest: str
    date: str
    return_date: str | None = None
    flex: int = Field(14, ge=0, le=14)
    currency: str = "TRY"
    adults: int = Field(1, ge=1, le=9)

    @field_validator("origins", "dests")
    @classmethod
    def known(cls, v: list[str]) -> list[str]:
        db = A.all_airports()
        v = list(dict.fromkeys(c.upper() for c in v))
        bad = [c for c in v if c not in db]
        if bad:
            raise ValueError(f"Bilinmeyen havalimanı: {', '.join(bad)}")
        return v

    @field_validator("date", "return_date")
    @classmethod
    def iso(cls, v):
        if v:
            date.fromisoformat(v)
        return v or None

    @field_validator("currency")
    @classmethod
    def cur(cls, v: str) -> str:
        v = v.upper()
        if v not in {"TRY", "EUR", "USD", "GBP"}:
            raise ValueError("Para birimi TRY, EUR, USD veya GBP olmalı")
        return v


@app.post("/api/scan")
def api_scan(req: ScanRequest):
    if set(req.origins) & set(req.dests):
        raise HTTPException(400, "Aynı havalimanı hem kalkış hem varış tarafında olamaz.")
    params = req.model_dump()
    params["primary_origin"] = req.primary_origin.upper()
    params["primary_dest"] = req.primary_dest.upper()
    job = S.start_scan(params)
    return {"id": job.id}


@app.get("/api/scan/{job_id}")
def api_scan_status(job_id: str):
    job = S.JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Tarama bulunamadı (sunucu yeniden başlatılmış olabilir).")
    return job.snapshot()


@app.get("/api/info")
def api_info():
    return {"mock": S.MOCK, "country": S.GOOGLE_COUNTRY}
