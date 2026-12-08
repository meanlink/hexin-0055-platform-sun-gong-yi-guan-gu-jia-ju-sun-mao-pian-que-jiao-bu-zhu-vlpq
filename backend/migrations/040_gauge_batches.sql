-- 040: 量规换档批次（候选批 / 在用批）与旧缺口整批验收单
-- 同一实物量规按新换档号重送时，先登记为候选批；验收通过并启用前不影响在用诊断。

CREATE TABLE gauge_batches (
    code text PRIMARY KEY,
    status text NOT NULL DEFAULT 'candidate'
        CHECK (status IN ('candidate', 'active', 'archived')),
    label text NOT NULL DEFAULT '',
    shift_no text,
    note text,
    digest char(64),
    gauge_count integer NOT NULL DEFAULT 0 CHECK (gauge_count >= 0),
    submitted_by text REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    activated_at timestamptz,
    activated_by text REFERENCES users(username)
);

-- 权威的“在用批”指针，单行表；启用切换在同一事务内完成。
CREATE TABLE gauge_batch_state (
    id integer PRIMARY KEY CHECK (id = 1),
    active_batch_code text NOT NULL REFERENCES gauge_batches(code),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 一个时刻只有一个 active 批次（状态约束的双保险）。
CREATE UNIQUE INDEX one_active_gauge_batch
    ON gauge_batches(status) WHERE status = 'active';

ALTER TABLE corner_gauges ADD COLUMN IF NOT EXISTS batch_code text
    REFERENCES gauge_batches(code);
CREATE INDEX IF NOT EXISTS corner_gauges_batch_idx ON corner_gauges(batch_code);

-- 初始快照：迁移前库内已有的九件量规归入初始在用批 BATCH-BASE（原卷）。
INSERT INTO gauge_batches (code, status, label, shift_no, note, gauge_count)
VALUES ('BATCH-BASE', 'active', '初始在用量规批', 'BASE',
        '环境快照自带的九件已分类量规，作为换档重送前的在用批',
        (SELECT count(*) FROM corner_gauges WHERE batch_code IS NULL))
ON CONFLICT (code) DO NOTHING;

UPDATE corner_gauges SET batch_code = 'BATCH-BASE' WHERE batch_code IS NULL;

UPDATE gauge_batches b
SET gauge_count = (SELECT count(*) FROM corner_gauges g WHERE g.batch_code = b.code)
WHERE b.code = 'BATCH-BASE';

INSERT INTO gauge_batch_state (id, active_batch_code)
VALUES (1, 'BATCH-BASE')
ON CONFLICT (id) DO UPDATE SET active_batch_code = EXCLUDED.active_batch_code,
                               updated_at = now();

CREATE TABLE acceptance_sheets (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ref text NOT NULL UNIQUE,
    batch_code text NOT NULL REFERENCES gauge_batches(code),
    active_batch_code text NOT NULL REFERENCES gauge_batches(code),
    scope text NOT NULL DEFAULT 'seated'
        CHECK (scope IN ('seated', 'all', 'refs')),
    case_refs jsonb,
    status text NOT NULL DEFAULT 'completed'
        CHECK (status IN ('running', 'completed', 'failed')),
    total integer NOT NULL DEFAULT 0 CHECK (total >= 0),
    flip_count integer NOT NULL DEFAULT 0 CHECK (flip_count >= 0),
    merged_flip_count integer NOT NULL DEFAULT 0 CHECK (merged_flip_count >= 0),
    original_available integer NOT NULL DEFAULT 0 CHECK (original_available >= 0),
    active_correct integer NOT NULL DEFAULT 0 CHECK (active_correct >= 0),
    candidate_correct integer NOT NULL DEFAULT 0 CHECK (candidate_correct >= 0),
    merged_correct integer NOT NULL DEFAULT 0 CHECK (merged_correct >= 0),
    recommended_decision text NOT NULL DEFAULT 'enable'
        CHECK (recommended_decision IN ('enable', 'keep_active')),
    recommendation_reason text NOT NULL DEFAULT '',
    decision text CHECK (decision IN ('enable', 'keep_active', 'reject')),
    decision_reason text,
    decided_by text REFERENCES users(username),
    decided_at timestamptz,
    basis jsonb NOT NULL,
    duration_ms integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    created_by text REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX acceptance_sheets_batch_idx ON acceptance_sheets(batch_code, id DESC);

CREATE TABLE acceptance_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sheet_id bigint NOT NULL REFERENCES acceptance_sheets(id) ON DELETE CASCADE,
    case_ref text NOT NULL REFERENCES corner_cases(ref),
    sort_order integer NOT NULL,
    angle_deg numeric(5,2) NOT NULL,
    gap_mm numeric(5,3) NOT NULL,
    loss_mm numeric(5,3) NOT NULL,
    original_profile text CHECK (original_profile IS NULL OR original_profile IN ('heel','tip','bridge')),
    seated_profile text CHECK (seated_profile IS NULL OR seated_profile IN ('heel','tip','bridge')),
    active_profile text NOT NULL CHECK (active_profile IN ('heel','tip','bridge')),
    active_confidence numeric(7,6) NOT NULL,
    active_neighbors jsonb NOT NULL,
    candidate_profile text NOT NULL CHECK (candidate_profile IN ('heel','tip','bridge')),
    candidate_confidence numeric(7,6) NOT NULL,
    candidate_neighbors jsonb NOT NULL,
    merged_profile text CHECK (merged_profile IS NULL OR merged_profile IN ('heel','tip','bridge')),
    merged_confidence numeric(7,6),
    merged_neighbors jsonb,
    library_profile text CHECK (library_profile IS NULL OR library_profile IN ('heel','tip','bridge')),
    library_confidence numeric(7,6),
    library_neighbors jsonb,
    flipped boolean NOT NULL DEFAULT false,
    merged_flipped boolean NOT NULL DEFAULT false,
    original_match_active boolean,
    original_match_candidate boolean,
    UNIQUE (sheet_id, case_ref)
);

CREATE INDEX acceptance_items_sheet_idx ON acceptance_items(sheet_id, sort_order);
