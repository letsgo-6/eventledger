import { z } from "zod";
import { cachedQuery } from "./cache";
import { CURATED_EVENT_IDS } from "./curated";
import { getReadPool } from "./db";

export const EventListItemSchema = z.object({
  event_id: z.string(),
  primary_entity_id: z.string().nullable(),
  primary_entity_name: z.string().nullable(),
  primary_thscode: z.string().nullable(),
  title: z.string(),
  one_liner: z.string(),
  state: z.enum(["pending", "corroborated", "confirmed", "corrected", "denied", "disputed"]),
  is_stale: z.boolean(),
  evidence_tier: z.enum(["E1", "E2", "E3", "E4", "E5"]),
  credibility: z.enum(["high", "medium", "low"]),
  current_version_no: z.number().int(),
  degraded: z.boolean(),
  event_time: z.union([z.string(), z.date()]).nullable(),
  first_disclose_time: z.union([z.string(), z.date()]).nullable(),
  fetch_time: z.union([z.string(), z.date()]).nullable(),
  last_update_time: z.union([z.string(), z.date()]),
  open_conflict_count: z.coerce.number().int(),
  claim_count: z.coerce.number().int(),
  independent_source_count: z.coerce.number().int(),
});

export type EventListItem = z.infer<typeof EventListItemSchema>;

export interface EventListFilters {
  ticker?: string;
  state?: string;
  tier?: string;
  onlyConflicts?: boolean;
  onlyE12?: boolean;
  onlyMultiVer?: boolean;
  sort?: "updated" | "disclosed";
  limit?: number;
}

export interface WatchlistOption {
  thscode: string;
  display_name: string;
  subsector: string;
}

export interface HealthSummary {
  latestRun: {
    run_id: string;
    scope: string;
    status: string;
    degraded_items: Array<{ capability?: string; reason?: string }>;
    error_message: string | null;
    started_at: string;
    finished_at: string | null;
  } | null;
  failedFetchCount: number;
  recentFetchIssues: Array<{
    source_name: string;
    fetch_status: string;
    error_code: string | null;
    error_message: string | null;
    created_at: string;
  }>;
  totalDocs: number;
  totalEvents: number;
  unreadNoticesCount: number;
}

export interface ClaimDetail {
  claim_id: string;
  doc_id: string;
  subject: string;
  action_code: string;
  object_text: string;
  quote: string;
  span_start: number;
  span_end: number;
  claim_type: "fact" | "opinion" | "inference" | "rumor";
  polarity: "affirm" | "deny" | "correct" | "neutral";
  evidence_tier: "E1" | "E2" | "E3" | "E4" | "E5";
  confidence: number;
  amount_decimal: string | null;
  amount_raw: string | null;
  amount_unit: string | null;
  amount_scope: string;
  claim_time: string | null;
  is_inferred_time: boolean;
  extractor_version: string;
  doc_title: string;
  source_channel: string;
  publisher: string;
  url: string;
  content_text: string;
  title_only: boolean;
  is_excerpt: boolean;
  is_reprint: boolean;
  language: string;
  cluster_id: string | null;
  cluster_doc_count: number;
  disclose_time: string | null;
  event_time: string | null;
  fetch_time: string;
  update_time: string;
}

export interface EventVersionItem {
  event_id: string;
  version_no: number;
  state_before: string | null;
  state_after: "pending" | "corroborated" | "confirmed" | "corrected" | "denied" | "disputed";
  one_liner_before: string | null;
  one_liner_after: string;
  evidence_tier_before: string | null;
  evidence_tier_after: "E1" | "E2" | "E3" | "E4" | "E5";
  trigger_claim_id: string | null;
  diff_json: {
    added?: string[];
    overturned?: string[];
    replaced?: string[];
  };
  actor: string;
  day_key?: string;
}

export interface ConflictItem {
  conflict_id: string;
  event_id: string;
  left_claim_id: string;
  right_claim_id: string;
  attribute: string;
  status: "open" | "resolved";
  needs_review: boolean;
  adopted_claim_id: string | null;
  resolution_reason: string | null;
}

export interface AmountScopedEntry {
  claim_id: string;
  doc_id: string;
  evidence_tier: string;
  amount_raw: string;
  amount_decimal: string | null;
  amount_unit: string;
  amount_scope: string;
}

export interface HumanOverrideItem {
  override_id: number;
  target_type: "event" | "claim" | "entity_mention";
  target_id: string;
  field_name: string;
  old_value: string | null;
  new_value: string;
  reason_code: string;
  note: string | null;
  actor: string;
  locked: boolean;
  created_at: string;
}

export interface EntityMentionItem {
  mention_id: number;
  doc_id: string;
  doc_title: string;
  doc_excerpt?: string;
  raw_mention: string;
  candidate_entity_ids: string[];
  resolved_entity_id: string | null;
  resolved_entity_name?: string | null;
  status: "unresolved" | "resolved" | "ignored";
  resolved_by: string | null;
  resolved_at: string | null;
  event_id?: string | null;
}

export interface MergeTargetOption {
  event_id: string;
  title: string;
  state: string;
  evidence_tier: string;
  current_version_no: number;
  thscode: string | null;
}

export interface AiMergeDecisionItem {
  decision_id: number;
  left_claim_id: string;
  right_claim_id: string;
  decision: string;
  actor: string;
  confidence: number | null;
  reason: string;
  differing_aspects: string[];
}

export interface EventDetailData {
  readModel: {
    event_id: string;
    title: string;
    one_liner: string;
    state: "pending" | "corroborated" | "confirmed" | "corrected" | "denied" | "disputed";
    is_stale: boolean;
    evidence_tier: "E1" | "E2" | "E3" | "E4" | "E5";
    credibility: "high" | "medium" | "low";
    current_version_no: number;
    degraded: boolean;
    degraded_reasons: string[];
    has_valid_evidence: boolean;
    entity: {
      entity_id: string | null;
      canonical_name: string | null;
      thscode: string | null;
      subsector: string | null;
    };
    time_quad: {
      event_time: string | null;
      disclose_time: string | null;
      fetch_time: string | null;
      update_time: string | null;
      is_inferred_time: boolean;
    };
    source_breakdown: Record<string, number>;
    tier_breakdown: Record<string, number>;
    facts: Array<{ text: string; claim_id: string; doc_id: string; evidence_tier: string }>;
    inferences: Array<{ text: string; claim_id: string; doc_id: string; evidence_tier: string }>;
    unknowns: string[];
    versions?: EventVersionItem[];
    conflicts?: ConflictItem[];
    amount_groups_by_scope?: Record<string, AmountScopedEntry[]>;
    market_window: {
      thscode: string | null;
      status: string;
      window_return_pct: number | null;
      disclaimer?: string;
      bars: Array<{ trade_date: string; close_price: number | null; volume: number | null }>;
    };
    human_overrides?: HumanOverrideItem[];
    unresolved_mentions?: EntityMentionItem[];
    independent_cluster_count?: number;
    total_doc_count?: number;
    built_at: string;
    source_version_no: number;
  };
  claims: ClaimDetail[];
  boundaryDocs: Array<{
    doc_id: string;
    title: string;
    publisher: string;
    source_channel: string;
    language: string;
    title_only: boolean;
    url: string;
    disclose_time: string | null;
    fetch_time: string;
    unprocessed_reason: string | null;
  }>;
  humanOverrides: HumanOverrideItem[];
  mentions: EntityMentionItem[];
  mergeTargets: MergeTargetOption[];
  aiMergeReasons: AiMergeDecisionItem[];
  isWatched: boolean;
}

export interface NoticeItem {
  notice_id: number;
  event_id: string;
  event_title: string;
  entity_name: string | null;
  thscode: string | null;
  version_no: number;
  change_type: "state_flip" | "denied" | "corrected" | "new_e1" | "stale" | "new_conflict";
  summary_before: string | null;
  summary_after: string;
  trigger_count: number;
  is_read: boolean;
  created_at: string;
}

export async function getHealthSummary(): Promise<HealthSummary> {
  return cachedQuery("health_summary", 1_800_000, async () => {
    const pool = getReadPool();
    const [runRes, issueRes, statsRes] = await Promise.all([
      pool.query(
        `SELECT run_id, scope, status, degraded_items, error_message, started_at, finished_at
         FROM pipeline_runs ORDER BY started_at DESC LIMIT 1`
      ),
      pool.query(
        `SELECT source_name, fetch_status, error_code, error_message, created_at
         FROM fetch_status_log WHERE fetch_status != 'ok' ORDER BY created_at DESC LIMIT 5`
      ),
      pool.query(
        `SELECT
           (SELECT COUNT(*) FROM raw_docs) AS doc_cnt,
           (SELECT COUNT(*) FROM events) AS evt_cnt,
           (SELECT COUNT(*) FROM notices WHERE is_read = FALSE) AS unread_cnt`
      ),
    ]);

    const r = runRes.rows[0] || null;
    return {
      latestRun: r
        ? {
            run_id: String(r.run_id),
            scope: String(r.scope),
            status: String(r.status),
            degraded_items: Array.isArray(r.degraded_items) ? r.degraded_items : [],
            error_message: r.error_message ? String(r.error_message) : null,
            started_at: new Date(r.started_at).toISOString(),
            finished_at: r.finished_at ? new Date(r.finished_at).toISOString() : null,
          }
        : null,
      failedFetchCount: issueRes.rows.length,
      recentFetchIssues: issueRes.rows.map((x: Record<string, unknown>) => ({
        source_name: String(x.source_name),
        fetch_status: String(x.fetch_status),
        error_code: x.error_code ? String(x.error_code) : null,
        error_message: x.error_message ? String(x.error_message) : null,
        created_at: new Date(String(x.created_at)).toISOString(),
      })),
      totalDocs: Number(statsRes.rows[0]?.doc_cnt || 0),
      totalEvents: Number(statsRes.rows[0]?.evt_cnt || 0),
      unreadNoticesCount: Number(statsRes.rows[0]?.unread_cnt || 0),
    };
  });
}

export async function listWatchlist(): Promise<WatchlistOption[]> {
  return cachedQuery("watchlist", 1_800_000, async () => {
    const pool = getReadPool();
    const res = await pool.query(
      `SELECT thscode, display_name, subsector FROM watchlist WHERE is_active = TRUE ORDER BY role ASC, thscode ASC`
    );
    return res.rows.map((r: Record<string, unknown>) => ({
      thscode: String(r.thscode),
      display_name: String(r.display_name),
      subsector: String(r.subsector),
    }));
  });
}

export async function listAllEvents(): Promise<EventListItem[]> {
  return cachedQuery("all_events_v1", 1_800_000, async () => {
    const pool = getReadPool();
    const res = await pool.query(
      `SELECT * FROM v_event_list ORDER BY last_update_time DESC, current_version_no DESC, claim_count DESC LIMIT 350`
    );
    return res.rows.map((row: Record<string, unknown>) => EventListItemSchema.parse(row));
  });
}

export async function listCuratedEvents(): Promise<EventListItem[]> {
  return cachedQuery("events:curated", 1_800_000, async () => {
    const pool = getReadPool();
    const res = await pool.query(
      `SELECT * FROM v_event_list
       WHERE event_id = ANY($1) OR event_id LIKE 'evt_live_%'
       ORDER BY (current_version_no > 1) DESC,
                open_conflict_count DESC,
                last_update_time DESC,
                claim_count DESC
       LIMIT 60`,
      [CURATED_EVENT_IDS]
    );
    return res.rows.map((row: Record<string, unknown>) => EventListItemSchema.parse(row));
  });
}

export async function listEvents(filters: EventListFilters = {}): Promise<EventListItem[]> {
  const key = `events:${JSON.stringify(filters)}`;
  return cachedQuery(key, 1_800_000, async () => {
    const pool = getReadPool();
    const conditions: string[] = [];
    const params: unknown[] = [];

    if (filters.ticker) {
      params.push(filters.ticker);
      conditions.push(`primary_thscode = $${params.length}`);
    }
    if (filters.state) {
      params.push(filters.state);
      conditions.push(`state = $${params.length}`);
    }
    if (filters.tier) {
      params.push(filters.tier);
      conditions.push(`evidence_tier = $${params.length}`);
    }
    if (filters.onlyConflicts) {
      conditions.push(`open_conflict_count > 0`);
    }
    if (filters.onlyE12) {
      conditions.push(`evidence_tier IN ('E1', 'E2')`);
    }
    if (filters.onlyMultiVer) {
      conditions.push(`current_version_no >= 2`);
    }

    const whereClause = conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";
    const orderClause =
      filters.sort === "disclosed"
        ? `ORDER BY first_disclose_time DESC NULLS LAST, last_update_time DESC`
        : `ORDER BY last_update_time DESC, current_version_no DESC, claim_count DESC`;

    params.push(filters.limit ?? 80);
    const res = await pool.query(
      `SELECT * FROM v_event_list ${whereClause} ${orderClause} LIMIT $${params.length}`,
      params
    );
    return res.rows.map((row: Record<string, unknown>) => EventListItemSchema.parse(row));
  });
}

export async function getEventDetail(eventId: string): Promise<EventDetailData | null> {
  return cachedQuery(`event_detail:${eventId}`, 1_800_000, async () => {
    const pool = getReadPool();

    // 单轮并发查询（1 RTT 完成全部详情读写，避免远程数据库多次串行往返）
    const [rmRes, claimsRes, boundaryDocsRes, watchRes, mergeTargetRes, overrideRes, mentionRes, aiMergeRes] =
      await Promise.all([
        pool.query(`SELECT payload_json FROM event_read_model WHERE event_id = $1`, [eventId]),
        pool.query(
          `SELECT c.claim_id, c.doc_id, c.subject, c.action_code, c.object_text, c.quote,
                  c.span_start, c.span_end, c.claim_type, c.polarity, c.evidence_tier,
                  c.confidence::float AS confidence, c.amount_decimal::text AS amount_decimal,
                  c.amount_raw, c.amount_unit, c.amount_scope, c.claim_time, c.is_inferred_time,
                  c.extractor_version,
                  d.title AS doc_title, d.source_channel, d.publisher, d.url, d.content_text,
                  d.title_only, d.is_excerpt, d.is_reprint, d.language, d.cluster_id,
                  COALESCE(dc.doc_count, 1) AS cluster_doc_count,
                  d.disclose_time, d.event_time, d.fetch_time, d.update_time
           FROM claims c
           JOIN raw_docs d ON d.doc_id = c.doc_id
           LEFT JOIN doc_clusters dc ON dc.cluster_id = d.cluster_id
           WHERE c.event_id = $1
           ORDER BY
             CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
             d.disclose_time ASC NULLS LAST,
             c.claim_id ASC`,
          [eventId]
        ),
        pool.query(
          `SELECT d.doc_id, d.title, d.publisher, d.source_channel, d.language, d.title_only, d.url,
                  d.disclose_time, d.fetch_time, d.raw_meta->>'unprocessed_reason' AS unprocessed_reason
           FROM raw_docs d
           JOIN events ev ON ev.event_id = $1
           WHERE d.primary_entity_id = ev.primary_entity_id AND (d.language = 'en' OR d.title_only = TRUE)
           ORDER BY d.disclose_time DESC NULLS LAST
           LIMIT 10`,
          [eventId]
        ),
        pool.query(
          `SELECT 1 FROM watches WHERE target_type = 'event' AND target_id = $1 LIMIT 1`,
          [eventId]
        ),
        pool.query(
          `SELECT e.event_id, e.title, e.state, e.evidence_tier, e.current_version_no, ent.thscode
           FROM events e
           JOIN events cur ON cur.event_id = $1
           LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
           WHERE e.event_id != $1
             AND (cur.primary_entity_id IS NULL OR e.primary_entity_id = cur.primary_entity_id)
           ORDER BY e.last_update_time DESC
           LIMIT 20`,
          [eventId]
        ),
        pool.query(
          `SELECT override_id, target_type, target_id, field_name, old_value, new_value,
                  reason_code, note, actor, locked, created_at
           FROM human_overrides
           WHERE locked = TRUE
             AND (
               (target_type = 'event' AND target_id = $1)
               OR (target_type = 'claim' AND target_id IN (SELECT claim_id FROM claims WHERE event_id = $1))
             )
           ORDER BY created_at DESC, override_id DESC`,
          [eventId]
        ),
        pool.query(
          `SELECT m.mention_id, m.doc_id, m.raw_mention, m.candidate_entity_ids,
                  m.resolved_entity_id, ent.canonical_name AS resolved_entity_name,
                  m.status, m.resolved_by, m.resolved_at, d.title AS doc_title
           FROM entity_mentions m
           JOIN raw_docs d ON d.doc_id = m.doc_id
           LEFT JOIN entities ent ON ent.entity_id = m.resolved_entity_id
           WHERE m.doc_id IN (SELECT DISTINCT doc_id FROM claims WHERE event_id = $1)
           ORDER BY m.mention_id ASC`,
          [eventId]
        ),
        pool.query(
          `SELECT md.decision_id, md.left_claim_id, md.right_claim_id, md.decision, md.actor,
                  md.confidence::float AS confidence, md.reason, md.differing_aspects
           FROM merge_decisions md
           WHERE md.is_active = TRUE
             AND md.decision IN ('merge', 'disputed_merge')
             AND (
               md.target_event_id = $1
               OR md.left_claim_id IN (SELECT claim_id FROM claims WHERE event_id = $1)
               OR md.right_claim_id IN (SELECT claim_id FROM claims WHERE event_id = $1)
             )
           ORDER BY CASE md.actor WHEN 'human' THEN 0 WHEN 'ai' THEN 1 ELSE 2 END, md.confidence DESC NULLS LAST
           LIMIT 6`,
          [eventId]
        ),
      ]);

    if (rmRes.rows.length === 0) {
      return null;
    }
    const readModel = rmRes.rows[0].payload_json as EventDetailData["readModel"];

    const claims: ClaimDetail[] = claimsRes.rows.map((r: Record<string, unknown>) => ({
      claim_id: String(r.claim_id),
      doc_id: String(r.doc_id),
      subject: String(r.subject),
      action_code: String(r.action_code),
      object_text: String(r.object_text || ""),
      quote: String(r.quote),
      span_start: Number(r.span_start),
      span_end: Number(r.span_end),
      claim_type: r.claim_type as ClaimDetail["claim_type"],
      polarity: r.polarity as ClaimDetail["polarity"],
      evidence_tier: r.evidence_tier as ClaimDetail["evidence_tier"],
      confidence: Number(r.confidence),
      amount_decimal: r.amount_decimal ? String(r.amount_decimal) : null,
      amount_raw: r.amount_raw ? String(r.amount_raw) : null,
      amount_unit: r.amount_unit ? String(r.amount_unit) : null,
      amount_scope: String(r.amount_scope),
      claim_time: r.claim_time ? new Date(String(r.claim_time)).toISOString() : null,
      is_inferred_time: Boolean(r.is_inferred_time),
      extractor_version: String(r.extractor_version),
      doc_title: String(r.doc_title),
      source_channel: String(r.source_channel),
      publisher: String(r.publisher),
      url: String(r.url || ""),
      content_text: String(r.content_text || ""),
      title_only: Boolean(r.title_only),
      is_excerpt: Boolean(r.is_excerpt),
      is_reprint: Boolean(r.is_reprint),
      language: String(r.language),
      cluster_id: r.cluster_id ? String(r.cluster_id) : null,
      cluster_doc_count: Number(r.cluster_doc_count || 1),
      disclose_time: r.disclose_time ? new Date(String(r.disclose_time)).toISOString() : null,
      event_time: r.event_time ? new Date(String(r.event_time)).toISOString() : null,
      fetch_time: new Date(String(r.fetch_time)).toISOString(),
      update_time: new Date(String(r.update_time)).toISOString(),
    }));

    const boundaryDocs = boundaryDocsRes.rows.map((r: Record<string, unknown>) => ({
      doc_id: String(r.doc_id),
      title: String(r.title),
      publisher: String(r.publisher),
      source_channel: String(r.source_channel),
      language: String(r.language),
      title_only: Boolean(r.title_only),
      url: String(r.url || ""),
      disclose_time: r.disclose_time ? new Date(String(r.disclose_time)).toISOString() : null,
      fetch_time: new Date(String(r.fetch_time)).toISOString(),
      unprocessed_reason: r.unprocessed_reason ? String(r.unprocessed_reason) : null,
    }));

    const humanOverrides: HumanOverrideItem[] = overrideRes.rows.map((r: Record<string, unknown>) => ({
      override_id: Number(r.override_id),
      target_type: r.target_type as HumanOverrideItem["target_type"],
      target_id: String(r.target_id),
      field_name: String(r.field_name),
      old_value: r.old_value ? String(r.old_value) : null,
      new_value: String(r.new_value),
      reason_code: String(r.reason_code),
      note: r.note ? String(r.note) : null,
      actor: String(r.actor),
      locked: Boolean(r.locked),
      created_at: new Date(String(r.created_at)).toISOString(),
    }));

    const mentions: EntityMentionItem[] = mentionRes.rows.map((r: Record<string, unknown>) => ({
      mention_id: Number(r.mention_id),
      doc_id: String(r.doc_id),
      doc_title: String(r.doc_title),
      raw_mention: String(r.raw_mention),
      candidate_entity_ids: Array.isArray(r.candidate_entity_ids)
        ? r.candidate_entity_ids.map(String)
        : [],
      resolved_entity_id: r.resolved_entity_id ? String(r.resolved_entity_id) : null,
      resolved_entity_name: r.resolved_entity_name ? String(r.resolved_entity_name) : null,
      status: r.status as EntityMentionItem["status"],
      resolved_by: r.resolved_by ? String(r.resolved_by) : null,
      resolved_at: r.resolved_at ? new Date(String(r.resolved_at)).toISOString() : null,
      event_id: eventId,
    }));

    const mergeTargets: MergeTargetOption[] = mergeTargetRes.rows.map((r: Record<string, unknown>) => ({
      event_id: String(r.event_id),
      title: String(r.title),
      state: String(r.state),
      evidence_tier: String(r.evidence_tier),
      current_version_no: Number(r.current_version_no),
      thscode: r.thscode ? String(r.thscode) : null,
    }));

    const aiMergeReasons: AiMergeDecisionItem[] = aiMergeRes.rows.map((r: Record<string, unknown>) => ({
      decision_id: Number(r.decision_id),
      left_claim_id: String(r.left_claim_id),
      right_claim_id: String(r.right_claim_id),
      decision: String(r.decision),
      actor: String(r.actor),
      confidence: r.confidence !== null && r.confidence !== undefined ? Number(r.confidence) : null,
      reason: String(r.reason || ""),
      differing_aspects: Array.isArray(r.differing_aspects) ? r.differing_aspects.map(String) : [],
    }));

    return {
      readModel,
      claims,
      boundaryDocs,
      humanOverrides,
      mentions,
      mergeTargets,
      aiMergeReasons,
      isWatched: watchRes.rows.length > 0,
    };
  });
}

export async function listNotices(onlyUnread = false): Promise<{
  unreadCount: number;
  notices: NoticeItem[];
}> {
  return cachedQuery(`notices:${onlyUnread}`, 1_800_000, async () => {
    const pool = getReadPool();
    const where = onlyUnread ? "WHERE n.is_read = FALSE" : "";
    const [listRes, cntRes] = await Promise.all([
      pool.query(
        `SELECT n.notice_id, n.event_id, e.title AS event_title,
                ent.canonical_name AS entity_name, ent.thscode,
                n.version_no, n.change_type, n.summary_before, n.summary_after,
                n.trigger_count, n.is_read, n.created_at
         FROM notices n
         JOIN events e ON e.event_id = n.event_id
         LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
         ${where}
         ORDER BY n.is_read ASC, n.created_at DESC, n.notice_id DESC
         LIMIT 100`
      ),
      pool.query(`SELECT COUNT(*) AS cnt FROM notices WHERE is_read = FALSE`),
    ]);

    return {
      unreadCount: Number(cntRes.rows[0]?.cnt || 0),
      notices: listRes.rows.map((r: Record<string, unknown>) => ({
        notice_id: Number(r.notice_id),
        event_id: String(r.event_id),
        event_title: String(r.event_title),
        entity_name: r.entity_name ? String(r.entity_name) : null,
        thscode: r.thscode ? String(r.thscode) : null,
        version_no: Number(r.version_no),
        change_type: r.change_type as NoticeItem["change_type"],
        summary_before: r.summary_before ? String(r.summary_before) : null,
        summary_after: String(r.summary_after),
        trigger_count: Number(r.trigger_count),
        is_read: Boolean(r.is_read),
        created_at: new Date(String(r.created_at)).toISOString(),
      })),
    };
  });
}

export interface EvalRunRow {
  eval_run_id: string;
  dataset_version: string;
  split: "dev" | "test";
  method: "rule" | "embedding" | "llm";
  git_sha: string;
  prompt_versions: Record<string, string>;
  metrics_json: {
    tp: number;
    fp: number;
    fn: number;
    precision: number;
    recall: number;
    f1: number;
    purity: number;
    pred_clusters_count: number;
    gold_clusters_count: number;
    events_count?: number;
    docs_count?: number;
    span_valid_rate?: number;
    claim_type_acc_60?: number;
    polarity_acc_60?: number;
    deny_correct_acc?: number;
    time_norm_acc?: number;
    avg_human_overrides?: number;
    claim_type_confusion?: { labels: string[]; matrix: number[][] };
    llm_pairs_count?: number;
  };
  created_at: string;
}

export interface EvalFailureCase {
  result_id: number;
  eval_run_id: string;
  sample_id: string;
  is_correct: boolean;
  failure_category: string;
  detail_json: {
    split?: string;
    method?: string;
    error_type?: string;
    event_id?: string | null;
    doc_id?: string;
    paired_doc_id?: string;
    doc_title?: string;
    paired_doc_title?: string;
    gold_event_id?: string;
    error_description?: string;
    expected_or_fixed_result?: string;
  };
}

export interface EvalDashboardData {
  latestDatasetVersion: string;
  latestRuns: EvalRunRow[];
  previousRuns: EvalRunRow[];
  failureCases: EvalFailureCase[];
  datasetStats: Array<{
    dataset_version: string;
    split: string;
    event_count: number;
    doc_count: number;
    human_confirmed: boolean;
  }>;
  totalOverridesCount: number;
  totalEventsCount: number;
}

export async function getEvalDashboardData(): Promise<EvalDashboardData> {
  return cachedQuery("eval_dashboard_v1", 1_800_000, async () => {
    const pool = getReadPool();
  const [runsRes, labelStatsRes, ovCntRes, evtCntRes] = await Promise.all([
    pool.query(`SELECT * FROM eval_runs ORDER BY created_at DESC, eval_run_id DESC LIMIT 40`),
    pool.query(
      `SELECT dataset_version, split,
              COUNT(DISTINCT event_cluster_id) AS event_count,
              COUNT(DISTINCT doc_id) AS doc_count,
              BOOL_AND(human_confirmed) AS human_confirmed
       FROM eval_labels
       GROUP BY dataset_version, split
       ORDER BY dataset_version DESC, split ASC`
    ),
    pool.query(`SELECT COUNT(*) AS cnt FROM human_overrides`),
    pool.query(`SELECT COUNT(*) AS cnt FROM events`),
  ]);

  const allRuns: EvalRunRow[] = runsRes.rows.map((r: Record<string, unknown>) => ({
    eval_run_id: String(r.eval_run_id),
    dataset_version: String(r.dataset_version),
    split: r.split as EvalRunRow["split"],
    method: r.method as EvalRunRow["method"],
    git_sha: String(r.git_sha),
    prompt_versions: (r.prompt_versions as Record<string, string>) || {},
    metrics_json: r.metrics_json as EvalRunRow["metrics_json"],
    created_at: new Date(String(r.created_at)).toISOString(),
  }));

  const latestDatasetVersion = allRuns[0]?.dataset_version || "gold_b3_v1";
  const latestMap = new Map<string, EvalRunRow>();
  const previousMap = new Map<string, EvalRunRow>();
  for (const run of allRuns) {
    if (run.dataset_version === latestDatasetVersion) {
      const k = `${run.split}:${run.method}`;
      if (!latestMap.has(k)) {
        latestMap.set(k, run);
      } else if (!previousMap.has(k)) {
        previousMap.set(k, run);
      }
    }
  }
  // 若同数据集无上一轮对照，则退回上一个数据集版本（例如 gold_b2_v1）
  if (previousMap.size === 0) {
    for (const run of allRuns) {
      if (run.dataset_version !== latestDatasetVersion) {
        const k = `${run.split}:${run.method}`;
        if (!previousMap.has(k)) {
          previousMap.set(k, run);
        }
      }
    }
  }

  const latestRuns = Array.from(latestMap.values());
  const previousRuns = Array.from(previousMap.values());
  const latestIds = latestRuns.map((r) => r.eval_run_id);

  let failureCases: EvalFailureCase[] = [];
  if (latestIds.length > 0) {
    const resRows = await pool.query(
      `SELECT result_id, eval_run_id, sample_id, is_correct, failure_category, detail_json
       FROM eval_results
       WHERE eval_run_id = ANY($1)
       ORDER BY is_correct ASC, result_id ASC`,
      [latestIds]
    );
    failureCases = resRows.rows.map((r: Record<string, unknown>) => ({
      result_id: Number(r.result_id),
      eval_run_id: String(r.eval_run_id),
      sample_id: String(r.sample_id),
      is_correct: Boolean(r.is_correct),
      failure_category: String(r.failure_category || "other"),
      detail_json: (r.detail_json as EvalFailureCase["detail_json"]) || {},
    }));
  }

  return {
    latestDatasetVersion,
    latestRuns,
    previousRuns,
    failureCases,
    datasetStats: labelStatsRes.rows.map((r: Record<string, unknown>) => ({
      dataset_version: String(r.dataset_version),
      split: String(r.split),
      event_count: Number(r.event_count),
      doc_count: Number(r.doc_count),
      human_confirmed: Boolean(r.human_confirmed),
    })),
    totalOverridesCount: Number(ovCntRes.rows[0]?.cnt || 0),
    totalEventsCount: Number(evtCntRes.rows[0]?.cnt || 0),
  };
  });
}

export interface AuditLogRow {
  audit_id: number;
  run_id: string | null;
  actor: string;
  action: string;
  target_type: string;
  target_id: string;
  prompt_id: string | null;
  prompt_version: string | null;
  model: string | null;
  input_excerpt: string | null;
  output_json: unknown;
  confidence: number | null;
  latency_ms: number | null;
  tokens_in: number | null;
  tokens_out: number | null;
  overridden_by: number | null;
  created_at: string;
  matched_override?: HumanOverrideItem | null;
  linked_event_id?: string | null;
}

export interface AuditDashboardData {
  logs: AuditLogRow[];
  overrides: HumanOverrideItem[];
  mentions: EntityMentionItem[];
  costSummary: Array<{
    action: string;
    actor: string;
    call_count: number;
    total_tokens_in: number;
    total_tokens_out: number;
    avg_latency_ms: number;
  }>;
  reasonBreakdown: Record<string, number>;
}

export async function getAuditDashboardData(filters: {
  action?: string;
  actor?: string;
  keyword?: string;
} = {}): Promise<AuditDashboardData> {
  return cachedQuery(`audit_dashboard:${JSON.stringify(filters)}`, 1_800_000, async () => {
  const pool = getReadPool();
  const conds: string[] = [];
  const params: unknown[] = [];

  if (filters.action) {
    params.push(filters.action);
    conds.push(`action = $${params.length}`);
  }
  if (filters.actor) {
    params.push(filters.actor);
    conds.push(`actor = $${params.length}`);
  }
  if (filters.keyword) {
    params.push(`%${filters.keyword}%`);
    conds.push(`(target_id ILIKE $${params.length} OR COALESCE(input_excerpt, '') ILIKE $${params.length})`);
  }
  const whereSql = conds.length > 0 ? `WHERE ${conds.join(" AND ")}` : "";

  const [logsRes, overridesRes, mentionsRes, costRes, claimEvtRes] = await Promise.all([
    pool.query(
      `SELECT audit_id, run_id, actor, action, target_type, target_id,
              prompt_id, prompt_version, model, input_excerpt, output_json,
              confidence::float AS confidence, latency_ms, tokens_in, tokens_out,
              overridden_by, created_at
       FROM audit_log
       ${whereSql}
       ORDER BY created_at DESC, audit_id DESC
       LIMIT 120`,
      params
    ),
    pool.query(
      `SELECT override_id, target_type, target_id, field_name, old_value, new_value,
              reason_code, note, actor, locked, created_at
       FROM human_overrides
       ORDER BY created_at DESC, override_id DESC
       LIMIT 100`
    ),
    pool.query(
      `SELECT m.mention_id, m.doc_id, d.title AS doc_title,
              LEFT(d.content_text, 220) AS doc_excerpt,
              m.raw_mention, m.candidate_entity_ids, m.resolved_entity_id,
              ent.canonical_name AS resolved_entity_name,
              m.status, m.resolved_by, m.resolved_at,
              (SELECT c.event_id FROM claims c WHERE c.doc_id = m.doc_id AND c.event_id IS NOT NULL LIMIT 1) AS event_id
       FROM entity_mentions m
       JOIN raw_docs d ON d.doc_id = m.doc_id
       LEFT JOIN entities ent ON ent.entity_id = m.resolved_entity_id
       ORDER BY CASE m.status WHEN 'unresolved' THEN 0 ELSE 1 END, m.mention_id ASC`
    ),
    pool.query(
      `SELECT action, actor,
              COUNT(*)::int AS call_count,
              COALESCE(SUM(tokens_in), 0)::bigint AS total_tokens_in,
              COALESCE(SUM(tokens_out), 0)::bigint AS total_tokens_out,
              COALESCE(AVG(latency_ms), 0)::int AS avg_latency_ms
       FROM audit_log
       GROUP BY action, actor
       ORDER BY call_count DESC`
    ),
    pool.query(`SELECT claim_id, event_id FROM claims WHERE event_id IS NOT NULL`),
  ]);

  const claimToEvent = new Map<string, string>();
  for (const r of claimEvtRes.rows) {
    claimToEvent.set(String(r.claim_id), String(r.event_id));
  }

  const overrides: HumanOverrideItem[] = overridesRes.rows.map((r: Record<string, unknown>) => ({
    override_id: Number(r.override_id),
    target_type: r.target_type as HumanOverrideItem["target_type"],
    target_id: String(r.target_id),
    field_name: String(r.field_name),
    old_value: r.old_value ? String(r.old_value) : null,
    new_value: String(r.new_value),
    reason_code: String(r.reason_code),
    note: r.note ? String(r.note) : null,
    actor: String(r.actor),
    locked: Boolean(r.locked),
    created_at: new Date(String(r.created_at)).toISOString(),
  }));

  const overrideById = new Map<number, HumanOverrideItem>();
  const overrideByTarget = new Map<string, HumanOverrideItem>();
  const reasonBreakdown: Record<string, number> = {};
  for (const ov of overrides) {
    overrideById.set(ov.override_id, ov);
    overrideByTarget.set(`${ov.target_type}:${ov.target_id}`, ov);
    reasonBreakdown[ov.reason_code] = (reasonBreakdown[ov.reason_code] || 0) + 1;
  }

  const logs: AuditLogRow[] = logsRes.rows.map((r: Record<string, unknown>) => {
    const tt = String(r.target_type);
    const tid = String(r.target_id);
    const ob = r.overridden_by ? Number(r.overridden_by) : null;
    const matchedOverride =
      (ob ? overrideById.get(ob) : null) ||
      overrideByTarget.get(`${tt}:${tid}`) ||
      null;
    let linkedEventId: string | null = null;
    if (tt === "event") {
      linkedEventId = tid;
    } else if (tt === "claim") {
      linkedEventId = claimToEvent.get(tid) || null;
    }
    return {
      audit_id: Number(r.audit_id),
      run_id: r.run_id ? String(r.run_id) : null,
      actor: String(r.actor),
      action: String(r.action),
      target_type: tt,
      target_id: tid,
      prompt_id: r.prompt_id ? String(r.prompt_id) : null,
      prompt_version: r.prompt_version ? String(r.prompt_version) : null,
      model: r.model ? String(r.model) : null,
      input_excerpt: r.input_excerpt ? String(r.input_excerpt) : null,
      output_json: r.output_json,
      confidence: r.confidence !== null && r.confidence !== undefined ? Number(r.confidence) : null,
      latency_ms: r.latency_ms !== null && r.latency_ms !== undefined ? Number(r.latency_ms) : null,
      tokens_in: r.tokens_in !== null && r.tokens_in !== undefined ? Number(r.tokens_in) : null,
      tokens_out: r.tokens_out !== null && r.tokens_out !== undefined ? Number(r.tokens_out) : null,
      overridden_by: ob,
      created_at: new Date(String(r.created_at)).toISOString(),
      matched_override: matchedOverride,
      linked_event_id: linkedEventId,
    };
  });

  const mentions: EntityMentionItem[] = mentionsRes.rows.map((r: Record<string, unknown>) => ({
    mention_id: Number(r.mention_id),
    doc_id: String(r.doc_id),
    doc_title: String(r.doc_title),
    doc_excerpt: r.doc_excerpt ? String(r.doc_excerpt) : "",
    raw_mention: String(r.raw_mention),
    candidate_entity_ids: Array.isArray(r.candidate_entity_ids)
      ? r.candidate_entity_ids.map(String)
      : [],
    resolved_entity_id: r.resolved_entity_id ? String(r.resolved_entity_id) : null,
    resolved_entity_name: r.resolved_entity_name ? String(r.resolved_entity_name) : null,
    status: r.status as EntityMentionItem["status"],
    resolved_by: r.resolved_by ? String(r.resolved_by) : null,
    resolved_at: r.resolved_at ? new Date(String(r.resolved_at)).toISOString() : null,
    event_id: r.event_id ? String(r.event_id) : null,
  }));

  const costSummary = costRes.rows.map((r: Record<string, unknown>) => ({
    action: String(r.action),
    actor: String(r.actor),
    call_count: Number(r.call_count),
    total_tokens_in: Number(r.total_tokens_in),
    total_tokens_out: Number(r.total_tokens_out),
    avg_latency_ms: Number(r.avg_latency_ms),
  }));

  return {
    logs,
    overrides,
    mentions,
    costSummary,
    reasonBreakdown,
  };
  });
}

const globalWarmup = globalThis as unknown as {
  __eventLedgerWarmupState?: {
    running: Promise<void> | null;
    completedAt: number;
  };
};

export async function warmupCoreReadCache(
  opts: { waitAllDetails?: boolean } = {}
): Promise<void> {
  const state = (globalWarmup.__eventLedgerWarmupState ??= {
    running: null,
    completedAt: 0,
  });

  // 20 分钟内已完成全量预热时直接跳过，避免重复预热风暴
  if (Date.now() - state.completedAt < 1_200_000) {
    return;
  }

  if (state.running) {
    if (opts.waitAllDetails) {
      await state.running;
    }
    return;
  }

  let phase1Done!: () => void;
  const phase1Promise = new Promise<void>((res) => {
    phase1Done = res;
  });

  state.running = (async () => {
    try {
      const [, , , noticesRes] = await Promise.allSettled([
        getHealthSummary(),
        listCuratedEvents(),
        listWatchlist(),
        listNotices(false),
        getEvalDashboardData(),
        getAuditDashboardData({}),
      ]);
      phase1Done();

      const noticeEventIds =
        noticesRes.status === "fulfilled"
          ? noticesRes.value.notices.slice(0, 12).map((n) => n.event_id)
          : [];
      const targetIds = Array.from(
        new Set([...CURATED_EVENT_IDS, ...noticeEventIds])
      );

      for (let i = 0; i < targetIds.length; i += 4) {
        const batch = targetIds.slice(i, i + 4);
        await Promise.allSettled(batch.map((eid) => getEventDetail(eid)));
      }
      state.completedAt = Date.now();
    } finally {
      phase1Done();
      state.running = null;
    }
  })();

  if (opts.waitAllDetails) {
    await state.running;
  } else {
    await phase1Promise;
  }
}
