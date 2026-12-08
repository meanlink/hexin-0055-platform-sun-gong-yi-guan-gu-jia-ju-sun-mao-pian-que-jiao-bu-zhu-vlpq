from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.benches import InsertForm, bench, catalogue, joint, stock
from domain.gauges import GaugeForm, reference, register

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
def read_gauges(_user=Depends(allow())):
    with transaction() as conn:
        return reference(conn)


@router.post("/gauges", status_code=201)
def add_gauge(form: GaugeForm, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return register(conn, form)
