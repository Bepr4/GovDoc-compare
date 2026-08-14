export interface RunRecord {
  run_id: string;
  available: boolean;
  error: string | null;
  case_id: string | null;
  started_at: string | null;
  document_count: number | null;
  exact_group_count: number | null;
  similar_group_count: number | null;
  elapsed_seconds: number | null;
  result_bytes: number | null;
  git_commit: string | null;
  git_dirty: boolean | null;
  run_date: string | null;
  case_sequence: string | null;
  version: number | null;
  series: string | null;
  repeat: number | null;
}

export interface Page<T> {
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
  items: T[];
}

export interface Overview {
  run: RunRecord;
  manifest: {
    case_id: string;
    status: string;
    started_at: string;
    elapsed_seconds: number;
    peak_rss_bytes: number;
    counts: Record<string, number>;
    sizes: Record<string, number>;
    config: {
      hamming_threshold?: number;
      min_match_chars?: number;
      min_similar_chars?: number;
    };
    algorithms: Record<string, string | number>;
    git: { commit: string | null; dirty: boolean | null };
  };
  database_counts: Record<string, number>;
  document_labels: Record<string, string>;
}

export type Category = "exact" | "similar";
export type SortKey =
  | "default"
  | "length_asc"
  | "length_desc"
  | "distance_asc"
  | "distance_desc";

export interface GroupSummary {
  group_id: string;
  text_preview?: string;
  representative_preview?: string;
  char_length: number;
  document_count: number;
  occurrence_count: number;
  member_count?: number;
  max_distance?: number;
}

export interface SourceSpan {
  start: number;
  end: number;
}

export interface Occurrence {
  occurrence_id: number;
  block_id: string;
  document_id: string;
  block_index: number;
  canonical_string_id?: number;
  source_block_id?: string;
  source_block_index?: number;
  source_unit_index?: number;
  unit_kind?: "prose" | "table_row";
  block_kind?: string;
  source_spans: SourceSpan[];
}

export interface Evidence {
  left_string_id: number;
  right_string_id: number;
  metric: string;
  distance: number;
  threshold: number;
}

export interface ExactDetail {
  category: "exact";
  group_id: string;
  canonical_string_id: number;
  text: string;
  char_length: number;
  occurrences: Occurrence[];
}

export interface SimilarMember {
  canonical_string_id: number;
  text: string;
  char_length: number;
  is_representative: boolean;
  evidence: Evidence | null;
  occurrences: Occurrence[];
}

export interface SimilarDetail {
  category: "similar";
  group_id: string;
  representative_string_id: number;
  representative_text: string;
  char_length: number;
  members: SimilarMember[];
}

export type GroupDetail = ExactDetail | SimilarDetail;

export interface ContextBlock {
  occurrence_id?: number;
  block_id?: string;
  source_block_id?: string;
  document_id: string;
  block_index: number;
  block_kind?: string;
  source_spans: SourceSpan[];
  char_length: number;
  text: string;
  is_target: boolean;
  truncated: boolean;
}

export interface ContextResult {
  document_id: string;
  target_block_index: number;
  radius: number;
  blocks: ContextBlock[];
}
