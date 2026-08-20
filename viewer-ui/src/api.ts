import type {
  Category,
  ContextResult,
  GroupDetail,
  GroupSummary,
  Overview,
  Page,
  RunRecord,
  SegmentDetail,
  SegmentSortKey,
  SegmentSummary,
  SortKey,
} from "./types";

async function request<T>(path: string): Promise<T> {
  const response = await fetch(path, {
    method: "GET",
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { error?: string } | null;
    throw new Error(body?.error ?? `读取失败（${response.status}）`);
  }
  return response.json() as Promise<T>;
}

export async function getRuns(): Promise<Page<RunRecord>> {
  const first = await request<Page<RunRecord>>("/api/runs?page=1&page_size=100");
  const items = [...first.items];
  let current = first;
  while (current.has_more) {
    current = await request<Page<RunRecord>>(
      `/api/runs?page=${current.page + 1}&page_size=100`,
    );
    items.push(...current.items);
  }
  return { ...first, items, has_more: false };
}

export function getOverview(runId: string): Promise<Overview> {
  return request(`/api/runs/${encodeURIComponent(runId)}`);
}

export interface GroupQuery {
  category: Category;
  page: number;
  pageSize: 20 | 50 | 100;
  minLength: number;
  minDocuments: number;
  sort: SortKey;
}

export function getGroups(runId: string, query: GroupQuery): Promise<Page<GroupSummary>> {
  const params = new URLSearchParams({
    category: query.category,
    page: String(query.page),
    page_size: String(query.pageSize),
    min_length: String(query.minLength),
    min_documents: String(query.minDocuments),
    sort: query.sort,
  });
  return request(`/api/runs/${encodeURIComponent(runId)}/groups?${params.toString()}`);
}

export function getGroupDetail(
  runId: string,
  category: Category,
  groupId: string,
): Promise<GroupDetail> {
  return request(
    `/api/runs/${encodeURIComponent(runId)}/groups/${category}/${encodeURIComponent(groupId)}`,
  );
}

export interface SegmentQuery {
  category: Category;
  leftDocumentId: string;
  rightDocumentId: string;
  page: number;
  pageSize: 20 | 50 | 100;
  minLength: number;
  sort: SegmentSortKey;
}

export function getSegments(
  runId: string,
  query: SegmentQuery,
): Promise<Page<SegmentSummary>> {
  const params = new URLSearchParams({
    category: query.category,
    left_document_id: query.leftDocumentId,
    right_document_id: query.rightDocumentId,
    page: String(query.page),
    page_size: String(query.pageSize),
    min_length: String(query.minLength),
    sort: query.sort,
  });
  return request(`/api/runs/${encodeURIComponent(runId)}/segments?${params.toString()}`);
}

export function getSegmentDetail(
  runId: string,
  category: Category,
  segmentId: string,
  leftDocumentId: string,
  rightDocumentId: string,
  locationPage: number,
  trackId?: string,
): Promise<SegmentDetail> {
  const params = new URLSearchParams({
    left_document_id: leftDocumentId,
    right_document_id: rightDocumentId,
    location_page: String(locationPage),
    location_page_size: "20",
  });
  if (trackId !== undefined) params.set("track_id", trackId);
  return request(
    `/api/runs/${encodeURIComponent(runId)}/segments/${category}/${encodeURIComponent(segmentId)}?${params.toString()}`,
  );
}

export function getContext(
  runId: string,
  documentId: string,
  blockIndex: number,
  occurrenceId?: number,
  expandedBlock?: number,
): Promise<ContextResult> {
  const params = new URLSearchParams({
    document_id: documentId,
    block_index: String(blockIndex),
    radius: "2",
  });
  if (occurrenceId !== undefined) params.set("occurrence_id", String(occurrenceId));
  if (expandedBlock !== undefined) params.set("expanded_block", String(expandedBlock));
  return request(`/api/runs/${encodeURIComponent(runId)}/context?${params.toString()}`);
}
