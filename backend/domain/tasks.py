from fastapi.encoders import jsonable_encoder

from core.errors import DomainError
from domain.verdicts import diagnose


def run(conn, kind, payload):
    if kind != "match_joinery_corner":
        raise DomainError(400, "Worker action is unavailable")
    return jsonable_encoder(diagnose(conn, payload["ref"]))
