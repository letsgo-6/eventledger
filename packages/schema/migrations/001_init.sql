-- EventLedger PostgreSQL + pgvector 初始化迁移（契约单一来源）
-- 对齐《EventLedger 开发架构与施工批次 v1.0》§3.1–§3.5
-- 所有时间存 UTC（TIMESTAMPTZ）；金额统一用 NUMERIC；span_start/span_end 按 Unicode 码点计。

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================================
-- 1. 实体域
-- ============================================================================
CREATE TABLE IF NOT EXISTS entities (
    entity_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL UNIQUE,
    thscode TEXT,
    code6 TEXT,
    entity_type TEXT NOT NULL DEFAULT 'company',
    subsector TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_entities_thscode ON entities (thscode);
CREATE INDEX IF NOT EXISTS idx_entities_code6 ON entities (code6);

CREATE TABLE IF NOT EXISTS entity_aliases (
    alias_id BIGSERIAL PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'short_name', -- full_name / short_name / subsidiary / affiliate
    is_ambiguous BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_entity_aliases_alias ON entity_aliases (alias);

CREATE TABLE IF NOT EXISTS entity_relations (
    relation_id BIGSERIAL PRIMARY KEY,
    parent_entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    child_entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL,
    child_name TEXT NOT NULL,
    relation_type TEXT NOT NULL, -- subsidiary / affiliate / supplier / partner
    note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS entity_mentions (
    mention_id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL,
    raw_mention TEXT NOT NULL,
    candidate_entity_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    resolved_entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'unresolved', -- resolved / unresolved / ignored
    resolved_by TEXT,
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_entity_mentions_status ON entity_mentions (status);

CREATE TABLE IF NOT EXISTS watchlist (
    thscode TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    subsector TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'sector_peer', -- core_chain / sector_peer
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 2. 文档与采集域
-- ============================================================================
CREATE TABLE IF NOT EXISTS doc_clusters (
    cluster_id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    canonical_title TEXT NOT NULL,
    first_doc_id TEXT,
    doc_count INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw_docs (
    doc_id TEXT PRIMARY KEY,
    primary_entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL,
    source_channel TEXT NOT NULL, -- ifind_notice / ifind_news / ifind_qa / kuaicha_notice_meta / fixture
    publisher TEXT NOT NULL,
    title TEXT NOT NULL,
    content_text TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    url_canonical TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL UNIQUE,
    cluster_id TEXT REFERENCES doc_clusters(cluster_id) ON DELETE SET NULL,
    language TEXT NOT NULL DEFAULT 'zh', -- zh / en / mixed
    is_excerpt BOOLEAN NOT NULL DEFAULT FALSE,
    title_only BOOLEAN NOT NULL DEFAULT FALSE,
    is_truncated BOOLEAN NOT NULL DEFAULT FALSE,
    is_reprint BOOLEAN NOT NULL DEFAULT FALSE,
    fetch_status TEXT NOT NULL DEFAULT 'ok', -- ok / partial / failed
    event_time TIMESTAMPTZ,
    disclose_time TIMESTAMPTZ,
    fetch_time TIMESTAMPTZ NOT NULL,
    update_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_inferred_time BOOLEAN NOT NULL DEFAULT FALSE,
    clean_rule_version TEXT NOT NULL DEFAULT 'clean_v1',
    license_note TEXT NOT NULL DEFAULT '',
    raw_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding vector(1536),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_raw_docs_disclose_time ON raw_docs (disclose_time DESC);
CREATE INDEX IF NOT EXISTS idx_raw_docs_entity ON raw_docs (primary_entity_id);
CREATE INDEX IF NOT EXISTS idx_raw_docs_cluster ON raw_docs (cluster_id);

CREATE TABLE IF NOT EXISTS fetch_status_log (
    log_id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    target_key TEXT,
    fetch_status TEXT NOT NULL, -- ok / partial / failed
    http_status INTEGER,
    record_count INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    error_message TEXT,
    upstream_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fetch_status_log_run ON fetch_status_log (run_id, created_at DESC);

-- ============================================================================
-- 3. 断言与事件聚合域
-- ============================================================================
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    primary_entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL,
    anchor_claim_id TEXT,
    title TEXT NOT NULL,
    one_liner TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', -- pending / corroborated / confirmed / corrected / denied / disputed
    is_stale BOOLEAN NOT NULL DEFAULT FALSE,
    evidence_tier TEXT NOT NULL DEFAULT 'E5', -- E1 / E2 / E3 / E4 / E5
    credibility TEXT NOT NULL DEFAULT 'low', -- high / medium / low
    current_version_no INTEGER NOT NULL DEFAULT 1,
    degraded BOOLEAN NOT NULL DEFAULT FALSE,
    degraded_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    stale_read_model BOOLEAN NOT NULL DEFAULT FALSE,
    first_disclose_time TIMESTAMPTZ,
    event_time TIMESTAMPTZ,
    fetch_time TIMESTAMPTZ,
    last_update_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_events_entity_update ON events (primary_entity_id, last_update_time DESC);
CREATE INDEX IF NOT EXISTS idx_events_last_update ON events (last_update_time DESC);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES raw_docs(doc_id) ON DELETE CASCADE,
    event_id TEXT REFERENCES events(event_id) ON DELETE SET NULL,
    subject TEXT NOT NULL,
    action_code TEXT NOT NULL,
    object_text TEXT NOT NULL DEFAULT '',
    quote TEXT NOT NULL,
    span_start INTEGER NOT NULL,
    span_end INTEGER NOT NULL,
    claim_type TEXT NOT NULL, -- fact / opinion / inference / rumor
    polarity TEXT NOT NULL DEFAULT 'neutral', -- affirm / deny / correct / neutral
    evidence_tier TEXT NOT NULL, -- E1 / E2 / E3 / E4 / E5
    confidence NUMERIC(5,4) NOT NULL DEFAULT 0.5,
    amount_decimal NUMERIC(24,4),
    amount_raw TEXT,
    amount_unit TEXT DEFAULT 'CNY',
    amount_scope TEXT NOT NULL DEFAULT 'unknown', -- new / cumulative / framework / intent / unknown
    claim_time TIMESTAMPTZ,
    is_inferred_time BOOLEAN NOT NULL DEFAULT FALSE,
    assertion_group_id TEXT,
    fingerprint TEXT NOT NULL,
    extractor_version TEXT NOT NULL DEFAULT 'rule_v1',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_claims_valid_span CHECK (span_start >= 0 AND span_end > span_start)
);

CREATE INDEX IF NOT EXISTS idx_claims_event_time ON claims (event_id, claim_time);
CREATE INDEX IF NOT EXISTS idx_claims_doc ON claims (doc_id);

CREATE TABLE IF NOT EXISTS assertion_groups (
    group_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    polarity TEXT NOT NULL,
    canonical_statement TEXT NOT NULL,
    independent_cluster_count INTEGER NOT NULL DEFAULT 1,
    best_tier TEXT NOT NULL DEFAULT 'E5',
    is_corroborated BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS event_members (
    claim_id TEXT PRIMARY KEY REFERENCES claims(claim_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'rule', -- ai / human / rule
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_event_members_event ON event_members (event_id);

CREATE TABLE IF NOT EXISTS merge_decisions (
    decision_id BIGSERIAL PRIMARY KEY,
    left_claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    right_claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    target_event_id TEXT REFERENCES events(event_id) ON DELETE SET NULL,
    decision TEXT NOT NULL, -- merge / split / unrelated / disputed_merge
    actor TEXT NOT NULL, -- rule / ai / human
    confidence NUMERIC(5,4),
    reason TEXT NOT NULL DEFAULT '',
    differing_aspects JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conflicts (
    conflict_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    left_claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    right_claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    attribute TEXT NOT NULL, -- amount / counterparty / progress / existence / scope / time
    status TEXT NOT NULL DEFAULT 'open', -- open / resolved
    needs_review BOOLEAN NOT NULL DEFAULT FALSE,
    adopted_claim_id TEXT REFERENCES claims(claim_id) ON DELETE SET NULL,
    resolution_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_conflicts_event_status ON conflicts (event_id, status);

CREATE TABLE IF NOT EXISTS event_versions (
    version_id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    state_before TEXT,
    state_after TEXT NOT NULL,
    one_liner_before TEXT,
    one_liner_after TEXT NOT NULL,
    evidence_tier_before TEXT,
    evidence_tier_after TEXT NOT NULL,
    trigger_claim_id TEXT REFERENCES claims(claim_id) ON DELETE SET NULL,
    diff_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor TEXT NOT NULL DEFAULT 'pipeline',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (event_id, version_no)
);

-- ============================================================================
-- 4. 人工覆盖、运维、行情、通知与评测域
-- ============================================================================
CREATE TABLE IF NOT EXISTS human_overrides (
    override_id BIGSERIAL PRIMARY KEY,
    target_type TEXT NOT NULL, -- event / claim / entity_mention
    target_id TEXT NOT NULL,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT NOT NULL,
    reason_code TEXT NOT NULL, -- false_merge / missed_merge / wrong_type / wrong_tier / wrong_span / hallucinated_amount / wrong_time / other
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'demo-admin',
    locked BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    scope TEXT NOT NULL, -- sync / build / summarize / notify / all
    status TEXT NOT NULL DEFAULT 'running', -- running / succeeded / degraded / failed
    degraded_items JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_message TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS stage_runs (
    stage_run_id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    stage TEXT NOT NULL, -- S0..S8
    status TEXT NOT NULL, -- ok / degraded / failed
    input_count INTEGER NOT NULL DEFAULT 0,
    output_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    error_detail JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    run_id TEXT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    prompt_id TEXT,
    prompt_version TEXT,
    model TEXT,
    input_digest TEXT,
    input_excerpt TEXT,
    output_json JSONB,
    confidence NUMERIC(5,4),
    latency_ms INTEGER,
    tokens_in INTEGER,
    tokens_out INTEGER,
    overridden_by BIGINT REFERENCES human_overrides(override_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- audit_log append-only 保护触发器
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only; UPDATE and DELETE are forbidden';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_log_no_update ON audit_log;
CREATE TRIGGER trg_audit_log_no_update
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();

CREATE TABLE IF NOT EXISTS llm_cache (
    cache_key TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    model TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    output_json JSONB NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS market_snapshots (
    snapshot_id BIGSERIAL PRIMARY KEY,
    thscode TEXT NOT NULL,
    trade_date DATE NOT NULL,
    open_price NUMERIC(14,4),
    high_price NUMERIC(14,4),
    low_price NUMERIC(14,4),
    close_price NUMERIC(14,4),
    volume NUMERIC(20,2),
    turnover NUMERIC(24,2),
    fetch_status TEXT NOT NULL DEFAULT 'ok',
    source_name TEXT NOT NULL DEFAULT 'fuyao',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (thscode, trade_date)
);

CREATE TABLE IF NOT EXISTS stale_policy_config (
    event_category TEXT PRIMARY KEY,
    stale_days INTEGER NOT NULL,
    description TEXT NOT NULL
);

INSERT INTO stale_policy_config (event_category, stale_days, description) VALUES
    ('framework', 90, '框架协议类事件默认 90 天无实质进展标记过期'),
    ('intent', 180, '合作意向类事件默认 180 天无实质进展标记过期'),
    ('general', 30, '一般事件默认 30 天无更新标记过期')
ON CONFLICT (event_category) DO NOTHING;

CREATE TABLE IF NOT EXISTS watches (
    watch_id BIGSERIAL PRIMARY KEY,
    target_type TEXT NOT NULL, -- event / entity
    target_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (target_type, target_id)
);

CREATE TABLE IF NOT EXISTS notices (
    notice_id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    merge_bucket_key TEXT NOT NULL, -- 24h 合并键
    change_type TEXT NOT NULL, -- state_flip / denied / corrected / new_e1 / stale / new_conflict
    summary_before TEXT,
    summary_after TEXT NOT NULL,
    trigger_count INTEGER NOT NULL DEFAULT 1,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notices_unread ON notices (is_read, created_at DESC);

CREATE TABLE IF NOT EXISTS eval_labels (
    label_id BIGSERIAL PRIMARY KEY,
    dataset_version TEXT NOT NULL,
    split TEXT NOT NULL, -- dev / test
    event_cluster_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    human_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    expected_claim_type TEXT,
    expected_polarity TEXT,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_runs (
    eval_run_id TEXT PRIMARY KEY,
    dataset_version TEXT NOT NULL,
    split TEXT NOT NULL,
    method TEXT NOT NULL, -- rule / embedding / llm
    git_sha TEXT NOT NULL,
    prompt_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    metrics_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_results (
    result_id BIGSERIAL PRIMARY KEY,
    eval_run_id TEXT NOT NULL REFERENCES eval_runs(eval_run_id) ON DELETE CASCADE,
    sample_id TEXT NOT NULL,
    is_correct BOOLEAN NOT NULL,
    failure_category TEXT,
    detail_json JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- ============================================================================
-- 5. 只读模型与视图（Web 只读层契约）
-- ============================================================================
CREATE TABLE IF NOT EXISTS event_read_model (
    event_id TEXT PRIMARY KEY REFERENCES events(event_id) ON DELETE CASCADE,
    source_version_no INTEGER NOT NULL,
    payload_json JSONB NOT NULL,
    degraded BOOLEAN NOT NULL DEFAULT FALSE,
    built_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE VIEW v_event_list AS
SELECT
    e.event_id,
    e.primary_entity_id,
    ent.canonical_name AS primary_entity_name,
    ent.thscode AS primary_thscode,
    e.title,
    e.one_liner,
    e.state,
    e.is_stale,
    e.evidence_tier,
    e.credibility,
    e.current_version_no,
    e.degraded,
    e.stale_read_model,
    e.event_time,
    e.first_disclose_time,
    e.fetch_time,
    e.last_update_time,
    COALESCE((SELECT COUNT(*) FROM conflicts c WHERE c.event_id = e.event_id AND c.status = 'open'), 0) AS open_conflict_count,
    COALESCE((SELECT COUNT(*) FROM claims cl WHERE cl.event_id = e.event_id), 0) AS claim_count,
    COALESCE((SELECT COUNT(DISTINCT rd.cluster_id) FROM claims cl JOIN raw_docs rd ON rd.doc_id = cl.doc_id WHERE cl.event_id = e.event_id), 0) AS independent_source_count
FROM events e
LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id;

CREATE OR REPLACE VIEW v_audit_feed AS
SELECT
    a.audit_id,
    a.run_id,
    a.actor,
    a.action,
    a.target_type,
    a.target_id,
    a.prompt_id,
    a.prompt_version,
    a.model,
    a.confidence,
    a.latency_ms,
    a.tokens_in,
    a.tokens_out,
    a.overridden_by,
    a.created_at
FROM audit_log a
ORDER BY a.created_at DESC;
