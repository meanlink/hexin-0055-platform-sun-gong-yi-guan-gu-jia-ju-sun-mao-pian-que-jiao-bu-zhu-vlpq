"""换档量规批次与旧缺口整批验收。

模型：
- gauge_batches 记录“候选批 / 在用批”。九件旧量规的初始快照归入 BATCH-BASE（在用）。
- 同一实物按新换档号重送时，以新批次号登记为 candidate，量规行带 batch_code，
  不会混入在用批，也不会改变既有 joint_verdicts（原卷）。
- 验收单对“已坐实入位（bench_trials.phase='restored'）”的旧缺口，分别用
  在用批、候选批自身、以及“候选并入在用后的登记册”三套量规做同一套加权 kNN，
  逐件保留判型与邻居距离作为比较依据。
- 启用在单个事务内切换 gauge_batch_state 指针与批次状态；失败整体回滚，旧版保留。
"""
import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.gauges import (
    BATCH_CODE_PATTERN,
    CornerDimensions,
    active_batch_code,
    batch_digest,
    gauge_view,
    refresh_batch_count,
)
from domain.benches import Profile
from domain.nearest import nearest

PROFILES = ("heel", "tip", "bridge")
BASIS = {
    "algorithm": "weighted_three_neighbor_vote",
    "axes": [
        {"axis": "angle_deg", "scale": 15, "weight": 2.4},
        {"axis": "gap_mm", "scale": 4, "weight": 3.0},
        {"axis": "loss_mm", "scale": 8, "weight": 1.5},
    ],
    "k": 3,
    "vote": "1 / (0.025 + distance)",
    "tie_break": "(distance, gauge_ref)",
    "note": "与线上诊断完全相同的特征尺度、权重和倒数距离投票；仅替换量规批次集合。",
}


class BatchGaugeIn(CornerDimensions):
    profile: Profile


class BatchSubmitIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str | None = Field(default=None, pattern=BATCH_CODE_PATTERN)
    batch_code: str | None = Field(default=None, pattern=BATCH_CODE_PATTERN)
    shift_no: str | None = Field(default=None, max_length=40)
    batch_no: str | None = Field(default=None, max_length=40)
    label: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=240)
    gauges: list[dict] = Field(min_length=1, max_length=300)
    items: list[dict] | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data):
        if isinstance(data, dict):
            code = (
                data.get("code") or data.get("batch_code") or data.get("batchCode")
                or data.get("batch") or data.get("shift_no") or data.get("shiftNo")
                or data.get("shift") or data.get("batch_no") or data.get("batchNo")
            )
            gauges = data.get("gauges") or data.get("items") or data.get("gauge_items")
            out = dict(data)
            if code and not out.get("code"):
                out["code"] = str(code).strip()
            if gauges is not None and not out.get("gauges"):
                out["gauges"] = gauges
            if data.get("label") is None and data.get("name"):
                out["label"] = data["name"]
            return out
        return data

    def resolved_code(self) -> str:
        code = self.code or self.batch_code or self.shift_no or self.batch_no
        if not code:
            raise DomainError(422, "批次必须提供换档号（code / batch_code / shift_no）")
        return str(code).strip()


class AcceptanceIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    batch_code: str | None = Field(default=None, pattern=BATCH_CODE_PATTERN)
    code: str | None = Field(default=None, pattern=BATCH_CODE_PATTERN)
    case_refs: list[str] | None = None
    refs: list[str] | None = None
    scope: str = Field(default="seated", pattern=r"^(seated|restored|installed|all|refs)$")
    note: str | None = Field(default=None, max_length=240)
    auto_enable: bool = False
    reason: str | None = Field(default=None, max_length=500)
    background: bool = False

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data):
        if isinstance(data, dict):
            out = dict(data)
            if not out.get("batch_code") and (data.get("code") or data.get("batch")):
                out["batch_code"] = data.get("code") or data.get("batch")
            if not out.get("case_refs") and data.get("refs"):
                out["case_refs"] = data["refs"]
            if data.get("include_all") and not data.get("scope"):
                out["scope"] = "all"
            return out
        return data

    def resolved_batch(self, path_code: str | None) -> str:
        return path_code or self.batch_code or self.code or ""

    def resolved_refs(self) -> list[str] | None:
        refs = self.case_refs or self.refs
        return list(dict.fromkeys(refs)) if refs else None


class DecisionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    enable: bool | None = None
    enabled: bool | None = None
    activate: bool | None = None
    decision: str | None = None
    reason: str | None = Field(default=None, min_length=2, max_length=500)

    def resolved(self) -> tuple[bool, str | None]:
        if self.decision:
            if self.decision in ("enable", "activate", "promote", "accept"):
                return True, self.reason
            if self.decision in ("keep_active", "reject", "retain"):
                return False, self.reason
        for flag in (self.enable, self.enabled, self.activate):
            if flag is not None:
                return bool(flag), self.reason
        raise DomainError(422, "请用 enable=true/false 或 decision=enable/keep_active 表明是否启用")


class EnableIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str | None = Field(default=None, min_length=2, max_length=500)


def verdict_view(query, gauges) -> dict:
    """Run the shared weighted-kNN and return JSON-safe verdict + evidence."""
    profile, confidence, nearby = nearest(query, gauges)
    return {
        "profile": profile,
        "confidence": round(float(confidence), 6),
        "neighbors": [
            {
                "rank_no": step,
                "gauge_ref": row["ref"],
                "profile": row["profile"],
                "distance": round(float(distance), 6),
            }
            for step, (row, distance) in enumerate(nearby, 1)
        ],
    }


def batch_view(row, gauges=None) -> dict:
    view = {
        "code": row["code"],
        "batch_code": row["code"],
        "batch_no": row["code"],
        "shift_no": row["shift_no"] or row["code"],
        "status": row["status"],
        "label": row["label"] or row["code"],
        "name": row["label"] or row["code"],
        "note": row["note"],
        "digest": row["digest"],
        "gauge_count": row["gauge_count"],
        "submitted_by": row["submitted_by"],
        "created_at": row["created_at"],
        "activated_at": row["activated_at"],
        "activated_by": row["activated_by"],
    }
    if gauges is not None:
        view["gauges"] = [gauge_view(g) for g in gauges]
    return view


def get_batch_row(conn, code: str, lock: bool = False):
    row = conn.execute(
        "SELECT * FROM gauge_batches WHERE code=%s" + (" FOR UPDATE" if lock else ""),
        (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, f"量规批次不存在：{code}")
    return row


def batch_detail(conn, code: str) -> dict:
    row = get_batch_row(conn, code)
    gauges = conn.execute(
        "SELECT * FROM corner_gauges WHERE batch_code=%s ORDER BY ref", (code,),
    ).fetchall()
    return batch_view(row, gauges)


def list_batches(conn, status: str | None = None) -> list[dict]:
    if status:
        rows = conn.execute(
            "SELECT * FROM gauge_batches WHERE status=%s ORDER BY created_at DESC, code",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM gauge_batches ORDER BY created_at DESC, code",
        ).fetchall()
    active = active_batch_code(conn)
    result = []
    for row in rows:
        view = batch_view(row)
        view["is_active"] = row["code"] == active
        result.append(view)
    return result


def active_batch_detail(conn) -> dict:
    code = active_batch_code(conn)
    if not code:
        raise DomainError(409, "系统尚未设定在用量规批")
    return batch_detail(conn, code)


def submit_batch(conn, form: BatchSubmitIn, actor: str | None) -> tuple[dict, bool]:
    code = form.resolved_code()
    existing = conn.execute(
        "SELECT * FROM gauge_batches WHERE code=%s FOR UPDATE", (code,),
    ).fetchone()

    normalized = []
    refs_seen = set()
    for raw in form.gauges:
        gauge = BatchGaugeIn.model_validate(raw)
        if gauge.ref in refs_seen:
            raise DomainError(422, f"批次内量规编号重复：{gauge.ref}")
        refs_seen.add(gauge.ref)
        normalized.append(gauge)

    digest = batch_digest([g.model_dump() for g in normalized])

    if existing is not None:
        # 同批重试：内容一致则幂等返回，绝不重复入库。
        if existing["digest"] == digest:
            return batch_detail(conn, code), False
        raise DomainError(409, f"换档批次 {code} 已存在但量规内容不同，请改用新的换档号")

    conn.execute(
        """INSERT INTO gauge_batches (code,status,label,shift_no,note,digest,gauge_count,submitted_by)
           VALUES (%s,'candidate',%s,%s,%s,%s,%s,%s)""",
        (code, form.label or f"候选批 {code}", code, form.note, digest, len(normalized), actor),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO corner_gauges
                   (ref,profile,angle_deg,gap_mm,loss_mm,batch_code)
               VALUES (%(ref)s,%(profile)s,%(angle_deg)s,%(gap_mm)s,%(loss_mm)s,%(batch_code)s)""",
            [
                {
                    "ref": g.ref,
                    "profile": g.profile,
                    "angle_deg": g.angle_deg,
                    "gap_mm": g.gap_mm,
                    "loss_mm": g.loss_mm,
                    "batch_code": code,
                }
                for g in normalized
            ],
        )
    refresh_batch_count(conn, code)
    return batch_detail(conn, code), True


def assert_serviceable(conn, code: str) -> None:
    """启用前确认批次足以支撑 kNN 诊断（与 nearest 的前置条件一致）。"""
    row = conn.execute(
        """SELECT count(*) AS n, count(DISTINCT profile) AS p
           FROM corner_gauges WHERE batch_code=%s""",
        (code,),
    ).fetchone()
    if row["n"] < 6 or row["p"] != 3:
        raise DomainError(
            409,
            f"批次 {code} 不足以启用：需要至少 6 条且覆盖 heel/tip/bridge 三类量规"
            f"（当前 {row['n']} 条、{row['p']} 类）",
        )


def activate_batch(conn, code: str, actor: str | None, reason: str | None = None) -> dict:
    """原子切换在用批；任何异常都由外层事务回滚，旧版保持可用。"""
    get_batch_row(conn, code, lock=True)
    assert_serviceable(conn, code)
    conn.execute(
        "UPDATE gauge_batches SET status='archived' "
        "WHERE status='active' AND code <> %s",
        (code,),
    )
    conn.execute(
        """UPDATE gauge_batches
           SET status='active', activated_at=now(), activated_by=%s
           WHERE code=%s""",
        (actor, code),
    )
    conn.execute(
        """INSERT INTO gauge_batch_state (id,active_batch_code,updated_at)
           VALUES (1,%s,now())
           ON CONFLICT (id) DO UPDATE
               SET active_batch_code=EXCLUDED.active_batch_code, updated_at=now()""",
        (code,),
    )
    return batch_detail(conn, code)


def _resolve_cases(conn, refs: list[str] | None, scope: str):
    if refs:
        rows = conn.execute(
            "SELECT * FROM corner_cases WHERE ref = ANY(%s) ORDER BY ref", (refs,),
        ).fetchall()
        found = {row["ref"] for row in rows}
        missing = [ref for ref in refs if ref not in found]
        if missing:
            raise DomainError(404, f"旧缺口不存在：{', '.join(missing[:5])}")
        return rows
    if scope == "all":
        return conn.execute("SELECT * FROM corner_cases ORDER BY ref").fetchall()
    # seated：已坐实入位的旧件——状态机中 phase='restored' 即复核坐实且余缝合格、
    # 由管理员复装入位；复核记录存在时再要求 seated=true。
    return conn.execute(
        """SELECT c.* FROM corner_cases c
           WHERE EXISTS (
               SELECT 1 FROM bench_trials t
               WHERE t.case_ref = c.ref AND t.phase = 'restored'
                 AND NOT EXISTS (
                     SELECT 1 FROM reinstallation_checks r
                     WHERE r.trial_ref = t.trial_ref AND r.seated = false
                 )
           )
           ORDER BY c.ref""",
    ).fetchall()


def _original_and_seated(conn, case_ref: str) -> tuple[str | None, str | None]:
    verdict = conn.execute(
        "SELECT profile FROM joint_verdicts WHERE case_ref=%s", (case_ref,),
    ).fetchone()
    seated = conn.execute(
        """SELECT i.profile FROM bench_trials t
           JOIN reinstallation_checks r ON r.trial_ref=t.trial_ref
           JOIN trial_inserts i ON i.code=t.insert_code
           WHERE t.case_ref=%s AND t.phase='restored'
           ORDER BY t.trial_ref LIMIT 1""",
        (case_ref,),
    ).fetchone()
    return (
        verdict["profile"] if verdict else None,
        seated["profile"] if seated else None,
    )


def _build_recommendation(total, original_available, active_correct, candidate_correct,
                          flip_count, merged_flip_count, flip_examples, merged_examples):
    if original_available:
        if candidate_correct > active_correct:
            decision = "enable"
            reason = (
                f"候选批对原卷判对 {candidate_correct}/{original_available} 件，"
                f"在用批判对 {active_correct}/{original_available} 件，整批判对更多；"
                f"但候选与在用判型不同 {flip_count} 件"
                f"（{ '、'.join(flip_examples[:3]) or '无'}），"
                f"重送登记册相对在用翻转 {merged_flip_count} 件"
                f"（{ '、'.join(merged_examples[:3]) or '无'}）。"
                "建议启用候选批：启用只影响之后的新诊断，旧验收结论与原卷不变；"
                "请复核翻档旧件后在验收单上记录启用决定与理由。"
            )
        elif candidate_correct >= active_correct and flip_count == 0:
            decision = "enable"
            reason = (
                f"候选批与在用批对 {original_available} 件原卷的判型完全一致"
                f"（各判对 {candidate_correct} 件），换档重送未改变任何缺口判型，建议启用。"
            )
        else:
            decision = "keep_active"
            reason = (
                f"候选批对原卷判对 {candidate_correct}/{original_available} 件，"
                f"未多于在用批的 {active_correct}/{original_available} 件，"
                f"且有 {flip_count} 件判型翻转（{ '、'.join(flip_examples[:3]) or '无'}）；"
                "建议保留在用批，先核查换档量规数据。"
            )
    elif flip_count == 0:
        decision = "enable"
        reason = f"验收范围内 {total} 件旧缺口在候选批与在用批下判型全部一致，建议启用候选批。"
    else:
        decision = "keep_active"
        reason = (
            f"验收范围内 {total} 件旧缺口有 {flip_count} 件在候选/在用批间翻档"
            f"（{ '、'.join(flip_examples[:3])}），且无原卷可比对，建议保留在用批并人工复核。"
        )
    return decision, reason


def run_acceptance(conn, batch_code: str, actor: str | None,
                    refs: list[str] | None = None, scope: str = "seated",
                    note: str | None = None) -> dict:
    started = time.perf_counter()
    if scope in ("restored", "installed"):
        scope = "seated"
    candidate = get_batch_row(conn, batch_code)
    active_code = active_batch_code(conn)
    if not active_code:
        raise DomainError(409, "系统尚未设定在用量规批，无法整批验收")
    if active_code == batch_code and candidate["status"] == "active":
        # 允许对当前在用批自身做复核验收；候选集合即在用集合。
        pass

    cases = _resolve_cases(conn, refs, scope if not refs else "refs")
    if not cases:
        raise DomainError(409, "验收范围内没有已坐实入位的旧缺口")

    active_gauges = conn.execute(
        "SELECT * FROM corner_gauges WHERE batch_code=%s ORDER BY ref", (active_code,),
    ).fetchall()
    candidate_gauges = conn.execute(
        "SELECT * FROM corner_gauges WHERE batch_code=%s ORDER BY ref", (batch_code,),
    ).fetchall()
    all_gauges = conn.execute("SELECT * FROM corner_gauges ORDER BY ref LIMIT 1000").fetchall()

    if len(active_gauges) < 6 or len({g["profile"] for g in active_gauges}) != 3:
        raise DomainError(409, f"在用批 {active_code} 不满足 kNN 前置条件，无法验收")
    if len(candidate_gauges) < 6 or len({g["profile"] for g in candidate_gauges}) != 3:
        raise DomainError(
            409,
            f"候选批 {batch_code} 不满足 kNN 前置条件（需至少 6 条且覆盖三类），无法整批验收",
        )

    # 候选并入在用后的登记册（同 ref 去重，候选记录优先）。
    merged_by_ref = {g["ref"]: g for g in active_gauges}
    for gauge in candidate_gauges:
        merged_by_ref[gauge["ref"]] = gauge
    merged_gauges = [merged_by_ref[ref] for ref in sorted(merged_by_ref)]

    basis = {
        **BASIS,
        "scope": scope if not refs else "refs",
        "active_batch_code": active_code,
        "candidate_batch_code": batch_code,
        "gauge_counts": {
            "active": len(active_gauges),
            "candidate": len(candidate_gauges),
            "merged": len(merged_gauges),
            "library": len(all_gauges),
        },
        "gauge_digests": {
            "active": batch_digest(active_gauges),
            "candidate": batch_digest(candidate_gauges),
            "merged": batch_digest(merged_gauges),
            "library": batch_digest(all_gauges),
        },
        "note_extra": note,
    }

    sheet_ref = f"ACC-{uuid4().hex[:12].upper()}"
    inserted = conn.execute(
        """INSERT INTO acceptance_sheets
               (ref,batch_code,active_batch_code,scope,case_refs,status,basis,created_by)
           VALUES (%s,%s,%s,%s,%s,'running',%s,%s)
           RETURNING id""",
        (sheet_ref, batch_code, active_code,
         "refs" if refs else scope,
         Jsonb(refs) if refs else None,
         Jsonb(basis), actor),
    ).fetchone()
    sheet_id = inserted["id"]

    items = []
    flip_examples = []
    merged_examples = []
    flip_count = merged_flip_count = 0
    original_available = active_correct = candidate_correct = merged_correct = 0

    with conn.cursor() as cursor:
        for order, case in enumerate(cases, 1):
            query = {
                "angle_deg": case["angle_deg"],
                "gap_mm": case["gap_mm"],
                "loss_mm": case["loss_mm"],
            }
            active_v = verdict_view(query, active_gauges)
            candidate_v = verdict_view(query, candidate_gauges)
            merged_v = verdict_view(query, merged_gauges)
            library_v = verdict_view(query, all_gauges)

            original_profile, seated_profile = _original_and_seated(conn, case["ref"])
            flipped = candidate_v["profile"] != active_v["profile"]
            merged_flipped = merged_v["profile"] != active_v["profile"]
            if flipped:
                flip_count += 1
                flip_examples.append(
                    f"{case['ref']}({case['angle_deg']}°/{case['gap_mm']}mm/"
                    f"{case['loss_mm']}mm):{active_v['profile']}→{candidate_v['profile']}"
                )
            if merged_flipped:
                merged_flip_count += 1
                merged_examples.append(
                    f"{case['ref']}:{active_v['profile']}→{merged_v['profile']}"
                )
            a_match = original_profile == active_v["profile"] if original_profile else None
            c_match = original_profile == candidate_v["profile"] if original_profile else None
            m_match = original_profile == merged_v["profile"] if original_profile else None
            if original_profile:
                original_available += 1
                active_correct += int(a_match)
                candidate_correct += int(c_match)
                merged_correct += int(m_match)

            items.append({
                "sheet_id": sheet_id,
                "case_ref": case["ref"],
                "sort_order": order,
                "angle_deg": case["angle_deg"],
                "gap_mm": case["gap_mm"],
                "loss_mm": case["loss_mm"],
                "original_profile": original_profile,
                "seated_profile": seated_profile,
                "active_profile": active_v["profile"],
                "active_confidence": active_v["confidence"],
                "active_neighbors": Jsonb(active_v["neighbors"]),
                "candidate_profile": candidate_v["profile"],
                "candidate_confidence": candidate_v["confidence"],
                "candidate_neighbors": Jsonb(candidate_v["neighbors"]),
                "merged_profile": merged_v["profile"],
                "merged_confidence": merged_v["confidence"],
                "merged_neighbors": Jsonb(merged_v["neighbors"]),
                "library_profile": library_v["profile"],
                "library_confidence": library_v["confidence"],
                "library_neighbors": Jsonb(library_v["neighbors"]),
                "flipped": flipped,
                "merged_flipped": merged_flipped,
                "original_match_active": a_match,
                "original_match_candidate": c_match,
            })

        cursor.executemany(
            """INSERT INTO acceptance_items
                   (sheet_id,case_ref,sort_order,angle_deg,gap_mm,loss_mm,
                    original_profile,seated_profile,
                    active_profile,active_confidence,active_neighbors,
                    candidate_profile,candidate_confidence,candidate_neighbors,
                    merged_profile,merged_confidence,merged_neighbors,
                    library_profile,library_confidence,library_neighbors,
                    flipped,merged_flipped,original_match_active,original_match_candidate)
               VALUES (%(sheet_id)s,%(case_ref)s,%(sort_order)s,%(angle_deg)s,%(gap_mm)s,%(loss_mm)s,
                       %(original_profile)s,%(seated_profile)s,
                       %(active_profile)s,%(active_confidence)s,%(active_neighbors)s,
                       %(candidate_profile)s,%(candidate_confidence)s,%(candidate_neighbors)s,
                       %(merged_profile)s,%(merged_confidence)s,%(merged_neighbors)s,
                       %(library_profile)s,%(library_confidence)s,%(library_neighbors)s,
                       %(flipped)s,%(merged_flipped)s,
                       %(original_match_active)s,%(original_match_candidate)s)""",
            items,
        )

    decision, reason = _build_recommendation(
        len(cases), original_available, active_correct, candidate_correct,
        flip_count, merged_flip_count, flip_examples, merged_examples,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)
    conn.execute(
        """UPDATE acceptance_sheets
           SET status='completed', total=%s, flip_count=%s, merged_flip_count=%s,
               original_available=%s, active_correct=%s, candidate_correct=%s,
               merged_correct=%s, recommended_decision=%s, recommendation_reason=%s,
               duration_ms=%s, completed_at=now()
           WHERE id=%s""",
        (len(cases), flip_count, merged_flip_count, original_available,
         active_correct, candidate_correct, merged_correct, decision, reason,
         duration_ms, sheet_id),
    )
    sheet = get_sheet(conn, sheet_id)
    return sheet


def _item_view(row) -> dict:
    data = dict(row)
    # 嵌套判型对象，方便调用方按“候选/在用批判型”读取，同时保留扁平字段。
    data["active"] = {
        "batch_code": None,  # 由 sheet 视图补全
        "profile": row["active_profile"],
        "confidence": float(row["active_confidence"]) if row["active_confidence"] is not None else None,
        "neighbors": row["active_neighbors"],
    }
    data["candidate"] = {
        "batch_code": None,
        "profile": row["candidate_profile"],
        "confidence": float(row["candidate_confidence"]) if row["candidate_confidence"] is not None else None,
        "neighbors": row["candidate_neighbors"],
    }
    if row["merged_profile"] is not None:
        data["merged"] = {
            "profile": row["merged_profile"],
            "confidence": float(row["merged_confidence"]) if row["merged_confidence"] is not None else None,
            "neighbors": row["merged_neighbors"],
        }
    if row["library_profile"] is not None:
        data["library"] = {
            "profile": row["library_profile"],
            "confidence": float(row["library_confidence"]) if row["library_confidence"] is not None else None,
            "neighbors": row["library_neighbors"],
        }
    data["expected_profile"] = row["original_profile"]
    data["original_verdict"] = row["original_profile"]
    data["truth_profile"] = row["seated_profile"]
    data["in_use_profile"] = row["active_profile"]
    data["batch_profile"] = row["candidate_profile"]
    data["changed"] = row["flipped"]
    data["flip"] = {
        "from": row["active_profile"],
        "to": row["candidate_profile"],
        "scope": "candidate_vs_active",
    } if row["flipped"] else None
    data["registry_flip"] = {
        "from": row["active_profile"],
        "to": row["merged_profile"],
        "scope": "active_plus_candidate",
    } if row["merged_flipped"] else None
    return data


def sheet_summary(row) -> dict:
    view = dict(row)
    for key in ("basis", "case_refs"):
        if isinstance(view.get(key), str):
            import json
            try:
                view[key] = json.loads(view[key])
            except (ValueError, TypeError):
                pass
    view["sheet_id"] = row["id"]
    view["acceptance_id"] = row["id"]
    view["candidate_batch_code"] = row["batch_code"]
    view["in_use_batch_code"] = row["active_batch_code"]
    view["summary"] = {
        "total": row["total"],
        "flip_count": row["flip_count"],
        "merged_flip_count": row["merged_flip_count"],
        "original_available": row["original_available"],
        "active_correct": row["active_correct"],
        "candidate_correct": row["candidate_correct"],
        "merged_correct": row["merged_correct"],
    }
    view["recommended"] = {
        "decision": row["recommended_decision"],
        "enable": row["recommended_decision"] == "enable",
        "reason": row["recommendation_reason"],
    }
    view["decision_view"] = {
        "decision": row["decision"],
        "enable": row["decision"] == "enable",
        "reason": row["decision_reason"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
    }
    return view


def get_sheet(conn, sheet_id: int) -> dict:
    row = conn.execute("SELECT * FROM acceptance_sheets WHERE id=%s", (sheet_id,)).fetchone()
    if row is None:
        raise DomainError(404, f"验收单不存在：{sheet_id}")
    view = sheet_summary(row)
    item_rows = conn.execute(
        "SELECT * FROM acceptance_items WHERE sheet_id=%s ORDER BY sort_order, id",
        (sheet_id,),
    ).fetchall()
    items = []
    for item_row in item_rows:
        item = _item_view(item_row)
        item["active"]["batch_code"] = row["active_batch_code"]
        item["candidate"]["batch_code"] = row["batch_code"]
        items.append(item)
    view["items"] = items
    view["comparison_basis"] = view.get("basis")
    return view


def get_sheet_by_ref(conn, ref: str) -> dict:
    row = conn.execute("SELECT id FROM acceptance_sheets WHERE ref=%s", (ref,)).fetchone()
    if row is None:
        raise DomainError(404, f"验收单不存在：{ref}")
    return get_sheet(conn, row["id"])


def list_sheets(conn, batch_code: str | None = None, limit: int = 50) -> list[dict]:
    if batch_code:
        rows = conn.execute(
            "SELECT * FROM acceptance_sheets WHERE batch_code=%s ORDER BY id DESC LIMIT %s",
            (batch_code, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM acceptance_sheets ORDER BY id DESC LIMIT %s", (limit,),
        ).fetchall()
    return [sheet_summary(row) for row in rows]


def record_decision(conn, sheet_id: int, actor: str, enable: bool, reason: str | None) -> dict:
    sheet_row = conn.execute(
        "SELECT * FROM acceptance_sheets WHERE id=%s FOR UPDATE", (sheet_id,),
    ).fetchone()
    if sheet_row is None:
        raise DomainError(404, f"验收单不存在：{sheet_id}")
    if sheet_row["status"] != "completed":
        raise DomainError(409, "验收单尚未完成，不能记录启用决定")

    final_reason = reason or sheet_row["recommendation_reason"]
    if enable:
        # 启用与验收单决定在同一事务：失败则整体回滚，旧在用批保留。
        activate_batch(conn, sheet_row["batch_code"], actor, final_reason)
        decision = "enable"
    else:
        decision = "keep_active"
    conn.execute(
        """UPDATE acceptance_sheets
           SET decision=%s, decision_reason=%s, decided_by=%s, decided_at=now()
           WHERE id=%s""",
        (decision, final_reason, actor, sheet_id),
    )
    return get_sheet(conn, sheet_id)


def enable_batch_direct(conn, code: str, actor: str, reason: str | None) -> dict:
    batch = activate_batch(conn, code, actor, reason)
    # 若该候选批已有验收单，顺手把最近一张的决定落账，保证验收单写明启用与理由。
    latest = conn.execute(
        "SELECT id FROM acceptance_sheets WHERE batch_code=%s ORDER BY id DESC LIMIT 1",
        (code,),
    ).fetchone()
    sheet = None
    if latest is not None:
        sheet = record_decision(conn, latest["id"], actor, True,
                                reason or "管理员通过量规批次入口直接启用，并按验收比对结果留痕。")
    return {"batch": batch, "sheet": sheet}
