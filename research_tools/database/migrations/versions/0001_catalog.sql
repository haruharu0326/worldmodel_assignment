CREATE TABLE experiments (
    experiment_id TEXT PRIMARY KEY,
    purpose TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    analysis TEXT NOT NULL
);
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
    original_run_id TEXT CHECK (original_run_id <> run_id),
    rerun_reason TEXT,
    upstream_run_id TEXT REFERENCES runs(run_id) CHECK (upstream_run_id <> run_id),
    stage TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status = 'completed'),
    plan_tag TEXT NOT NULL,
    code_version TEXT NOT NULL,
    train_seed TEXT NOT NULL,
    conditions JSONB NOT NULL,
    provenance JSONB NOT NULL,
    profile TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NOT NULL,
    elapsed_seconds DOUBLE PRECISION NOT NULL CHECK (elapsed_seconds >= 0),
    peak_memory_bytes BIGINT NOT NULL CHECK (peak_memory_bytes > 0),
    manifest_sha256 TEXT NOT NULL CHECK (length(manifest_sha256) = 64),
    CHECK ((original_run_id IS NULL) = (rerun_reason IS NULL)),
    CHECK (ended_at >= started_at)
);
CREATE INDEX runs_experiment_seed ON runs (experiment_id, train_seed);
CREATE TABLE artifacts (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    role TEXT NOT NULL CHECK (role IN ('input','output')),
    path TEXT NOT NULL,
    item_count BIGINT NOT NULL CHECK (item_count > 0),
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    PRIMARY KEY (run_id, role, path)
);
CREATE TABLE metrics (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    name TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, name)
);
