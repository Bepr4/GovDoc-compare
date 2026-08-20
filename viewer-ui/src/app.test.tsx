import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./app";

const run = {
  run_id: "sample-run",
  available: true,
  error: null,
  case_id: "synthetic-viewer",
  comparison_id: "cmp-synthetic-viewer",
  algorithm_id: "structured-simhash",
  result_schema: 4,
  started_at: "2026-08-13T10:00:00+00:00",
  document_count: 2,
  exact_group_count: 1,
  similar_group_count: 1,
  elapsed_seconds: 1.25,
  result_bytes: 4096,
  git_commit: "a".repeat(40),
  git_dirty: false,
  run_date: "2026-08-13",
  case_sequence: "001",
  version: 4,
  series: "full",
  repeat: 1,
};

function json(value: unknown): Promise<Response> {
  return Promise.resolve(new Response(JSON.stringify(value), { status: 200 }));
}

function overviewPayload(overrides: Record<string, unknown> = {}) {
  return {
    run,
    comparison_runs: [run],
    manifest: {
      schema_version: 2,
      case_id: run.case_id,
      comparison_id: run.comparison_id,
      status: "completed",
      started_at: run.started_at,
      elapsed_seconds: 1.25,
      peak_rss_bytes: 1024,
      counts: { candidate_pairs: 1 },
      sizes: { result_bytes: 4096 },
      config: {
        algorithm: { hamming_threshold: 10, min_match_chars: 8 },
        limits: { timeout_seconds: 300 },
      },
      algorithm: {
        id: "structured-simhash",
        version: "structured-simhash-v1",
        result_schema: 4,
      },
      git: { commit: run.git_commit, dirty: false },
    },
    database_counts: {
      documents: 2,
      occurrences: 4,
      exact_groups: 1,
      similar_groups: 1,
      evidence_edges: 1,
    },
    documents: [
      { document_id: "d0001", ordinal: 0 },
      { document_id: "d0002", ordinal: 1 },
    ],
    document_labels: {
      d0001: "真实文档甲.md",
      d0002: "真实文档乙.md",
    },
    ...overrides,
  };
}

describe("result viewer", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/runs?page=1&page_size=100") {
          return json({ page: 1, page_size: 100, total: 1, has_more: false, items: [run] });
        }
        if (url === "/api/runs/sample-run") {
          return json(overviewPayload());
        }
        if (url.includes("/segments?") && url.includes("category=exact")) {
          return json({
            category: "exact",
            left_document_id: "d0001",
            right_document_id: "d0002",
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              segment_id: "exact-segment-1",
              category: "exact",
              unit_kind: "prose",
              unit_count: 2,
              track_count: 1,
              location_count: 1,
              left_preview: "共同条款第一行\n共同条款第二行",
              right_preview: "共同条款第一行\n共同条款第二行",
              left_char_length: 14,
              right_char_length: 14,
              char_length: 14,
              worst_primary_value: null,
              primary_metric: null,
            }],
          });
        }
        if (url.includes("/segments?") && url.includes("category=similar")) {
          return json({
            category: "similar",
            left_document_id: "d0001",
            right_document_id: "d0002",
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              segment_id: "similar-segment-1",
              category: "similar",
              unit_kind: "table_row",
              unit_count: 2,
              track_count: 2,
              location_count: 2,
              left_preview: "近似表格第一行甲\n近似表格第二行甲",
              right_preview: "近似表格第一行乙\n近似表格第二行乙",
              left_char_length: 16,
              right_char_length: 16,
              char_length: 16,
              worst_primary_value: 8,
              primary_metric: "simhash_hamming",
            }],
          });
        }
        if (url.includes("/segments/exact/exact-segment-1?")) {
          const occurrence = (document_id: string, occurrence_id: number, block_index: number) => ({
            occurrence_id,
            item_id: block_index + 1,
            block_id: `${document_id}-b${block_index}`,
            document_id,
            block_index,
            source_block_id: `${document_id}-source-${block_index}`,
            source_block_index: block_index,
            source_unit_index: 0,
            unit_kind: "prose",
            source_spans: [{ source_block_id: `${document_id}-source-${block_index}`, start: 0, end: 7 }],
          });
          const units = [
            { group_id: "exact-000001", left_item_id: 1, right_item_id: 1, left_text: "共同条款第一行", right_text: "共同条款第一行", left_char_length: 7, right_char_length: 7, edge_id: null, verifier: null, primary_metric: null, primary_value: null, threshold: null, score_direction: null },
            { group_id: "exact-000002", left_item_id: 2, right_item_id: 2, left_text: "共同条款第二行", right_text: "共同条款第二行", left_char_length: 7, right_char_length: 7, edge_id: null, verifier: null, primary_metric: null, primary_value: null, threshold: null, score_direction: null },
          ];
          const locations = {
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              location_ordinal: 1,
              units: [
                { left_occurrence: occurrence("d0001", 1, 0), right_occurrence: occurrence("d0002", 2, 0) },
                { left_occurrence: occurrence("d0001", 3, 1), right_occurrence: occurrence("d0002", 4, 1) },
              ],
            }],
          };
          const track = {
            track_id: "exact-track-1",
            unit_count: 2,
            location_count: 1,
            left_preview: "共同条款第一行\n共同条款第二行",
            right_preview: "共同条款第一行\n共同条款第二行",
            left_char_length: 14,
            right_char_length: 14,
            char_length: 14,
            worst_primary_value: null,
            primary_metric: null,
          };
          return json({
            segment_id: "exact-segment-1",
            category: "exact",
            unit_kind: "prose",
            left_document_id: "d0001",
            right_document_id: "d0002",
            unit_count: 2,
            track_count: 1,
            location_count: 1,
            left_char_length: 14,
            right_char_length: 14,
            char_length: 14,
            worst_primary_value: null,
            primary_metric: null,
            tracks: [track],
            active_track: { ...track, units, locations },
          });
        }
        if (url.includes("/segments/similar/similar-segment-1?")) {
          const occurrence = (document_id: string, occurrence_id: number, source_unit_index: number) => ({
            occurrence_id,
            item_id: occurrence_id,
            block_id: `${document_id}-m${source_unit_index}`,
            document_id,
            block_index: source_unit_index,
            source_block_id: `${document_id}-table`,
            source_block_index: 4,
            source_unit_index,
            unit_kind: "table_row",
            source_spans: [{ source_block_id: `${document_id}-table`, start: source_unit_index * 10, end: source_unit_index * 10 + 8 }],
          });
          const firstUnits = [
            { group_id: "similar-000001", left_item_id: 10, right_item_id: 11, left_text: "近似表格第一行甲", right_text: "近似表格第一行乙", left_char_length: 8, right_char_length: 8, edge_id: 1, verifier: "simhash-v1", primary_metric: "simhash_hamming", primary_value: 2, threshold: 10, score_direction: "lower" },
            { group_id: "similar-000002", left_item_id: 12, right_item_id: 13, left_text: "近似表格第二行甲", right_text: "近似表格第二行乙", left_char_length: 8, right_char_length: 8, edge_id: 2, verifier: "simhash-v1", primary_metric: "simhash_hamming", primary_value: 8, threshold: 10, score_direction: "lower" },
          ];
          const secondUnits = [
            { ...firstUnits[0], right_item_id: 21, right_text: "近似表格第一行丙", edge_id: 3, primary_value: 3 },
            { ...firstUnits[1], right_item_id: 23, right_text: "近似表格第二行丙", edge_id: 4, primary_value: 4 },
          ];
          const firstTrack = {
            track_id: "similar-track-1",
            unit_count: 2,
            location_count: 1,
            left_preview: "近似表格第一行甲\n近似表格第二行甲",
            right_preview: "近似表格第一行乙\n近似表格第二行乙",
            left_char_length: 16,
            right_char_length: 16,
            char_length: 16,
            worst_primary_value: 8,
            primary_metric: "simhash_hamming",
          };
          const secondTrack = {
            ...firstTrack,
            track_id: "similar-track-2",
            right_preview: "近似表格第一行丙\n近似表格第二行丙",
            worst_primary_value: 4,
          };
          const useSecondTrack = url.includes("track_id=similar-track-2");
          const activeTrack = useSecondTrack ? secondTrack : firstTrack;
          const activeUnits = useSecondTrack ? secondUnits : firstUnits;
          const rightOccurrenceOffset = useSecondTrack ? 10 : 0;
          const locations = {
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              location_ordinal: 1,
              units: [
                { left_occurrence: occurrence("d0001", 10, 0), right_occurrence: occurrence("d0002", 11 + rightOccurrenceOffset, 0) },
                { left_occurrence: occurrence("d0001", 12, 1), right_occurrence: occurrence("d0002", 13 + rightOccurrenceOffset, 1) },
              ],
            }],
          };
          return json({
            segment_id: "similar-segment-1",
            category: "similar",
            unit_kind: "table_row",
            left_document_id: "d0001",
            right_document_id: "d0002",
            unit_count: 2,
            track_count: 2,
            location_count: 2,
            left_char_length: 16,
            right_char_length: 16,
            char_length: 16,
            worst_primary_value: 8,
            primary_metric: "simhash_hamming",
            tracks: [firstTrack, secondTrack],
            active_track: { ...activeTrack, units: activeUnits, locations },
          });
        }
        if (url.includes("/groups?") && url.includes("category=exact")) {
          return json({
            category: "exact",
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              group_id: "exact-000001",
              text_preview: "共同条款",
              char_length: 4,
              document_count: 2,
              occurrence_count: 2,
            }],
          });
        }
        if (url.includes("/groups?") && url.includes("category=similar")) {
          return json({
            category: "similar",
            page: 1,
            page_size: 20,
            total: 1,
            has_more: false,
            items: [{
              group_id: "similar-000001",
              representative_preview: "代表文本 alpha",
              char_length: 10,
              document_count: 2,
              occurrence_count: 2,
              member_count: 3,
              max_distance: 3,
            }],
          });
        }
        if (url.endsWith("/groups/exact/exact-000001")) {
          return json({
            category: "exact",
            group_id: "exact-000001",
            canonical_string_id: 1,
            text: "共同条款",
            char_length: 4,
            occurrences: [
              { occurrence_id: 1, block_id: "b1", document_id: "d0001", block_index: 0, source_spans: [{ start: 0, end: 4 }] },
              { occurrence_id: 2, block_id: "b2", document_id: "d0002", block_index: 0, source_spans: [{ start: 0, end: 4 }] },
            ],
          });
        }
        if (url.endsWith("/groups/similar/similar-000001")) {
          return json({
            category: "similar",
            group_id: "similar-000001",
            representative_string_id: 2,
            representative_text: "代表文本 alpha",
            char_length: 10,
            members: [
              {
                canonical_string_id: 2,
                text: "代表文本 alpha",
                char_length: 10,
                is_representative: true,
                evidence: null,
                occurrences: [{ occurrence_id: 3, block_id: "b3", document_id: "d0001", block_index: 2, canonical_string_id: 2, source_spans: [] }],
              },
              {
                canonical_string_id: 3,
                text: "成员文本 alfa",
                char_length: 9,
                is_representative: false,
                evidence: { left_string_id: 2, right_string_id: 3, metric: "simhash_hamming", distance: 2, threshold: 10 },
                occurrences: [{ occurrence_id: 4, block_id: "b4", document_id: "d0002", block_index: 1, canonical_string_id: 3, source_spans: [] }],
              },
              {
                canonical_string_id: 4,
                text: "另一成员 alpa",
                char_length: 9,
                is_representative: false,
                evidence: { left_string_id: 2, right_string_id: 4, metric: "simhash_hamming", distance: 3, threshold: 10 },
                occurrences: [{ occurrence_id: 5, block_id: "b5", document_id: "d0002", block_index: 2, canonical_string_id: 4, source_spans: [] }],
              },
            ],
          });
        }
        if (url.includes("/context?")) {
          const params = new URL(url, "http://localhost").searchParams;
          const documentId = params.get("document_id")!;
          const blockIndex = Number(params.get("block_index"));
          return json({
            document_id: documentId,
            target_block_index: blockIndex,
            radius: 2,
            blocks: [{
              occurrence_id: 10 + blockIndex,
              block_id: "context",
              document_id: documentId,
              block_index: blockIndex,
              char_length: 4,
              text: `${documentId} 的目标上下文`,
              is_target: true,
              truncated: false,
              source_spans: [],
            }],
          });
        }
        return Promise.resolve(new Response(JSON.stringify({ error: "not found" }), { status: 404 }));
      }),
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("opens a SimHash run in merged exact segment view", async () => {
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("heading", { name: "synthetic-viewer" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: /查看这个结果/ }));

    await waitFor(() => expect(fetch).toHaveBeenCalledWith(
      "/api/runs/sample-run",
      expect.any(Object),
    ));
    expect(await screen.findByRole("heading", { name: "exact-segment-1" })).toBeVisible();
    expect(screen.getAllByText(/Exact 片段/)).toHaveLength(2);
    expect(screen.getAllByText("共同条款第一行")).toHaveLength(2);
    expect(screen.getAllByText("共同条款第二行")).toHaveLength(2);
    expect(await screen.findByText("d0001 的目标上下文")).toBeVisible();
    expect(await screen.findByText("d0002 的目标上下文")).toBeVisible();
  });

  it("shows adjacent Similar rows in one frame with per-row distances", async () => {
    const user = userEvent.setup();
    window.history.replaceState(
      {},
      "",
      "/runs/sample-run/similar?view=segments&left_document_id=d0001&right_document_id=d0002",
    );
    render(<App />);

    expect(await screen.findByRole("heading", { name: "similar-segment-1" })).toBeVisible();
    expect(screen.getByText("近似表格第一行甲")).toBeVisible();
    expect(screen.getByText("近似表格第二行乙")).toBeVisible();
    expect(screen.getByText("最差单元距离 8")).toBeVisible();
    expect(screen.getByText("SimHash Hamming 2 / 10")).toBeVisible();
    expect(screen.getByText("SimHash Hamming 8 / 10")).toBeVisible();
    expect(screen.getByText("2 条证据轨道")).toBeVisible();
    await user.click(screen.getByRole("button", { name: /^证据 2 / }));
    expect(await screen.findByText("近似表格第一行丙")).toBeVisible();
    expect(screen.getByText("SimHash Hamming 4 / 10")).toBeVisible();
    await waitFor(() => expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("track_id=similar-track-2"),
      expect.any(Object),
    ));
    expect(screen.getByRole("button", { name: /Similar 片段 1/ })).toBeVisible();
  });

  it("switches to similar evidence and keeps filters in GET query", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/runs/sample-run/exact/exact-000001");
    render(<App />);

    await screen.findByText("规范化后相同文本");
    await user.clear(screen.getByLabelText("最小长度"));
    await user.type(screen.getByLabelText("最小长度"), "8");
    await user.click(screen.getByRole("button", { name: /Similar 1/ }));

    expect(await screen.findByText("SimHash Hamming")).toBeVisible();
    expect(screen.getByText("2 / 10")).toBeVisible();
    expect(screen.getByText("成员文本 alfa")).toBeVisible();
    expect(screen.getByText("代表 · 真实文档甲.md（d0001）")).toBeVisible();
    expect(screen.getByText("成员 · 真实文档乙.md（d0002）")).toBeVisible();
    expect(await screen.findByText("d0002 的目标上下文")).toBeVisible();
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("min_length=8"),
        expect.any(Object),
      );
    });
  });

  it("switches each similar member with its own evidence and occurrence", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/runs/sample-run/similar/similar-000001");
    render(<App />);

    expect(await screen.findByText("成员文本 alfa")).toBeVisible();
    expect(screen.getByText("1 / 2")).toBeVisible();
    expect(screen.getByText("2 / 10")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "下一个 →" }));

    expect(await screen.findByText("另一成员 alpa")).toBeVisible();
    expect(screen.getByText("2 / 2")).toBeVisible();
    expect(screen.getByText("3 / 10")).toBeVisible();
    expect(await screen.findByText("d0002 的目标上下文")).toBeVisible();
  });

  it("shows an empty filtered category", async () => {
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("/groups?")) {
        return json({
          category: "exact",
          page: 1,
          page_size: 20,
          total: 0,
          has_more: false,
          items: [],
        });
      }
      return baseFetch(input, init);
    });
    window.history.replaceState({}, "", "/runs/sample-run/exact");
    render(<App />);

    expect(await screen.findByText("当前筛选下没有匹配组。")).toBeVisible();
    expect(screen.getByText("从左侧选择一个匹配组。")).toBeVisible();
  });

  it("selects a run by date, case, version, and concrete run", async () => {
    const user = userEvent.setup();
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    const choices = [
      {
        ...run,
        run_id: "full-v4-20260813T113833Z-001-2-r1",
      },
      {
        ...run,
        run_id: "full-v4-20260813T113833Z-002-21-r1",
        case_id: "002-21",
        case_sequence: "002",
        document_count: 21,
      },
      {
        ...run,
        run_id: "final-v5-20260813T124946Z-002-21-r2",
        case_id: "002-21",
        case_sequence: "002",
        document_count: 21,
        version: 5,
        series: "final",
        repeat: 2,
        started_at: "2026-08-13T12:50:00+00:00",
      },
      {
        ...run,
        run_id: "full-v3-20260812T100000Z-001-2-r1",
        run_date: "2026-08-12",
        version: 3,
      },
    ];
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === "/api/runs?page=1&page_size=100") {
        return json({ page: 1, page_size: 100, total: choices.length, has_more: false, items: choices });
      }
      return baseFetch(input, init);
    });
    render(<App />);

    expect(await screen.findByRole("heading", { name: "选择要查看的结果" })).toBeVisible();
    expect(screen.getByRole("option", { name: "2026年8月13日" })).toBeVisible();
    await user.selectOptions(screen.getByLabelText("测试序号"), "002");
    await user.selectOptions(screen.getByLabelText("版本"), "v:5");

    expect(screen.getByRole("heading", { name: "002-21" })).toBeVisible();
    expect(screen.getByLabelText("具体运行")).toHaveValue(
      "final-v5-20260813T124946Z-002-21-r2",
    );
    await user.click(screen.getByRole("button", { name: /查看这个结果/ }));
    expect(window.location.pathname).toMatch(
      /^\/runs\/final-v5-20260813T124946Z-002-21-r2\/exact(?:\/|$)/,
    );
  });

  it("shows extracted table text and locates the original Markdown source block", async () => {
    const user = userEvent.setup();
    const rawTable = "<table><tr><td>项目名称</td><td>结算金额</td></tr></table>";
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/groups/exact/exact-000001")) {
        return json({
          category: "exact",
          group_id: "exact-000001",
          canonical_string_id: 1,
          text: "项目名称 结算金额",
          char_length: 9,
          occurrences: [{
            occurrence_id: 1,
            block_id: "b1",
            document_id: "d0001",
            block_index: 3,
            source_block_id: "sb1",
            source_block_index: 4,
            source_unit_index: 2,
            unit_kind: "table_row",
            block_kind: "html_table_recovered",
            source_spans: [{ start: 11, end: 15 }],
          }],
        });
      }
      if (url.includes("/context?")) {
        const params = new URL(url, "http://localhost").searchParams;
        if (params.get("document_id") === "d0001") {
          expect(params.get("block_index")).toBe("4");
          return json({
            document_id: "d0001",
            target_block_index: 4,
            radius: 2,
            blocks: [{
              source_block_id: "sb1",
              document_id: "d0001",
              block_index: 4,
              block_kind: "html_table_recovered",
              char_length: rawTable.length,
              text: rawTable,
              is_target: true,
              truncated: false,
              source_spans: [{ start: 0, end: rawTable.length }],
            }],
          });
        }
      }
      return baseFetch(input, init);
    });
    window.history.replaceState({}, "", "/runs/sample-run/exact/exact-000001");
    render(<App />);

    expect(await screen.findByText("用于匹配的表格行提取文本")).toBeVisible();
    expect(screen.getByText("项目名称 结算金额", { selector: ".document-text" })).toBeVisible();
    expect(screen.getByText("表格 · 修复后提取 · 已提取第 3 行用于匹配")).toBeVisible();
    const sourceSummary = await screen.findByText(
      "原始 Markdown · HTML 表格 · 修复后提取",
    );
    expect(screen.getByText(rawTable)).not.toBeVisible();
    await user.click(sourceSummary);
    expect(screen.getByText(rawTable)).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows an explicit API error", async () => {
    vi.mocked(fetch).mockImplementationOnce(() =>
      Promise.resolve(new Response(JSON.stringify({ error: "目录不可读" }), { status: 400 })),
    );
    render(<App />);

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("目录不可读")).toBeVisible();
  });

  it("renders normative local alignment operations without recalculating diff", async () => {
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/groups/similar/similar-000001")) {
        return json({
          category: "similar",
          group_id: "similar-000001",
          representative_string_id: 2,
          representative_text: "共同条款按时提交",
          char_length: 8,
          members: [
            {
              item_id: 2,
              canonical_string_id: 2,
              text: "共同条款按时提交",
              char_length: 8,
              is_representative: true,
              evidence: null,
              occurrences: [{ occurrence_id: 3, document_id: "d0001", block_index: 0, source_block_index: 0, source_spans: [] }],
            },
            {
              item_id: 3,
              canonical_string_id: 3,
              text: "共同条款及时提交",
              char_length: 8,
              is_representative: false,
              evidence: {
                left_item_id: 2,
                right_item_id: 3,
                left_string_id: 2,
                right_string_id: 3,
                metric: "edit_ratio",
                primary_metric: "edit_ratio",
                distance: 0.125,
                primary_value: 0.125,
                threshold: 0.25,
                score_direction: "lower",
                metrics: { aligned_chars: 8, edit_count: 1 },
                alignment_ops: [
                  { op: "equal", left_start: 0, left_end: 4, right_start: 0, right_end: 4 },
                  { op: "replace", left_start: 4, left_end: 5, right_start: 4, right_end: 5 },
                  { op: "equal", left_start: 5, left_end: 8, right_start: 5, right_end: 8 },
                ],
              },
              occurrences: [{ occurrence_id: 4, document_id: "d0002", block_index: 0, source_block_index: 0, source_spans: [] }],
            },
          ],
        });
      }
      return baseFetch(input, init);
    });
    window.history.replaceState({}, "", "/runs/sample-run/similar/similar-000001");
    render(<App />);

    expect(await screen.findByText(/^编辑比例/)).toBeVisible();
    expect(screen.getByText("按", { selector: ".alignment-replace" })).toBeVisible();
    expect(screen.getByText("及", { selector: ".alignment-replace" })).toBeVisible();
    expect(screen.getByText("0.125 ≤ 0.250")).toBeVisible();
  });

  it("switches only between server-verified sibling algorithm runs", async () => {
    const user = userEvent.setup();
    const localRun = {
      ...run,
      run_id: "local-reuse:local-v1-run",
      algorithm_id: "local-reuse",
    };
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === "/api/runs/sample-run") {
        return json(overviewPayload({ comparison_runs: [run, localRun] }));
      }
      return baseFetch(input, init);
    });
    window.history.replaceState({}, "", "/runs/sample-run/exact/exact-000001");
    render(<App />);

    await screen.findByLabelText("算法结果");
    await user.selectOptions(screen.getByLabelText("算法结果"), localRun.run_id);
    await waitFor(() => expect(decodeURIComponent(window.location.pathname)).toBe(
      "/runs/local-reuse:local-v1-run/exact/exact-000001",
    ));
  });

  it("labels table and prose groups inside a hybrid run", async () => {
    const baseFetch = vi.mocked(fetch).getMockImplementation()!;
    const hybridRun = {
      ...run,
      algorithm_id: "hybrid-table-prose",
      result_schema: 5,
    };
    vi.mocked(fetch).mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/runs/sample-run") {
        const payload = overviewPayload({
          run: hybridRun,
          comparison_runs: [hybridRun],
        });
        payload.manifest.config.algorithm = {
          table: { hamming_threshold: 10, min_match_chars: 8 },
          prose: { max_edit_ratio: 0.2, min_match_chars: 48 },
        } as never;
        payload.manifest.counts = {
          table_candidate_pairs: 12,
          prose_alignment_candidates: 34,
        } as never;
        return json(payload);
      }
      if (url.includes("/groups?") && url.includes("category=exact")) {
        return json({
          category: "exact",
          page: 1,
          page_size: 20,
          total: 1,
          has_more: false,
          items: [{
            group_id: "table-exact-000001",
            item_kind: "structured_unit",
            text_preview: "共同表格行",
            char_length: 5,
            document_count: 2,
            occurrence_count: 2,
          }],
        });
      }
      if (url.endsWith("/groups/exact/table-exact-000001")) {
        return json({
          category: "exact",
          group_id: "table-exact-000001",
          item_kind: "structured_unit",
          canonical_string_id: 1,
          text: "共同表格行",
          char_length: 5,
          occurrences: [{
            occurrence_id: 1,
            document_id: "d0001",
            block_index: 0,
            source_block_index: 0,
            unit_kind: "table_row",
            source_spans: [{ start: 0, end: 5 }],
          }],
        });
      }
      return baseFetch(input, init);
    });
    window.history.replaceState({}, "", "/runs/sample-run/exact/table-exact-000001");
    render(<App />);

    expect(await screen.findByText("表格 + 正文融合")).toBeVisible();
    expect(await screen.findAllByText("表格 SimHash")).not.toHaveLength(0);
    expect(screen.getByText(/表格 Hamming ≤ 10 · 正文编辑比例 ≤ 0.2/)).toBeVisible();
    expect(screen.getByText(/最短：表格 8 字 · 正文 48 字/)).toBeVisible();
    expect(screen.getByText("表格候选 pair").parentElement).toHaveTextContent("12");
    expect(screen.getByText("正文对齐候选").parentElement).toHaveTextContent("34");
  });
});
