from hashlib import sha256
import json

from core.errors import DomainError
from domain.benches import joint
from domain.candidates import alternatives
from domain.cases import case
from domain.gauges import active_batch_code, reference
from domain.nearest import nearest


def active_reference(conn):
    """启用中的在用批量规；批次机制缺失时回退到全库（兼容旧快照）。"""
    code = active_batch_code(conn)
    if code is not None:
        gauges = conn.execute(
            "SELECT * FROM corner_gauges WHERE batch_code=%s ORDER BY ref LIMIT 500",
            (code,),
        ).fetchall()
        if gauges:
            return gauges
    return reference(conn)


def verdict(conn, ref):
    report = conn.execute("SELECT * FROM joint_verdicts WHERE case_ref=%s", (ref,)).fetchone()
    if report is None:
        raise DomainError(404, "Corner case has no matching verdict")
    report["neighbors"] = conn.execute(
        """SELECT n.rank_no,n.distance,n.gauge_ref,g.profile FROM verdict_neighbors n
           JOIN corner_gauges g ON n.gauge_ref=g.ref WHERE n.case_ref=%s ORDER BY n.rank_no""", (ref,),
    ).fetchall()
    report["candidates"] = conn.execute(
        """SELECT * FROM insert_candidates WHERE case_ref=%s
           ORDER BY angle_delta,pad_delta,insert_code""", (ref,),
    ).fetchall()
    return report


def diagnose(conn, ref):
    query = case(conn, ref, lock=True)
    if conn.execute("SELECT 1 FROM joint_verdicts WHERE case_ref=%s", (ref,)).fetchone():
        return verdict(conn, ref)
    gauges = active_reference(conn)
    profile, confidence, neighbors = nearest(query, gauges)
    fingerprint = sha256(json.dumps([query, gauges], sort_keys=True, default=str).encode()).hexdigest()
    origin = joint(conn, query["joint_code"])
    matches = list(alternatives(conn, query, origin["bench_code"], profile))
    conn.execute(
        """INSERT INTO joint_verdicts (case_ref,profile,confidence,gauge_digest)
           VALUES (%s,%s,%s,%s)""", (ref, profile, confidence, fingerprint),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO verdict_neighbors (case_ref,gauge_ref,rank_no,distance)
               VALUES (%s,%s,%s,%s)""",
            [(ref, row["ref"], step, distance) for step, (row, distance) in enumerate(neighbors, 1)],
        )
        cursor.executemany(
            """INSERT INTO insert_candidates (case_ref,insert_code,angle_delta,pad_delta)
               VALUES (%s,%s,%s,%s)""", [(ref, *row) for row in matches],
        )
    return verdict(conn, ref)
