from decimal import Decimal
import json
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.benches import Profile

BATCH_CODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$"


class CornerDimensions(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")
    angle_deg: Decimal = Field(ge=20, le=100, decimal_places=2)
    gap_mm: Decimal = Field(ge=0, le=8, decimal_places=3)
    loss_mm: Decimal = Field(ge=0, le=20, decimal_places=3)


class GaugeForm(CornerDimensions):
    profile: Profile
    # 换档号 / 候选批次号：同一实物按新档号重送时带上；缺省归入当前在用批。
    batch_code: str | None = Field(default=None, pattern=BATCH_CODE_PATTERN)
    shift_no: str | None = Field(default=None, max_length=40)
    batch_no: str | None = Field(default=None, max_length=40)

    @model_validator(mode="before")
    @classmethod
    def _normalize_batch_alias(cls, data):
        if isinstance(data, dict):
            alias = (
                data.get("batch_code")
                or data.get("batchCode")
                or data.get("shift_no")
                or data.get("shiftNo")
                or data.get("shift")
                or data.get("batch_no")
                or data.get("batchNo")
                or data.get("batch")
            )
            if alias and not data.get("batch_code"):
                data = {**data, "batch_code": str(alias).strip()}
        return data

    def resolved_batch_code(self) -> str | None:
        return self.batch_code


def reference(conn):
    return conn.execute("SELECT * FROM corner_gauges ORDER BY ref LIMIT 500").fetchall()


def gauge_view(row) -> dict:
    """量规行的对外视图：在原始列之外补上批次别名，方便登记入口按批核查。"""
    view = dict(row)
    code = view.get("batch_code")
    view["batch"] = code
    view["batch_id"] = code
    view["batch_no"] = code
    return view


def active_batch_code(conn) -> str | None:
    row = conn.execute("SELECT active_batch_code FROM gauge_batch_state WHERE id=1").fetchone()
    if row is not None and row["active_batch_code"]:
        return row["active_batch_code"]
    row = conn.execute(
        "SELECT code FROM gauge_batches WHERE status='active' "
        "ORDER BY activated_at NULLS LAST, created_at LIMIT 1"
    ).fetchone()
    return row["code"] if row is not None else None


def ensure_batch(conn, code: str, actor: str | None = None, status: str = "candidate",
                 label: str | None = None) -> dict:
    """Create a batch header if absent. Existing batches are never overwritten."""
    conn.execute(
        """INSERT INTO gauge_batches (code,status,label,shift_no,submitted_by)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING""",
        (code, status, label or f"量规批次 {code}", code, actor),
    )
    row = conn.execute("SELECT * FROM gauge_batches WHERE code=%s", (code,)).fetchone()
    return row


def refresh_batch_count(conn, code: str) -> None:
    conn.execute(
        """UPDATE gauge_batches SET gauge_count=
               (SELECT count(*) FROM corner_gauges WHERE batch_code=%s)
           WHERE code=%s""",
        (code, code),
    )


def batch_digest(gauges) -> str:
    normalized = sorted(
        (g["ref"], g["profile"], str(g["angle_deg"]), str(g["gap_mm"]), str(g["loss_mm"]))
        for g in gauges
    )
    return sha256(json.dumps(normalized, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def register(conn, form, actor: str | None = None):
    code = form.resolved_batch_code() or active_batch_code(conn)
    if code is not None:
        ensure_batch(conn, code, actor)
    row = conn.execute(
        """INSERT INTO corner_gauges (ref,profile,angle_deg,gap_mm,loss_mm,batch_code)
           VALUES (%(ref)s,%(profile)s,%(angle_deg)s,%(gap_mm)s,%(loss_mm)s,%(batch_code)s)
           RETURNING *""",
        {**form.model_dump(exclude={"shift_no", "batch_no"}), "batch_code": code},
    ).fetchone()
    if code is not None:
        refresh_batch_count(conn, code)
    return row
