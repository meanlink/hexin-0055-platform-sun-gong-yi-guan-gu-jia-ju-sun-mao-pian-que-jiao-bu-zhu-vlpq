from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.benches import Profile


class CornerDimensions(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")
    angle_deg: Decimal = Field(ge=20, le=100, decimal_places=2)
    gap_mm: Decimal = Field(ge=0, le=8, decimal_places=3)
    loss_mm: Decimal = Field(ge=0, le=20, decimal_places=3)


class GaugeForm(CornerDimensions):
    profile: Profile


def reference(conn):
    return conn.execute("SELECT * FROM corner_gauges ORDER BY ref LIMIT 200").fetchall()


def register(conn, form):
    return conn.execute(
        """INSERT INTO corner_gauges (ref,profile,angle_deg,gap_mm,loss_mm)
           VALUES (%(ref)s,%(profile)s,%(angle_deg)s,%(gap_mm)s,%(loss_mm)s) RETURNING *""",
        form.model_dump(),
    ).fetchone()
