from fastapi.encoders import jsonable_encoder

from core.errors import DomainError
from domain import batches
from domain.verdicts import diagnose


def run(conn, kind, payload):
    if kind == "match_joinery_corner":
        return jsonable_encoder(diagnose(conn, payload["ref"]))
    if kind == "run_gauge_acceptance":
        sheet = batches.run_acceptance(
            conn,
            payload["batch_code"],
            payload.get("actor"),
            refs=payload.get("case_refs"),
            scope=payload.get("scope", "seated"),
            note=payload.get("note"),
        )
        return jsonable_encoder(sheet)
    raise DomainError(400, "Worker action is unavailable")
