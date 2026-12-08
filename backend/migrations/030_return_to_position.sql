CREATE TABLE insert_candidates (
    case_ref text NOT NULL REFERENCES joint_verdicts(case_ref),
    insert_code text NOT NULL REFERENCES trial_inserts(code),
    angle_delta numeric(4,2) NOT NULL CHECK (angle_delta BETWEEN 0 AND 0.8),
    pad_delta numeric(5,3) NOT NULL CHECK (pad_delta BETWEEN 0 AND 0.25),
    PRIMARY KEY (case_ref,insert_code)
);
CREATE TABLE bench_trials (
    trial_ref text PRIMARY KEY,
    case_ref text NOT NULL,
    insert_code text NOT NULL,
    phase text NOT NULL DEFAULT 'staged' CHECK (phase IN ('staged','returned','restored')),
    staged_by text NOT NULL REFERENCES users(username),
    FOREIGN KEY (case_ref,insert_code) REFERENCES insert_candidates(case_ref,insert_code)
);
CREATE UNIQUE INDEX unreleased_trial_piece ON bench_trials(insert_code) WHERE phase <> 'returned';
CREATE UNIQUE INDEX unreleased_trial_case ON bench_trials(case_ref) WHERE phase <> 'returned';

CREATE TABLE reinstallation_checks (
    trial_ref text PRIMARY KEY REFERENCES bench_trials(trial_ref),
    seated boolean NOT NULL,
    residual_gap_mm numeric(5,3) NOT NULL CHECK (residual_gap_mm BETWEEN 0 AND 8),
    reviewer text NOT NULL REFERENCES users(username),
    note text NOT NULL
);
