export interface RunRecord {
  run_id: string;
  available: boolean;
  error: string | null;
  case_id: string | null;
  comparison_id: string | null;
  algorithm_id: "structured-simhash" | "local-reuse" | "hybrid-table-prose" | null;
  preprocessing_profile?: "none" | "govdoc-v1" | null;
  prepared_bundle_id?: string | null;
  result_schema: number | null;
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
  comparison_runs: RunRecord[];
  manifest: {
    schema_version: number;
    case_id: string;
    comparison_id: string | null;
    status: string;
    started_at: string;
    elapsed_seconds: number;
    peak_rss_bytes: number;
    counts: Record<string, number>;
    sizes: Record<string, number>;
    config: {
      algorithm: Record<string, number | Record<string, number>>;
      limits: Record<string, number>;
    };
    algorithm: {
      id: string;
      version: string | null;
      result_schema: number | null;
    };
    preprocessing?: {
      profile_id: "none" | "govdoc-v1";
      bundle_id: string | null;
    };
    git: { commit: string | null; dirty: boolean | null };
  };
  database_counts: Record<string, number>;
  documents: Array<{ document_id: string; ordinal: number }>;
  document_labels: Record<string, string>;
}

export type Category = "exact" | "similar";
export type SortKey =
  | "default"
  | "length_asc"
  | "length_desc"
  | "distance_asc"
  | "distance_desc";

export type SegmentSortKey =
  | "source"
  | "length_asc"
  | "length_desc"
  | "distance_asc"
  | "distance_desc";

export interface SegmentSummary {
  segment_id: string;
  category: Category;
  unit_kind: "prose" | "table_row" | "mixed";
  unit_count: number;
  track_count: number;
  location_count: number;
  left_preview: string;
  right_preview: string;
  left_char_length: number;
  right_char_length: number;
  char_length: number;
  worst_primary_value: number | null;
  primary_metric: string | null;
}

export interface GroupSummary {
  group_id: string;
  item_kind?: "structured_unit" | "aligned_region";
  text_preview?: string;
  representative_preview?: string;
  char_length: number;
  document_count: number;
  occurrence_count: number;
  member_count?: number;
  max_distance?: number;
  max_primary_value?: number;
  primary_metric?: string;
  score_direction?: "lower" | "higher";
}

export interface SourceSpan {
  source_block_id?: string;
  start?: number;
  end?: number;
  coordinate_space?: "prepared";
  prepared_start?: number;
  prepared_end?: number;
  original_spans?: Array<{ start: number; end: number }>;
}

export interface Occurrence {
  occurrence_id: number;
  block_id: string | null;
  document_id: string;
  block_index: number;
  canonical_string_id?: number;
  source_block_id?: string | null;
  source_block_index?: number;
  source_unit_index?: number;
  unit_kind?: "prose" | "table_row" | "aligned_region";
  block_kind?: string;
  source_spans: SourceSpan[];
}

interface EvidenceBase {
  edge_id?: number;
  left_item_id?: number;
  right_item_id?: number;
  left_string_id: number;
  right_string_id: number;
  metric: string;
  metric_label?: string;
  distance: number;
  threshold: number;
  verifier?: string;
  primary_metric?: string;
  primary_value?: number;
  score_direction?: "lower" | "higher";
  metrics?: Record<string, number>;
}

export interface ScoreEvidence extends EvidenceBase {
  evidence_type: "score_evidence";
  alignment_ops?: never;
}

export interface AlignmentEvidence extends EvidenceBase {
  evidence_type: "alignment_evidence";
  alignment_ops: AlignmentOp[];
}

export type Evidence = ScoreEvidence | AlignmentEvidence;

export interface AlignmentOp {
  op: "equal" | "replace" | "insert" | "delete";
  left_start: number;
  left_end: number;
  right_start: number;
  right_end: number;
}

export interface ExactDetail {
  category: "exact";
  group_id: string;
  item_kind?: "structured_unit" | "aligned_region";
  canonical_string_id: number;
  text: string;
  char_length: number;
  occurrences: Occurrence[];
}

export interface SimilarMember {
  item_id?: number;
  item_kind?: "structured_unit" | "aligned_region";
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
  target_block_indexes?: number[];
  radius: number;
  blocks: ContextBlock[];
}

export interface SegmentUnit {
  group_id: string;
  left_item_id: number;
  right_item_id: number;
  left_text: string;
  right_text: string;
  left_char_length: number;
  right_char_length: number;
  edge_id: number | null;
  verifier: string | null;
  primary_metric: string | null;
  primary_value: number | null;
  threshold: number | null;
  score_direction: "lower" | "higher" | null;
}

export interface SegmentLocationUnit {
  left_occurrence: Occurrence;
  right_occurrence: Occurrence;
}

export interface SegmentLocation {
  location_ordinal: number;
  units: SegmentLocationUnit[];
}

export interface SegmentTrackSummary {
  track_id: string;
  unit_count: number;
  location_count: number;
  left_preview: string;
  right_preview: string;
  left_char_length: number;
  right_char_length: number;
  char_length: number;
  worst_primary_value: number | null;
  primary_metric: string | null;
}

export interface SegmentTrackDetail extends SegmentTrackSummary {
  units: SegmentUnit[];
  locations: Page<SegmentLocation>;
}

export interface SegmentDetail {
  segment_id: string;
  category: Category;
  unit_kind: "prose" | "table_row" | "mixed";
  left_document_id: string;
  right_document_id: string;
  unit_count: number;
  track_count: number;
  location_count: number;
  left_char_length: number;
  right_char_length: number;
  char_length: number;
  worst_primary_value: number | null;
  primary_metric: string | null;
  tracks: SegmentTrackSummary[];
  active_track: SegmentTrackDetail;
}
