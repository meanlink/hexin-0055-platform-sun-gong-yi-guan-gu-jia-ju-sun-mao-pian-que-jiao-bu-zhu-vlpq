from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError

Profile = Literal["tip", "heel", "bridge"]


class InsertForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")
    profile: Profile
    angle_deg: Decimal = Field(ge=20, le=100, decimal_places=2)
    pad_mm: Decimal = Field(ge=0, le=8, decimal_places=3)


def bench(conn, code):
    row = conn.execute("SELECT * FROM joinery_benches WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Replica joinery bench not found")
    return row


def joint(conn, code):
    row = conn.execute("SELECT * FROM joint_positions WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Replica joint position not found")
    return row


def piece(conn, code, lock=False):
    query = "SELECT * FROM trial_inserts WHERE code=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Replica insert not found")
    return row


def catalogue(conn, code, form):
    bench(conn, code)
    return conn.execute(
        """INSERT INTO trial_inserts (code,bench_code,profile,angle_deg,pad_mm)
           VALUES (%(code)s,%(bench)s,%(profile)s,%(angle_deg)s,%(pad_mm)s) RETURNING *""",
        {**form.model_dump(), "bench": code},
    ).fetchone()


def stock(conn, code):
    return conn.execute(
        """SELECT i.*,t.trial_ref,t.phase FROM trial_inserts i
           LEFT JOIN bench_trials t ON t.insert_code=i.code AND t.phase<>'returned'
           WHERE i.bench_code=%s ORDER BY i.code""", (code,),
    ).fetchall()
