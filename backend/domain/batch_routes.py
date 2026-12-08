"""量规登记入口下的换档批次与整批验收路由。

主路径：
  GET  /gauge-batches                      候选/在用批次列表（量规登记入口可查候选批）
  POST /gauge-batches                      按换档号整批重送（同批重试幂等）
  GET  /gauge-batches/active               查在用批次及其量规
  GET  /gauge-batches/{code}               查候选/任一 pretty 批次及量规
  POST /gauge-batches/{code}/acceptance    25 件旧缺口整批验收，同步回读验收单
  GET  /acceptance-sheets                  验收单列表
  GET  /acceptance-sheets/{id}             验收单回读（每件含候选/在用判型与依据）
  POST /acceptance-sheets/{id}/decision    记录是否启用及理由（启用与切换同事务）
  POST /gauge-batches/{code}/enable        直接启用候选批

同时挂了 /gauges/batches... 与 /acceptance... 等别名，便于按登记入口或验收单命名访问。
"""
from fastapi import APIRouter, Depends, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from core.jobs import enqueue
from domain import batches

router = APIRouter(tags=["Gauge shift batches and acceptance"])


def _create_acceptance(batch_code: str, form: batches.AcceptanceIn, user,
                       background: bool = False) -> dict:
    refs = form.resolved_refs()
    with transaction() as conn:
        if background or form.background:
            job = enqueue(conn, "run_gauge_acceptance", {
                "batch_code": batch_code,
                "case_refs": refs,
                "scope": form.scope,
                "actor": user["username"],
            })
            return {"_async": True, "job": dict(job)}
        sheet = batches.run_acceptance(
            conn, batch_code, user["username"],
            refs=refs, scope=form.scope, note=form.note,
        )
        if form.auto_enable:
            sheet = batches.record_decision(
                conn, sheet["id"], user["username"], True,
                form.reason or sheet["recommended"]["reason"],
            )
        return sheet


# ---------- 批次查询（静态路径必须在 /{code} 之前注册） ----------

@router.get("/gauge-batches")
def list_gauge_batches(status: str | None = Query(default=None),
                       _user=Depends(allow())):
    with transaction() as conn:
        return batches.list_batches(conn, status)


@router.get("/gauges/batches")
def list_gauge_batches_alias(status: str | None = Query(default=None),
                             _user=Depends(allow())):
    with transaction() as conn:
        return batches.list_batches(conn, status)


@router.get("/gauge-batches/active")
def active_gauge_batch(_user=Depends(allow())):
    with transaction() as conn:
        return batches.active_batch_detail(conn)


@router.get("/gauge-batches/candidates")
def candidate_gauge_batches(_user=Depends(allow())):
    with transaction() as conn:
        return batches.list_batches(conn, "candidate")


@router.get("/gauges/batches/active")
def active_gauge_batch_alias(_user=Depends(allow())):
    with transaction() as conn:
        return batches.active_batch_detail(conn)


@router.get("/gauges/active-batch")
def active_gauge_batch_alias2(_user=Depends(allow())):
    with transaction() as conn:
        return batches.active_batch_detail(conn)


@router.get("/gauge-batches/{code}")
def gauge_batch_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return batches.batch_detail(conn, code)


@router.get("/gauges/batches/{code}")
def gauge_batch_detail_alias(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return batches.batch_detail(conn, code)


# ---------- 候选批登记（换档号重送，幂等） ----------

@router.post("/gauge-batches", status_code=201)
def submit_gauge_batch(form: batches.BatchSubmitIn, response: Response,
                       user=Depends(allow("admin"))):
    with transaction() as conn:
        batch, created = batches.submit_batch(conn, form, user["username"])
    response.status_code = 201 if created else 200
    return {
        **batch,
        "created": created,
        "idempotent": not created,
        "batch": batch,
    }


@router.post("/gauges/batches", status_code=201)
def submit_gauge_batch_alias(form: batches.BatchSubmitIn, response: Response,
                            user=Depends(allow("admin"))):
    with transaction() as conn:
        batch, created = batches.submit_batch(conn, form, user["username"])
    response.status_code = 201 if created else 200
    return {**batch, "created": created, "idempotent": not created, "batch": batch}


# ---------- 整批验收 ----------

@router.post("/gauge-batches/{code}/acceptance", status_code=201)
def accept_batch(code: str, body: batches.AcceptanceIn | None = None,
                 background: bool = Query(default=False),
                 user=Depends(allow("admin", "operator"))):
    form = body or batches.AcceptanceIn()
    batch_code = form.resolved_batch(code) or code
    result = _create_acceptance(batch_code, form, user, background=background)
    if isinstance(result, dict) and result.get("_async"):
        return JSONResponse(status_code=202, content=jsonable_encoder(result["job"]))
    return result


@router.post("/gauges/batches/{code}/acceptance", status_code=201)
def accept_batch_alias(code: str, body: batches.AcceptanceIn | None = None,
                       background: bool = Query(default=False),
                       user=Depends(allow("admin", "operator"))):
    return accept_batch(code, body, background, user)


@router.post("/acceptance-sheets", status_code=201)
def create_acceptance_sheet(body: batches.AcceptanceIn | None = None,
                            user=Depends(allow("admin", "operator"))):
    form = body or batches.AcceptanceIn()
    if not form.resolved_batch(""):
        raise DomainError(422, "验收请求必须指定候选批次 batch_code")
    return _create_acceptance(form.resolved_batch(""), form, user)


@router.post("/acceptances", status_code=201)
def create_acceptance_alias(body: batches.AcceptanceIn | None = None,
                            user=Depends(allow("admin", "operator"))):
    return create_acceptance_sheet(body, user)


@router.post("/acceptance", status_code=201)
def create_acceptance_alias2(body: batches.AcceptanceIn | None = None,
                              user=Depends(allow("admin", "operator"))):
    return create_acceptance_sheet(body, user)


@router.get("/acceptance-sheets")
def list_acceptance_sheets(batch_code: str | None = Query(default=None),
                           _user=Depends(allow())):
    with transaction() as conn:
        return batches.list_sheets(conn, batch_code)


@router.get("/acceptance-sheets/{sheet_id}")
def read_acceptance_sheet(sheet_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return batches.get_sheet(conn, sheet_id)


@router.get("/acceptances/{sheet_id}")
def read_acceptance_alias(sheet_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return batches.get_sheet(conn, sheet_id)


@router.get("/acceptance/{sheet_id}")
def read_acceptance_alias2(sheet_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return batches.get_sheet(conn, sheet_id)


@router.get("/gauge-batches/{code}/acceptances")
def list_batch_acceptances(code: str, _user=Depends(allow())):
    with transaction() as conn:
        batches.get_batch_row(conn, code)
        return batches.list_sheets(conn, code)


# ---------- 验收单决定（是否启用 + 理由） ----------

@router.post("/acceptance-sheets/{sheet_id}/decision")
def decide_acceptance(sheet_id: int, body: batches.DecisionIn | None = None,
                      user=Depends(allow("admin"))):
    form = body or batches.DecisionIn()
    enable, reason = form.resolved()
    with transaction() as conn:
        return batches.record_decision(conn, sheet_id, user["username"], enable, reason)


@router.post("/acceptances/{sheet_id}/decision")
def decide_acceptance_alias(sheet_id: int, body: batches.DecisionIn | None = None,
                            user=Depends(allow("admin"))):
    return decide_acceptance(sheet_id, body, user)


@router.post("/acceptance/{sheet_id}/decision")
def decide_acceptance_alias2(sheet_id: int, body: batches.DecisionIn | None = None,
                             user=Depends(allow("admin"))):
    return decide_acceptance(sheet_id, body, user)


# ---------- 直接启用候选批 ----------

@router.post("/gauge-batches/{code}/enable")
def enable_batch(code: str, body: batches.EnableIn | None = None,
                 user=Depends(allow("admin"))):
    reason = body.reason if body is not None else None
    with transaction() as conn:
        return batches.enable_batch_direct(conn, code, user["username"], reason)


@router.post("/gauge-batches/{code}/activate")
def activate_batch_alias(code: str, body: batches.EnableIn | None = None,
                          user=Depends(allow("admin"))):
    return enable_batch(code, body, user)


@router.post("/gauges/batches/{code}/enable")
def enable_batch_alias(code: str, body: batches.EnableIn | None = None,
                        user=Depends(allow("admin"))):
    return enable_batch(code, body, user)


@router.post("/gauge-batches/{code}/promote")
def promote_batch_alias(code: str, body: batches.EnableIn | None = None,
                         user=Depends(allow("admin"))):
    return enable_batch(code, body, user)


# ---------- 更多命名别名：登记入口下的验收提交 / 验收单直接启用 ----------

@router.post("/gauges/acceptance", status_code=201)
def create_acceptance_alias3(body: batches.AcceptanceIn | None = None,
                             user=Depends(allow("admin", "operator"))):
    return create_acceptance_sheet(body, user)


@router.post("/gauge-acceptances", status_code=201)
def create_acceptance_alias4(body: batches.AcceptanceIn | None = None,
                             user=Depends(allow("admin", "operator"))):
    return create_acceptance_sheet(body, user)


@router.post("/acceptance-sheets/{sheet_id}/enable")
def enable_sheet(sheet_id: int, body: batches.EnableIn | None = None,
                 user=Depends(allow("admin"))):
    reason = body.reason if body is not None else None
    with transaction() as conn:
        return batches.record_decision(conn, sheet_id, user["username"], True, reason)


@router.post("/acceptance-sheets/{sheet_id}/reject")
def reject_sheet(sheet_id: int, body: batches.DecisionIn | None = None,
                 user=Depends(allow("admin"))):
    reason = (body.reason if body is not None else None) or "管理员决定不启用该候选批"
    with transaction() as conn:
        return batches.record_decision(conn, sheet_id, user["username"], False, reason)
