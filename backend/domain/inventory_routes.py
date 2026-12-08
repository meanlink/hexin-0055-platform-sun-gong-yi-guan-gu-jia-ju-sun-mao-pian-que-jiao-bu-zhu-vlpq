from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain.benches import InsertForm, bench, catalogue, joint, stock
from domain.gauges import GaugeForm, gauge_view, reference, register

router = APIRouter(tags=["Replica benches and gauges"])


@router.get("/benches/{code}")
def bench_stock(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {**bench(conn, code), "inserts": stock(conn, code)}


@router.post("/benches/{code}/inserts", status_code=201)
def add_insert(code: str, form: InsertForm, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return catalogue(conn, code, form)


@router.get("/joints/{code}")
def joint_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return joint(conn, code)


@router.get("/gauges")
def read_gauges(batch_code: str | None = Query(default=None),
                batch: str | None = Query(default=None),
                _user=Depends(allow())):
    with transaction() as conn:
        code = batch_code or batch
        if code:
            rows = conn.execute(
                "SELECT * FROM corner_gauges WHERE batch_code=%s ORDER BY ref LIMIT 500",
                (code,),
            ).fetchall()
            return [gauge_view(row) for row in rows]
        return [gauge_view(row) for row in reference(conn)]


@router.post("/gauges", status_code=201)
def add_gauge(form: GaugeForm, user=Depends(allow("admin"))):
    with transaction() as conn:
        return register(conn, form, user["username"])
