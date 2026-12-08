from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain.cases import CaseForm, capture, case, history
from domain.trials import ReviewForm, StageForm, review, stage
from domain.verdicts import verdict

router = APIRouter(tags=["Corner diagnosis and restoration"])


@router.post("/cases", status_code=201)
def new_case(form: CaseForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return capture(conn, form, user["username"])


@router.get("/cases/{ref}")
def case_history(ref: str, _user=Depends(allow())):
    with transaction() as conn:
        return {**case(conn, ref), "restoration_history": history(conn, ref)}


@router.post("/cases/{ref}/diagnosis", status_code=202)
def evaluate(ref: str, _user=Depends(allow("operator"))):
    with transaction() as conn:
        case(conn, ref)
        return enqueue(conn, "match_joinery_corner", {"ref": ref})


@router.get("/cases/{ref}/diagnosis")
def result(ref: str, _user=Depends(allow())):
    with transaction() as conn:
        return verdict(conn, ref)


@router.post("/cases/{ref}/trials", status_code=201)
def prepare(ref: str, form: StageForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return stage(conn, ref, form, user["username"])


@router.post("/trials/{ref}/reinstall")
def review_insert(ref: str, form: ReviewForm, user=Depends(allow("admin"))):
    with transaction() as conn:
        return review(conn, ref, form, user["username"])
