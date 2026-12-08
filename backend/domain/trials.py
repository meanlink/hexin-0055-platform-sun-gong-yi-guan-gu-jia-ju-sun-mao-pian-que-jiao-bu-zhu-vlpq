from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.benches import joint, piece
from domain.cases import case


class StageForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    trial_ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")
    insert_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")


class ReviewForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    seated: bool
    residual_gap_mm: Decimal = Field(ge=0, le=8, decimal_places=3)
    note: str = Field(min_length=8, max_length=240)


def trial(conn, ref, lock=False):
    query = "SELECT * FROM bench_trials WHERE trial_ref=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Bench trial not found")
    return row


def stage(conn, ref, form, actor):
    reading = case(conn, ref, lock=True)
    origin = joint(conn, reading["joint_code"])
    proposed = piece(conn, form.insert_code, lock=True)
    if proposed["bench_code"] != origin["bench_code"]:
        raise DomainError(409, "A replica insert cannot be taken across benches")
    if not conn.execute(
        "SELECT 1 FROM insert_candidates WHERE case_ref=%s AND insert_code=%s", (ref, form.insert_code),
    ).fetchone():
        raise DomainError(409, "Only angle- and gap-qualified inserts can be staged")
    if conn.execute(
        """SELECT 1 FROM bench_trials
           WHERE (case_ref=%s OR insert_code=%s) AND phase<>'returned' LIMIT 1""", (ref, form.insert_code),
    ).fetchone():
        raise DomainError(409, "This case or insert is already staged or installed")
    return conn.execute(
        """INSERT INTO bench_trials (trial_ref,case_ref,insert_code,staged_by)
           VALUES (%s,%s,%s,%s) RETURNING *""", (form.trial_ref, ref, form.insert_code, actor),
    ).fetchone()


def review(conn, ref, form, actor):
    preparation = trial(conn, ref, lock=True)
    if preparation["staged_by"] == actor:
        raise DomainError(403, "Reinstallation requires a different reviewer")
    if preparation["phase"] != "staged":
        raise DomainError(409, "Only a staged insert is eligible for reinstallation check")
    reading = case(conn, preparation["case_ref"])
    origin = joint(conn, reading["joint_code"])
    passed = form.seated and form.residual_gap_mm <= origin["gap_limit_mm"]
    evidence = conn.execute(
        """INSERT INTO reinstallation_checks (trial_ref,seated,residual_gap_mm,reviewer,note)
           VALUES (%s,%s,%s,%s,%s) RETURNING *""", (ref, form.seated, form.residual_gap_mm, actor, form.note),
    ).fetchone()
    updated = conn.execute(
        "UPDATE bench_trials SET phase=%s WHERE trial_ref=%s RETURNING *",
        ("restored" if passed else "returned", ref),
    ).fetchone()
    return {**updated, "reinstallation": evidence}
