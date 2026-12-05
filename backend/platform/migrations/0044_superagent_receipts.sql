-- 检查点证据回执：检查点只能经 advance_checkpoint 推进，并与证据同事务落库。
-- evidence_sha256 是 evidence_json 规范化后的 SHA-256，用于事后核对「当时的证据」。
CREATE TABLE IF NOT EXISTS superagent_receipts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         TEXT    NOT NULL DEFAULT '',
    attempt_id      TEXT    NOT NULL REFERENCES superagent_attempts(id),
    checkpoint      TEXT    NOT NULL,
    evidence_sha256 TEXT    NOT NULL,
    evidence_json   TEXT    NOT NULL,
    head_sha        TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_superagent_receipts_attempt ON superagent_receipts(attempt_id, id);
