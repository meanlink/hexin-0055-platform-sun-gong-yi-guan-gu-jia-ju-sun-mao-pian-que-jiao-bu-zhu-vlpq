CREATE TABLE joinery_benches (
    code text PRIMARY KEY,
    gallery text NOT NULL
);
CREATE TABLE joint_positions (
    code text PRIMARY KEY,
    bench_code text NOT NULL REFERENCES joinery_benches(code),
    display_section text NOT NULL,
    gap_limit_mm numeric(5,3) NOT NULL CHECK (gap_limit_mm BETWEEN 0.05 AND 2)
);
CREATE TABLE trial_inserts (
    code text PRIMARY KEY,
    bench_code text NOT NULL REFERENCES joinery_benches(code),
    profile text NOT NULL CHECK (profile IN ('heel','tip','bridge')),
    angle_deg numeric(5,2) NOT NULL CHECK (angle_deg BETWEEN 20 AND 100),
    pad_mm numeric(5,3) NOT NULL CHECK (pad_mm BETWEEN 0 AND 8)
);
