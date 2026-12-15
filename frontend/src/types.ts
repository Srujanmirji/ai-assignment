export type CheckStatus = "pass" | "partial" | "fail" | "unavailable";

export interface Finding {
  id: string;
  label: string;
  category: string;
  points: number;
  max_points: number;
  status: CheckStatus;
  evidence: string;
  recommendation: string;
}

export interface Category {
  id: string;
  label: string;
  cap: number;
  earned: number;
  available: number;
  unavailable: number;
  status: CheckStatus;
}

export interface RedirectHop {
  url: string;
  status: number;
  location: string | null;
  note: string;
}

export interface CrawledPage {
  url: string;
  kind: string;
  status: number;
  title: string;
  chars: number;
  error: string | null;
  discovered_via: string;
  /** Loaded and actually about its kind; only relevant pages earn points. */
  relevant: boolean;
}

/** A ceiling that lowered the score below what the points alone give. */
export interface ScoreCap {
  limit: number;
  reason: string;
}

export interface ReputationEntry {
  available: boolean;
  summary: string;
  evidence: string;
  data: Record<string, unknown>;
}

export interface TlsInfo {
  ok: boolean;
  error: string;
  issuer: string;
  days_left: number | null;
  version: string;
  cipher: string;
  ip: string;
}

export interface ContactInfo {
  emails: string[];
  phones: string[];
  addresses: string[];
}

export interface ReportMeta {
  tls?: TlsInfo;
  contact?: ContactInfo;
  trackers?: string[];
  reputation?: Record<string, ReputationEntry>;
  home?: { status: number; error: string | null; resolved_ip: string; content_type: string };
  caps?: ScoreCap[];
}

export interface Report {
  url: string;
  final_url: string;
  host: string;
  domain: string;
  score: number;
  grade: string;
  reachable: boolean;
  confidence: string;
  findings: Finding[];
  categories: Category[];
  issues: { id: string; label: string; severity: string; evidence: string }[];
  /** Lowest first: the first entry is the cap that set the score. */
  caps: ScoreCap[];
  redirects: RedirectHop[];
  pages: CrawledPage[];
  meta: ReportMeta;
  scanned_at: string;
  duration_ms: number;
  evidence_count: number;
  verified_count: number;
}

/** A scanned site plus the chat session already holding its report. */
export interface ScannedSite { report: Report; session: string }

export interface LinkResult {
  url: string;
  ok: boolean;
  error?: string;
  kind?: string;
  report?: Report;
  session?: string;
}

export interface Comparison {
  winner: "a" | "b" | "tie";
  summary: string;
  categories: { id: string; label: string; edge: "a" | "b" | "tie";
    a: { earned: number; available: number }; b: { earned: number; available: number } }[];
  differences: { id: string; label: string; category: string; max_points: number;
    a: { status: CheckStatus; points: number }; b: { status: CheckStatus; points: number } }[];
}

export interface CompareResult { a: ScannedSite; b: ScannedSite; comparison: Comparison }

export interface ChatReply {
  reply: string;
  intent: string;
  report?: Report | null;
  /** "ai" when the Groq analyst wrote the reply, "rules" for the built-in narrator. */
  source?: "ai" | "rules";
  /** Why a built-in answer was used when an AI answer was expected (usage limit). */
  notice?: string | null;
  /** Results of checking every link in a pasted message. */
  links?: LinkResult[] | null;
  compare?: CompareResult | null;
  /** Path of a freshly made shareable report, such as /r/abc123. */
  share_path?: string | null;
}
