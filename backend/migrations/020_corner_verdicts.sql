CREATE TABLE corner_gauges (
    ref text PRIMARY KEY,
    profile text NOT NULL CHECK (profile IN ('heel','tip','bridge')),
    angle_deg numeric(5,2) NOT NULL CHECK (angle_deg BETWEEN 20 AND 100),
    gap_mm numeric(5,3) NOT NULL CHECK (gap_mm BETWEEN 0 AND 8),
    loss_mm numeric(5,3) NOT NULL CHECK (loss_mm BETWEEN 0 AND 20)
);
CREATE TABLE corner_cases (
    ref text PRIMARY KEY,
    joint_code text NOT NULL UNIQUE REFERENCES joint_positions(code),
    angle_deg numeric(5,2) NOT NULL CHECK (angle_deg BETWEEN 20 AND 100),
    gap_mm numeric(5,3) NOT NULL CHECK (gap_mm BETWEEN 0 AND 8),
    loss_mm numeric(5,3) NOT NULL CHECK (loss_mm BETWEEN 0 AND 20),
    checked_by text NOT NULL REFERENCES users(username)
);
CREATE TABLE joint_verdicts (
    case_ref text PRIMARY KEY REFERENCES corner_cases(ref),
    profile text NOT NULL CHECK (profile IN ('heel','tip','bridge')),
    confidence numeric(7,6) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    gauge_digest char(64) NOT NULL
);
CREATE TABLE verdict_neighbors (
    case_ref text NOT NULL REFERENCES joint_verdicts(case_ref),
    gauge_ref text NOT NULL REFERENCES corner_gauges(ref),
    rank_no int NOT NULL CHECK (rank_no BETWEEN 1 AND 3),
    distance numeric(8,6) NOT NULL CHECK (distance >= 0),
    PRIMARY KEY (case_ref,rank_no),
    UNIQUE (case_ref,gauge_ref)
);
