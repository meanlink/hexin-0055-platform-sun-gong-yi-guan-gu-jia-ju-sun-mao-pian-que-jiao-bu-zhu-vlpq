from pydantic import Field

from core.errors import DomainError
from domain.benches import joint
from domain.gauges import CornerDimensions


class CaseForm(CornerDimensions):
    joint_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")


def case(conn, ref, lock=False):
    query = "SELECT * FROM corner_cases WHERE ref=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Missing-corner case not found")
    return row


def capture(conn, form, actor):
    joint(conn, form.joint_code)
    return conn.execute(
        """INSERT INTO corner_cases (ref,joint_code,angle_deg,gap_mm,loss_mm,checked_by)
           VALUES (%(ref)s,%(joint_code)s,%(angle_deg)s,%(gap_mm)s,%(loss_mm)s,%(actor)s) RETURNING *""",
        {**form.model_dump(), "actor": actor},
    ).fetchone()


def history(conn, ref):
    return conn.execute(
        """SELECT t.*,r.seated,r.residual_gap_mm,r.reviewer,r.note
           FROM bench_trials t LEFT JOIN reinstallation_checks r USING (trial_ref)
           WHERE t.case_ref=%s ORDER BY t.trial_ref""", (ref,),
    ).fetchall()
