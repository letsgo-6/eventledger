import demo from "../../../data/demo/curated_events.json";

export const DEMO_REVIEW_CASES = demo.review_cases;

export const IS_SYNTHETIC_DEMO = process.env.NEXT_PUBLIC_EVENTLEDGER_SYNTHETIC_DEMO === "true";

export const ARCHIVE_STATS = {
  rawDocs: 401,
  events: 313,
  claims: 849,
  eventVersions: 326,
  notices: 53,
  auditLog: 308,
} as const;

const PRIVATE_CURATED_EVENT_IDS: readonly string[] = [
  "evt_002281_sz_rumor_clarify_01",
  "evt_300476_sz_rumor_clarify_01",
  "evt_000887_sz_rumor_clarify_01",
  "evt_300209_sz_rumor_clarify_02",
  "evt_603019_sh_contract_framework_01",
  "evt_300308_sz_earnings_01",
  "evt_000887_sz_earnings_01",
  "evt_000887_sz_rumor_clarify_02",
  "evt_000887_sz_capital_op_01",
  "evt_300209_sz_rumor_clarify_03",
  "evt_300620_sz_capital_op_02",
  "evt_300308_sz_general_01",
  "evt_000887_sz_contract_framework_01",
  "evt_300620_sz_contract_framework_01",
  "evt_300209_sz_correction_01",
  "evt_300209_sz_contract_framework_01",
  "evt_002792_sz_earnings_01",
  "evt_300209_sz_rumor_clarify_01",
  "evt_603083_sh_earnings_01",
  "evt_300394_sz_contract_framework_07",
];

export interface AgentProjectOption {
  id: string;
  label: string;
  description: string;
  thscode?: string;
}

const PRIVATE_AGENT_PROJECTS: AgentProjectOption[] = [
  {
    id: "all",
    label: "全部核心档案 (20)",
    description: "覆盖 6 类状态、E1-E5 证据等级与全部多版本演化事件",
  },
  {
    id: "rumor_dispute",
    label: "传闻澄清与争议追踪",
    description: "聚焦谣言辟谣、官方澄清与存在开放冲突的事件",
  },
  {
    id: "earnings_contract",
    label: "业绩、订单与资本运作",
    description: "AI 算力链、光模块、合作框架及回购公告核验",
  },
  {
    id: "002281.SZ",
    label: "光迅科技 (002281.SZ)",
    description: "传闻澄清与版本演化典型标的",
    thscode: "002281.SZ",
  },
  {
    id: "300308.SZ",
    label: "中际旭创 (300308.SZ)",
    description: "光模块龙头业绩与回购核心档案",
    thscode: "300308.SZ",
  },
  {
    id: "603019.SH",
    label: "中科曙光 (603019.SH)",
    description: "液冷/算力合作框架三版本演化与消歧测试标的",
    thscode: "603019.SH",
  },
  {
    id: "300209.SZ",
    label: "行云科技 (300209.SZ)",
    description: "算力传闻否认与更正公告样本",
    thscode: "300209.SZ",
  },
];

export const CURATED_EVENT_IDS = IS_SYNTHETIC_DEMO ? demo.curated_event_ids : PRIVATE_CURATED_EVENT_IDS;
export const AGENT_PROJECTS = IS_SYNTHETIC_DEMO ? demo.projects : PRIVATE_AGENT_PROJECTS;
