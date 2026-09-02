import { useEffect, useMemo, useRef, useState } from "react";

import {
  getContext,
  getGroupDetail,
  getGroups,
  getOverview,
  getRuns,
  getSegmentDetail,
  getSegments,
} from "./api";
import type {
  Category,
  ContextResult,
  GroupDetail,
  GroupSummary,
  Occurrence,
  Overview,
  Page,
  RunRecord,
  SegmentDetail,
  SegmentSortKey,
  SegmentSummary,
  SimilarMember,
  SortKey,
} from "./types";

type ViewMode = "segments" | "groups";
type Route = {
  runId: string | null;
  category: Category;
  groupId: string | null;
  view: ViewMode;
  leftDocumentId?: string | null;
  rightDocumentId?: string | null;
};

function readRoute(): Route {
  const match = window.location.pathname.match(
    /^\/runs\/([^/]+)(?:\/(exact|similar)(?:\/([^/]+))?)?$/,
  );
  const requestedView = new URLSearchParams(window.location.search).get("view");
  const view: ViewMode = requestedView === "segments" ? "segments" : "groups";
  if (!match) return { runId: null, category: "exact", groupId: null, view };
  return {
    runId: decodeURIComponent(match[1]),
    category: (match[2] as Category | undefined) ?? "exact",
    groupId: match[3] ? decodeURIComponent(match[3]) : null,
    view,
    leftDocumentId: new URLSearchParams(window.location.search).get("left_document_id"),
    rightDocumentId: new URLSearchParams(window.location.search).get("right_document_id"),
  };
}

function pushRoute(route: Route): void {
  const path = route.runId
    ? `/runs/${encodeURIComponent(route.runId)}/${route.category}${
        route.groupId ? `/${encodeURIComponent(route.groupId)}` : ""
      }`
    : "/";
  const params = new URLSearchParams();
  if (route.view === "segments") params.set("view", "segments");
  if (route.leftDocumentId) params.set("left_document_id", route.leftDocumentId);
  if (route.rightDocumentId) params.set("right_document_id", route.rightDocumentId);
  const query = params.toString();
  window.history.pushState({}, "", query ? `${path}?${query}` : path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function App() {
  const [route, setRoute] = useState<Route>(readRoute);

  useEffect(() => {
    const update = () => setRoute(readRoute());
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);

  return route.runId ? (
    <ViewerPage route={route} />
  ) : (
    <RunList
      onOpen={(run) => pushRoute({
        runId: run.run_id,
        category: "exact",
        groupId: null,
        view: supportsSegments(run) ? "segments" : "groups",
      })}
    />
  );
}

function RunList({ onOpen }: { onOpen: (run: RunRecord) => void }) {
  const [runs, setRuns] = useState<Page<RunRecord> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [selectedCase, setSelectedCase] = useState("");
  const [selectedVersion, setSelectedVersion] = useState("");
  const [selectedAlgorithm, setSelectedAlgorithm] = useState("");
  const [selectedRunId, setSelectedRunId] = useState("");

  useEffect(() => {
    getRuns().then(setRuns).catch((reason: Error) => setError(reason.message));
  }, []);

  const availableRuns = runs?.items.filter((run) => run.available) ?? [];
  const unavailableCount = (runs?.items.length ?? 0) - availableRuns.length;
  const dates = uniqueValues(availableRuns.map(runDateKey)).sort(compareUnknownLastDesc);
  const activeDate = dates.includes(selectedDate) ? selectedDate : (dates[0] ?? "");
  const dateRuns = availableRuns.filter((run) => runDateKey(run) === activeDate);
  const cases = uniqueValues(dateRuns.map(runCaseKey)).sort(compareUnknownLastAsc);
  const activeCase = cases.includes(selectedCase) ? selectedCase : (cases[0] ?? "");
  const caseRuns = dateRuns.filter((run) => runCaseKey(run) === activeCase);
  const algorithms = uniqueValues(caseRuns.map(runAlgorithmKey)).sort();
  const activeAlgorithm = algorithms.includes(selectedAlgorithm)
    ? selectedAlgorithm
    : (algorithms[0] ?? "");
  const algorithmRuns = caseRuns.filter((run) => runAlgorithmKey(run) === activeAlgorithm);
  const versions = uniqueValues(algorithmRuns.map(runVersionKey)).sort(compareVersionKeys);
  const activeVersion = versions.includes(selectedVersion)
    ? selectedVersion
    : (versions[0] ?? "");
  const candidateRuns = algorithmRuns
    .filter((run) => runVersionKey(run) === activeVersion)
    .sort(compareRunsNewestFirst);
  const selectedRun =
    candidateRuns.find((run) => run.run_id === selectedRunId) ?? candidateRuns[0];

  return (
    <main className="run-shell">
      <header className="run-header">
        <div>
          <p className="eyebrow">GovDoc Compare · 本地研究工具</p>
          <h1>结果查看器</h1>
          <p className="subtitle">从已经完成的实验中选择一次运行，直接查看匹配文本和证据。</p>
        </div>
        <span className="safety-badge">只读 · 本地敏感数据</span>
      </header>
      {error && <ErrorPanel message={error} />}
      {!runs && !error && <Loading label="正在读取实验目录…" />}
      {runs && availableRuns.length === 0 && <Empty text="当前没有可读取的成功实验。" />}
      {runs && selectedRun && (
        <form
          className="run-picker"
          aria-label="选择实验运行"
          onSubmit={(event) => {
            event.preventDefault();
            onOpen(selectedRun);
          }}
        >
          <div className="picker-heading">
            <div>
              <p className="eyebrow">按实验坐标定位</p>
              <h2>选择要查看的结果</h2>
            </div>
            <span>{availableRuns.length} 个可用结果</span>
          </div>
          <div className="picker-fields">
            <label>
              <span>运行日期</span>
              <select
                aria-label="运行日期"
                value={activeDate}
                onChange={(event) => {
                  setSelectedDate(event.target.value);
                  setSelectedCase("");
                  setSelectedVersion("");
                  setSelectedAlgorithm("");
                  setSelectedRunId("");
                }}
              >
                {dates.map((date) => (
                  <option key={date} value={date}>{formatRunDate(date)}</option>
                ))}
              </select>
            </label>
            <label>
              <span>测试序号</span>
              <select
                aria-label="测试序号"
                value={activeCase}
                onChange={(event) => {
                  setSelectedCase(event.target.value);
                  setSelectedVersion("");
                  setSelectedAlgorithm("");
                  setSelectedRunId("");
                }}
              >
                {cases.map((caseSequence) => (
                  <option key={caseSequence} value={caseSequence}>
                    {formatCaseSequence(caseSequence, dateRuns)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>算法</span>
              <select
                aria-label="算法"
                value={activeAlgorithm}
                onChange={(event) => {
                  setSelectedAlgorithm(event.target.value);
                  setSelectedVersion("");
                  setSelectedRunId("");
                }}
              >
                {algorithms.map((algorithm) => (
                  <option key={algorithm} value={algorithm}>{formatAlgorithm(algorithm)}</option>
                ))}
              </select>
            </label>
            <label>
              <span>版本</span>
              <select
                aria-label="版本"
                value={activeVersion}
                onChange={(event) => {
                  setSelectedVersion(event.target.value);
                  setSelectedRunId("");
                }}
              >
                {versions.map((version) => (
                  <option key={version} value={version}>{formatVersion(version)}</option>
                ))}
              </select>
            </label>
            <label>
              <span>具体运行</span>
              <select
                aria-label="具体运行"
                value={selectedRun.run_id}
                onChange={(event) => setSelectedRunId(event.target.value)}
              >
                {candidateRuns.map((run) => (
                  <option key={run.run_id} value={run.run_id}>{formatRunOption(run)}</option>
                ))}
              </select>
            </label>
          </div>
          <article className="selected-run">
            <div className="selected-run-title">
              <div>
                <p className="mono muted">{selectedRun.run_id}</p>
                <h2>{selectedRun.case_id ?? "未知用例"}</h2>
              </div>
              <span className="status-dot ready">可查看</span>
            </div>
            <div className="metric-row">
              <Metric label="文档" value={selectedRun.document_count ?? 0} />
              <Metric label="Exact" value={selectedRun.exact_group_count ?? 0} />
              <Metric label="Similar" value={selectedRun.similar_group_count ?? 0} />
            </div>
            <div className="run-meta">
              <span>{formatDate(selectedRun.started_at)}</span>
              <span>{formatSeconds(selectedRun.elapsed_seconds)}</span>
              <span>{formatBytes(selectedRun.result_bytes)}</span>
              <span className="mono">
                {selectedRun.git_commit?.slice(0, 8) ?? "commit 未知"}
                {selectedRun.git_dirty ? " · dirty" : ""}
              </span>
            </div>
            <button className="primary" type="submit">
              查看这个结果 <span aria-hidden="true">→</span>
            </button>
          </article>
          {unavailableCount > 0 && (
            <p className="unavailable-note">另有 {unavailableCount} 个结果不可读取，已从选择项隐藏。</p>
          )}
        </form>
      )}
    </main>
  );
}

function ViewerPage({ route }: { route: Route }) {
  const runId = route.runId!;
  const [overview, setOverview] = useState<Overview | null>(null);
  const [groupPage, setGroupPage] = useState<Page<GroupSummary> | null>(null);
  const [detail, setDetail] = useState<GroupDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<20 | 50 | 100>(20);
  const [minLength, setMinLength] = useState(0);
  const [minDocuments, setMinDocuments] = useState(2);
  const [sort, setSort] = useState<SortKey>("default");
  const [jumpGroupId, setJumpGroupId] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    getOverview(runId)
      .then((result) => {
        if (active) setOverview(result);
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [runId]);

  useEffect(() => {
    setPage(1);
    setSort("default");
  }, [route.category]);

  useEffect(() => {
    if (route.view !== "groups") {
      setGroupPage(null);
      return;
    }
    let active = true;
    setGroupPage(null);
    setError(null);
    getGroups(runId, {
      category: route.category,
      page,
      pageSize,
      minLength,
      minDocuments,
      sort,
    })
      .then((result) => {
        if (!active) return;
        setGroupPage(result);
        if (!route.groupId && result.items.length > 0) {
          pushRoute({
            runId,
            category: route.category,
            groupId: result.items[0].group_id,
            view: "groups",
          });
        }
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      });
    return () => {
      active = false;
    };
  }, [runId, route.category, route.view, page, pageSize, minLength, minDocuments, sort, route.groupId]);

  useEffect(() => {
    if (route.view !== "groups") {
      setDetail(null);
      return;
    }
    if (!route.groupId) {
      setDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    setError(null);
    getGroupDetail(runId, route.category, route.groupId)
      .then((result) => {
        if (active) setDetail(result);
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [runId, route.category, route.groupId, route.view]);

  function changeCategory(category: Category) {
    pushRoute({ runId, category, groupId: null, view: route.view });
  }

  useEffect(() => {
    if (overview && route.view === "segments" && !supportsSegments(overview.run)) {
      pushRoute({ runId, category: route.category, groupId: null, view: "groups" });
    }
  }, [overview, route.category, route.view, runId]);

  if (loading) return <Loading label="正在打开结果…" />;
  if (error && !overview) return <ErrorPanel message={error} onBack={() => pushRoute(readRouteRoot())} />;
  if (!overview) return null;

  const exactCount = overview.database_counts.exact_groups ?? 0;
  const similarCount = overview.database_counts.similar_groups ?? 0;

  return (
    <div className="viewer-shell">
      <header className="viewer-header">
        <button className="back-button" onClick={() => pushRoute(readRouteRoot())}>
          ← 所有运行
        </button>
        <div className="viewer-title">
          <div>
            <span className="mono muted">{overview.run.run_id}</span>
            <h1>{overview.run.case_id}</h1>
          </div>
          <div className="header-facts">
            {overview.comparison_runs.length > 1 ? (
              <label className="algorithm-switch">
                <span>算法结果</span>
                <select
                  aria-label="算法结果"
                  value={runId}
                  onChange={(event) => {
                    const target = overview.comparison_runs.find(
                      (candidate) => candidate.run_id === event.target.value,
                    );
                    pushRoute({
                      runId: event.target.value,
                      category: route.category,
                      groupId: null,
                      view: route.view === "segments" && target && supportsSegments(target)
                        ? "segments"
                        : "groups",
                    });
                  }}
                >
                  {overview.comparison_runs.map((run) => (
                    <option key={run.run_id} value={run.run_id}>
                      {formatAlgorithm(run.algorithm_id ?? "unknown")}
                    </option>
                  ))}
                </select>
              </label>
            ) : <span>{formatAlgorithm(overview.run.algorithm_id ?? "unknown")}</span>}
            <span>{overview.database_counts.documents} 份文档</span>
            <span>{formatSeconds(overview.manifest.elapsed_seconds)}</span>
            <span>schema {String(overview.manifest.algorithm.result_schema ?? "—")}</span>
            <span>清洗：{overview.run.preprocessing_profile ?? "none"}</span>
          </div>
        </div>
        <span className="safety-badge compact">只读</span>
      </header>

      <section className="overview-strip">
        <Metric label="Occurrences" value={overview.database_counts.occurrences ?? 0} />
        <Metric label="Exact 组" value={exactCount} />
        <Metric label="Similar 组" value={similarCount} />
        <Metric label="证据边" value={overview.database_counts.evidence_edges ?? 0} />
        {overview.run.algorithm_id === "hybrid-table-prose" ? (
          <>
            <Metric
              label="表格候选 pair"
              value={overview.manifest.counts.table_candidate_pairs ?? 0}
            />
            <Metric
              label="正文对齐候选"
              value={overview.manifest.counts.prose_alignment_candidates ?? 0}
            />
          </>
        ) : (
          <Metric label="候选 pair" value={overview.manifest.counts.candidate_pairs ?? 0} />
        )}
        <Metric label="峰值内存" value={formatBytes(overview.manifest.peak_rss_bytes)} />
        {supportsSegments(overview.run) && (
          <button
            className="view-mode-button"
            onClick={() => pushRoute({
              runId,
              category: route.category,
              groupId: null,
              view: route.view === "segments" ? "groups" : "segments",
            })}
          >
            {route.view === "segments" ? "查看原始逐行组" : "查看连续片段"}
          </button>
        )}
        <div className="config-note">
          <span>{algorithmConfigSummary(overview)}</span>
          <span>{minimumMatchSummary(overview)}</span>
        </div>
      </section>

      {route.view === "segments" ? (
        <SegmentWorkspace
          runId={runId}
          route={route}
          overview={overview}
        />
      ) : <main className="workspace">
        <aside className="group-sidebar">
          <div className="category-tabs" role="tablist" aria-label="匹配类别">
            <button
              className={route.category === "exact" ? "active" : ""}
              onClick={() => changeCategory("exact")}
            >
              Exact <b>{exactCount.toLocaleString()}</b>
            </button>
            <button
              className={route.category === "similar" ? "active" : ""}
              onClick={() => changeCategory("similar")}
            >
              Similar <b>{similarCount.toLocaleString()}</b>
            </button>
          </div>

          <div className="filters">
            <form
              className="group-jump"
              onSubmit={(event) => {
                event.preventDefault();
                const groupId = jumpGroupId.trim();
                if (groupId) pushRoute({
                  runId,
                  category: route.category,
                  groupId,
                  view: "groups",
                });
              }}
            >
              <label>
                <span>Group ID 精确跳转</span>
                <input
                  aria-label="Group ID 精确跳转"
                  value={jumpGroupId}
                  placeholder={`${route.category}-000001`}
                  onChange={(event) => setJumpGroupId(event.target.value)}
                />
              </label>
              <button type="submit">打开</button>
            </form>
            <label>
              <span>最小长度</span>
              <input
                aria-label="最小长度"
                type="number"
                min="0"
                value={minLength}
                onChange={(event) => {
                  setPage(1);
                  setMinLength(Math.max(0, Number(event.target.value)));
                }}
              />
            </label>
            <label>
              <span>最少文档</span>
              <input
                aria-label="最少文档"
                type="number"
                min="2"
                value={minDocuments}
                onChange={(event) => {
                  setPage(1);
                  setMinDocuments(Math.max(2, Number(event.target.value)));
                }}
              />
            </label>
            <label className="wide">
              <span>排序</span>
              <select
                aria-label="排序"
                value={sort}
                onChange={(event) => {
                  setPage(1);
                  setSort(event.target.value as SortKey);
                }}
              >
                <option value="default">默认</option>
                <option value="length_desc">长度从长到短</option>
                <option value="length_asc">长度从短到长</option>
                {route.category === "similar" && <option value="distance_desc">距离从大到小</option>}
                {route.category === "similar" && <option value="distance_asc">距离从小到大</option>}
              </select>
            </label>
          </div>

          <div className="list-heading">
            <span>{groupPage ? `${groupPage.total.toLocaleString()} 组` : "读取中…"}</span>
            <select
              aria-label="每页条数"
              value={pageSize}
              onChange={(event) => {
                setPage(1);
                setPageSize(Number(event.target.value) as 20 | 50 | 100);
              }}
            >
              <option value="20">20 / 页</option>
              <option value="50">50 / 页</option>
              <option value="100">100 / 页</option>
            </select>
          </div>

          <div className="group-list" aria-label="匹配清单">
            {!groupPage && <Loading label="读取清单…" compact />}
            {groupPage?.items.length === 0 && <Empty text="当前筛选下没有匹配组。" />}
            {groupPage?.items.map((group) => (
              <GroupItem
                key={group.group_id}
                group={group}
                category={route.category}
                active={route.groupId === group.group_id}
                onClick={() =>
                  pushRoute({
                    runId,
                    category: route.category,
                    groupId: group.group_id,
                    view: "groups",
                  })
                }
              />
            ))}
          </div>

          <div className="pagination">
            <button disabled={page === 1} onClick={() => setPage((value) => value - 1)}>
              上一页
            </button>
            <span>第 {page} 页</span>
            <button disabled={!groupPage?.has_more} onClick={() => setPage((value) => value + 1)}>
              下一页
            </button>
          </div>
        </aside>

        <section className="detail-pane">
          {error && <ErrorPanel message={error} />}
          {detailLoading && <Loading label="正在读取证据…" />}
          {!detailLoading && detail && (
            <DetailView
              key={detail.group_id}
              runId={runId}
              detail={detail}
              documentLabels={overview.document_labels}
            />
          )}
          {!detailLoading && !detail && <Empty text="从左侧选择一个匹配组。" />}
        </section>
      </main>}
    </div>
  );
}

function SegmentWorkspace({
  runId,
  route,
  overview,
}: {
  runId: string;
  route: Route;
  overview: Overview;
}) {
  const documents = overview.documents;
  const documentIds = documents.map((document) => document.document_id);
  const defaultLeft = documentIds[0] ?? "";
  const defaultRight = documentIds[1] ?? "";
  const leftDocumentId = documentIds.includes(route.leftDocumentId ?? "")
    ? route.leftDocumentId!
    : defaultLeft;
  const rightCandidate = documentIds.includes(route.rightDocumentId ?? "")
    ? route.rightDocumentId!
    : defaultRight;
  const rightDocumentId = rightCandidate === leftDocumentId
    ? documentIds.find((documentId) => documentId !== leftDocumentId) ?? ""
    : rightCandidate;
  const [segmentPage, setSegmentPage] = useState<Page<SegmentSummary> | null>(null);
  const [detail, setDetail] = useState<SegmentDetail | null>(null);
  const [pairCounts, setPairCounts] = useState<Record<Category, number | null>>({
    exact: null,
    similar: null,
  });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<20 | 50 | 100>(20);
  const [minLength, setMinLength] = useState(0);
  const [sort, setSort] = useState<SegmentSortKey>("source");
  const [locationPage, setLocationPage] = useState(1);
  const [trackSelection, setTrackSelection] = useState<{
    segmentId: string;
    trackId: string;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  useEffect(() => {
    if (!leftDocumentId || !rightDocumentId) return;
    if (
      route.leftDocumentId !== leftDocumentId
      || route.rightDocumentId !== rightDocumentId
    ) {
      pushRoute({
        runId,
        category: route.category,
        groupId: null,
        view: "segments",
        leftDocumentId,
        rightDocumentId,
      });
    }
  }, [leftDocumentId, rightDocumentId, route.category, route.leftDocumentId, route.rightDocumentId, runId]);

  useEffect(() => {
    setPage(1);
    setSort("source");
    setLocationPage(1);
  }, [route.category, route.groupId, leftDocumentId, rightDocumentId]);

  useEffect(() => {
    if (!leftDocumentId || !rightDocumentId) return;
    let active = true;
    Promise.all(
      (["exact", "similar"] as Category[]).map((category) =>
        getSegments(runId, {
          category,
          leftDocumentId,
          rightDocumentId,
          page: 1,
          pageSize: 20,
          minLength: 0,
          sort: "source",
        }),
      ),
    )
      .then(([exact, similar]) => {
        if (active) setPairCounts({ exact: exact.total, similar: similar.total });
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      });
    return () => {
      active = false;
    };
  }, [leftDocumentId, rightDocumentId, runId]);

  useEffect(() => {
    if (!leftDocumentId || !rightDocumentId) return;
    let active = true;
    setSegmentPage(null);
    setError(null);
    getSegments(runId, {
      category: route.category,
      leftDocumentId,
      rightDocumentId,
      page,
      pageSize,
      minLength,
      sort,
    })
      .then((result) => {
        if (!active) return;
        setSegmentPage(result);
        if (!route.groupId && result.items.length > 0) {
          pushRoute({
            runId,
            category: route.category,
            groupId: result.items[0].segment_id,
            view: "segments",
            leftDocumentId,
            rightDocumentId,
          });
        }
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      });
    return () => {
      active = false;
    };
  }, [leftDocumentId, minLength, page, pageSize, rightDocumentId, route.category, route.groupId, runId, sort]);

  useEffect(() => {
    if (!route.groupId || !leftDocumentId || !rightDocumentId) {
      setDetail(null);
      return;
    }
    let active = true;
    const selectedTrackId = trackSelection?.segmentId === route.groupId
      ? trackSelection.trackId
      : undefined;
    setDetailLoading(true);
    setError(null);
    getSegmentDetail(
      runId,
      route.category,
      route.groupId,
      leftDocumentId,
      rightDocumentId,
      locationPage,
      selectedTrackId,
    )
      .then((result) => {
        if (active) setDetail(result);
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message);
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [leftDocumentId, locationPage, rightDocumentId, route.category, route.groupId, runId, trackSelection]);

  function selectPair(nextLeft: string, nextRight: string) {
    pushRoute({
      runId,
      category: route.category,
      groupId: null,
      view: "segments",
      leftDocumentId: nextLeft,
      rightDocumentId: nextRight,
    });
  }

  function changeCategory(category: Category) {
    pushRoute({
      runId,
      category,
      groupId: null,
      view: "segments",
      leftDocumentId,
      rightDocumentId,
    });
  }

  if (documents.length < 2) {
    return <main className="workspace"><ErrorPanel message="连续片段至少需要两份文档。" /></main>;
  }

  return (
    <main className="workspace">
      <aside className="group-sidebar">
        <div className="category-tabs" role="tablist" aria-label="匹配片段类别">
          <button
            className={route.category === "exact" ? "active" : ""}
            onClick={() => changeCategory("exact")}
          >
            Exact 片段 <b>{pairCounts.exact?.toLocaleString() ?? "…"}</b>
          </button>
          <button
            className={route.category === "similar" ? "active" : ""}
            onClick={() => changeCategory("similar")}
          >
            Similar 片段 <b>{pairCounts.similar?.toLocaleString() ?? "…"}</b>
          </button>
        </div>

        <div className="filters segment-filters">
          <label className="wide">
            <span>左侧文档</span>
            <select
              aria-label="左侧文档"
              value={leftDocumentId}
              onChange={(event) => selectPair(event.target.value, rightDocumentId)}
            >
              {documentIds.map((documentId) => (
                <option key={documentId} value={documentId} disabled={documentId === rightDocumentId}>
                  {documentLabel(documentId, overview.document_labels)}
                </option>
              ))}
            </select>
          </label>
          <label className="wide">
            <span>右侧文档</span>
            <select
              aria-label="右侧文档"
              value={rightDocumentId}
              onChange={(event) => selectPair(leftDocumentId, event.target.value)}
            >
              {documentIds.map((documentId) => (
                <option key={documentId} value={documentId} disabled={documentId === leftDocumentId}>
                  {documentLabel(documentId, overview.document_labels)}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>片段最小长度</span>
            <input
              aria-label="片段最小长度"
              type="number"
              min="0"
              value={minLength}
              onChange={(event) => {
                setPage(1);
                setMinLength(Math.max(0, Number(event.target.value)));
              }}
            />
          </label>
          <label>
            <span>排序</span>
            <select
              aria-label="片段排序"
              value={sort}
              onChange={(event) => {
                setPage(1);
                setSort(event.target.value as SegmentSortKey);
              }}
            >
              <option value="source">左文档原文顺序</option>
              <option value="length_desc">长度从长到短</option>
              <option value="length_asc">长度从短到长</option>
              {route.category === "similar" && <option value="distance_desc">最差距离从大到小</option>}
              {route.category === "similar" && <option value="distance_asc">最差距离从小到大</option>}
            </select>
          </label>
        </div>

        <div className="list-heading">
          <span>{segmentPage ? `${segmentPage.total.toLocaleString()} 个片段` : "读取中…"}</span>
          <select
            aria-label="每页片段数"
            value={pageSize}
            onChange={(event) => {
              setPage(1);
              setPageSize(Number(event.target.value) as 20 | 50 | 100);
            }}
          >
            <option value="20">20 / 页</option>
            <option value="50">50 / 页</option>
            <option value="100">100 / 页</option>
          </select>
        </div>

        <div className="group-list" aria-label="连续匹配片段清单">
          {!segmentPage && <Loading label="正在组织连续片段…" compact />}
          {segmentPage?.items.length === 0 && <Empty text="当前文档对没有符合条件的片段。" />}
          {segmentPage?.items.map((segment) => (
            <SegmentItem
              key={segment.segment_id}
              segment={segment}
              active={route.groupId === segment.segment_id}
              onClick={() => pushRoute({
                runId,
                category: route.category,
                groupId: segment.segment_id,
                view: "segments",
                leftDocumentId,
                rightDocumentId,
              })}
            />
          ))}
        </div>

        <div className="pagination">
          <button disabled={page === 1} onClick={() => setPage((value) => value - 1)}>
            上一页
          </button>
          <span>第 {page} 页</span>
          <button disabled={!segmentPage?.has_more} onClick={() => setPage((value) => value + 1)}>
            下一页
          </button>
        </div>
      </aside>

      <section className="detail-pane">
        {error && <ErrorPanel message={error} />}
        {detailLoading && <Loading label="正在读取片段证据…" />}
        {!detailLoading && detail && (
          <SegmentDetailView
            key={`${detail.segment_id}-${detail.active_track.track_id}-${locationPage}`}
            runId={runId}
            detail={detail}
            documentLabels={overview.document_labels}
            onOpenGroup={(groupId) => pushRoute({
              runId,
              category: detail.category,
              groupId,
              view: "groups",
            })}
            onLocationPage={setLocationPage}
            onTrack={(trackId) => {
              setLocationPage(1);
              setTrackSelection({ segmentId: detail.segment_id, trackId });
            }}
          />
        )}
        {!detailLoading && !detail && <Empty text="从左侧选择一个连续匹配片段。" />}
      </section>
    </main>
  );
}

function SegmentItem({
  segment,
  active,
  onClick,
}: {
  segment: SegmentSummary;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button className={`group-item segment-item ${active ? "active" : ""}`} onClick={onClick}>
      <div className="group-id-row">
        <span className="mono">{segment.segment_id}</span>
        {segment.category === "similar" && (
          <span className="distance">最差 {formatMetric(segment.worst_primary_value ?? undefined)}</span>
        )}
      </div>
      <p>{segment.left_preview}</p>
      {segment.category === "similar" && segment.right_preview !== segment.left_preview && (
        <p className="segment-right-preview">↔ {segment.right_preview}</p>
      )}
      <div className="group-facts">
        <span>{segmentKindLabel(segment.unit_kind)}</span>
        <span>{segment.unit_count} 行</span>
        <span>{segment.track_count} 条轨道</span>
        <span>{segment.location_count} 组位置</span>
        <span>{segment.char_length.toLocaleString()} 字</span>
      </div>
    </button>
  );
}

function SegmentDetailView({
  runId,
  detail,
  documentLabels,
  onOpenGroup,
  onLocationPage,
  onTrack,
}: {
  runId: string;
  detail: SegmentDetail;
  documentLabels: Record<string, string>;
  onOpenGroup: (groupId: string) => void;
  onLocationPage: (page: number) => void;
  onTrack: (trackId: string) => void;
}) {
  const [locationIndex, setLocationIndex] = useState(0);
  const [unitIndex, setUnitIndex] = useState(0);
  const track = detail.active_track;
  const location = track.locations.items[locationIndex];
  const locationUnit = location?.units[unitIndex];

  return (
    <div className="detail-content">
      <DetailHeader
        category={detail.category === "exact" ? "Exact 片段" : "Similar 片段"}
        groupId={detail.segment_id}
        facts={[
          segmentKindLabel(detail.unit_kind),
          `${detail.unit_count} 行`,
          `${detail.track_count} 条证据轨道`,
          `${detail.location_count} 组位置`,
          `${detail.char_length.toLocaleString()} 字`,
          ...(detail.worst_primary_value === null
            ? []
            : [`最差单元距离 ${formatMetric(detail.worst_primary_value)}`]),
        ]}
      />

      {detail.track_count > 1 && (
        <section className="segment-tracks">
          <h3>直接证据轨道</h3>
          <div className="segment-track-tabs">
            {detail.tracks.map((candidate, index) => (
              <button
                key={candidate.track_id}
                className={candidate.track_id === track.track_id ? "active" : ""}
                onClick={() => onTrack(candidate.track_id)}
              >
                <strong>证据 {index + 1}</strong>
                <span>{candidate.location_count} 组位置</span>
                {candidate.worst_primary_value !== null && (
                  <span>最差距离 {formatMetric(candidate.worst_primary_value)}</span>
                )}
              </button>
            ))}
          </div>
        </section>
      )}

      <div className="text-comparison segment-comparison">
        <SegmentTextPanel
          title={`左侧 · ${documentLabel(detail.left_document_id, documentLabels)}`}
          texts={track.units.map((unit) => unit.left_text)}
          selectedIndex={unitIndex}
          onSelect={setUnitIndex}
        />
        <SegmentTextPanel
          title={`右侧 · ${documentLabel(detail.right_document_id, documentLabels)}`}
          texts={track.units.map((unit) => unit.right_text)}
          selectedIndex={unitIndex}
          onSelect={setUnitIndex}
        />
      </div>

      <section className="segment-evidence">
        <h3>逐行原始证据</h3>
        <div className="segment-evidence-list">
          {track.units.map((unit, index) => (
            <div
              key={`${unit.group_id}-${index}`}
              className={unitIndex === index ? "active" : ""}
            >
              <button
                className="segment-evidence-select"
                onClick={() => setUnitIndex(index)}
              >
                <span>第 {index + 1} 行 · <span className="mono">{unit.group_id}</span></span>
                <strong>
                  {detail.category === "exact"
                    ? "Exact"
                    : `${metricLabel(unit.primary_metric ?? undefined)} ${formatMetric(unit.primary_value ?? undefined)} / ${formatMetric(unit.threshold ?? undefined)}`}
                </strong>
              </button>
              <button
                className="segment-group-link"
                onClick={() => onOpenGroup(unit.group_id)}
              >
                打开原始组
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="segment-locations">
        <div className="segment-location-heading">
          <h3>重复位置</h3>
          <span>
            第 {track.locations.page} 页 · 当前轨道共 {track.locations.total} 组
          </span>
        </div>
        <div className="occurrence-tabs">
          {track.locations.items.map((item, index) => (
            <button
              key={item.location_ordinal}
              className={locationIndex === index ? "active" : ""}
              onClick={() => setLocationIndex(index)}
            >
              位置 {item.location_ordinal}
            </button>
          ))}
        </div>
        <div className="pagination segment-location-pagination">
          <button
            disabled={track.locations.page === 1}
            onClick={() => onLocationPage(track.locations.page - 1)}
          >
            上一页位置
          </button>
          <button
            disabled={!track.locations.has_more}
            onClick={() => onLocationPage(track.locations.page + 1)}
          >
            下一页位置
          </button>
        </div>
      </section>

      {locationUnit && (
        <div className="context-comparison">
          <section className="context-column">
            <h3>当前行左侧原文</h3>
            <OccurrenceMeta occurrence={locationUnit.left_occurrence} documentLabels={documentLabels} />
            <ContextPanel runId={runId} occurrence={locationUnit.left_occurrence} />
          </section>
          <section className="context-column">
            <h3>当前行右侧原文</h3>
            <OccurrenceMeta occurrence={locationUnit.right_occurrence} documentLabels={documentLabels} />
            <ContextPanel runId={runId} occurrence={locationUnit.right_occurrence} />
          </section>
        </div>
      )}
    </div>
  );
}

function SegmentTextPanel({
  title,
  texts,
  selectedIndex,
  onSelect,
}: {
  title: string;
  texts: string[];
  selectedIndex: number;
  onSelect: (index: number) => void;
}) {
  return (
    <section className="text-panel segment-text-panel">
      <h3>{title}</h3>
      <div className="document-text">
        {texts.map((text, index) => (
          <button
            key={`${index}-${text.slice(0, 16)}`}
            className={selectedIndex === index ? "active" : ""}
            onClick={() => onSelect(index)}
          >
            <span>{index + 1}</span>
            <span>{text}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function GroupItem({
  group,
  category,
  active,
  onClick,
}: {
  group: GroupSummary;
  category: Category;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button className={`group-item ${active ? "active" : ""}`} onClick={onClick}>
      <div className="group-id-row">
        <span className="mono">{group.group_id}</span>
        {category === "similar" && (
          <span className="distance">
            {metricLabel(group.primary_metric)} {formatMetric(group.max_primary_value ?? group.max_distance)}
          </span>
        )}
      </div>
      <p>{group.text_preview ?? group.representative_preview}</p>
      <div className="group-facts">
        {groupSource(group.group_id) && <span>{groupSource(group.group_id)}</span>}
        <span>{group.char_length.toLocaleString()} 字</span>
        <span>{group.document_count} 文档</span>
        <span>{group.occurrence_count} 位置</span>
      </div>
    </button>
  );
}

function DetailView({
  runId,
  detail,
  documentLabels,
}: {
  runId: string;
  detail: GroupDetail;
  documentLabels: Record<string, string>;
}) {
  if (detail.category === "exact") {
    return <ExactView runId={runId} detail={detail} documentLabels={documentLabels} />;
  }
  return <SimilarView runId={runId} detail={detail} documentLabels={documentLabels} />;
}

function ExactView({
  runId,
  detail,
  documentLabels,
}: {
  runId: string;
  detail: Extract<GroupDetail, { category: "exact" }>;
  documentLabels: Record<string, string>;
}) {
  const [occurrence, setOccurrence] = useState(detail.occurrences[0]);
  useEffect(() => setOccurrence(detail.occurrences[0]), [detail]);
  return (
    <div className="detail-content">
      <DetailHeader
        category="Exact"
        groupId={detail.group_id}
        facts={[
          ...(groupSource(detail.group_id) ? [groupSource(detail.group_id)!] : []),
          `${detail.char_length.toLocaleString()} 字`,
          `${detail.occurrences.length} 个位置`,
        ]}
      />
      <TextPanel
        title={occurrence?.unit_kind === "table_row"
          ? "用于匹配的表格行提取文本"
          : "规范化后相同文本"}
        text={detail.text}
      />
      <section className="occurrence-section">
        <h3>出现位置</h3>
        <OccurrenceTabs
          occurrences={detail.occurrences}
          selected={occurrence}
          onSelect={setOccurrence}
          documentLabels={documentLabels}
        />
        {occurrence && (
          <OccurrenceMeta occurrence={occurrence} documentLabels={documentLabels} />
        )}
        {occurrence && <ContextPanel runId={runId} occurrence={occurrence} />}
      </section>
    </div>
  );
}

function SimilarView({
  runId,
  detail,
  documentLabels,
}: {
  runId: string;
  detail: Extract<GroupDetail, { category: "similar" }>;
  documentLabels: Record<string, string>;
}) {
  const comparable = useMemo(() => detail.members.filter((member) => !member.is_representative), [detail]);
  const representative = detail.members.find((member) => member.is_representative)!;
  const [memberIndex, setMemberIndex] = useState(0);
  const member = comparable[memberIndex];
  useEffect(() => setMemberIndex(0), [detail.group_id]);

  if (!member) return <ErrorPanel message="结果不一致：相似组没有可对照成员。" />;

  return (
    <div className="detail-content">
      <DetailHeader
        category="Similar"
        groupId={detail.group_id}
        facts={[
          ...(groupSource(detail.group_id) ? [groupSource(detail.group_id)!] : []),
          `${detail.members.length} 个成员`,
          `${detail.char_length.toLocaleString()} 字代表文本`,
        ]}
      />
      <div className="member-nav">
        <div>
          <span className="muted">当前成员</span>
          <b>{memberIndex + 1} / {comparable.length}</b>
        </div>
        <div className="member-actions">
          <button disabled={memberIndex === 0} onClick={() => setMemberIndex((value) => value - 1)}>
            ← 上一个
          </button>
          <button
            disabled={memberIndex === comparable.length - 1}
            onClick={() => setMemberIndex((value) => value + 1)}
          >
            下一个 →
          </button>
        </div>
        <div className="evidence-pill">
          <span>
            {member.evidence?.metric_label
              ?? metricLabel(member.evidence?.primary_metric ?? member.evidence?.metric)}
            {member.evidence?.metrics?.aligned_chars !== undefined
              ? ` · ${member.evidence.metrics.aligned_chars} 字`
              : ""}
          </span>
          <strong>
            {formatMetric(member.evidence?.primary_value ?? member.evidence?.distance)}
            {metricDirection(member.evidence)}
            {formatMetric(member.evidence?.threshold)}
          </strong>
        </div>
      </div>
      <div className="text-comparison">
        <AlignedTextPanel
          title={`代表 · ${documentSources(representative.occurrences, documentLabels)}`}
          text={detail.representative_text}
          evidence={member.evidence}
          side={evidenceSide(member.evidence, representative)}
        />
        <AlignedTextPanel
          title={`成员 · ${documentSources(member.occurrences, documentLabels)}`}
          text={member.text}
          evidence={member.evidence}
          side={evidenceSide(member.evidence, member)}
        />
      </div>
      <div className="context-comparison">
        <OccurrenceContextColumn
          runId={runId}
          title="代表位置"
          member={representative}
          documentLabels={documentLabels}
        />
        <OccurrenceContextColumn
          key={member.canonical_string_id}
          runId={runId}
          title="成员位置"
          member={member}
          documentLabels={documentLabels}
        />
      </div>
    </div>
  );
}

function OccurrenceContextColumn({
  runId,
  title,
  member,
  documentLabels,
}: {
  runId: string;
  title: string;
  member: SimilarMember;
  documentLabels: Record<string, string>;
}) {
  const [selected, setSelected] = useState(member.occurrences[0]);
  useEffect(() => setSelected(member.occurrences[0]), [member]);
  return (
    <section className="context-column">
      <h3>{title}</h3>
      <OccurrenceTabs
        occurrences={member.occurrences}
        selected={selected}
        onSelect={setSelected}
        documentLabels={documentLabels}
      />
      {selected && (
        <OccurrenceMeta occurrence={selected} documentLabels={documentLabels} />
      )}
      {selected && <ContextPanel runId={runId} occurrence={selected} />}
    </section>
  );
}

function OccurrenceTabs({
  occurrences,
  selected,
  onSelect,
  documentLabels,
}: {
  occurrences: Occurrence[];
  selected: Occurrence | undefined;
  onSelect: (value: Occurrence) => void;
  documentLabels: Record<string, string>;
}) {
  return (
    <div className="occurrence-tabs">
      {occurrences.map((item) => (
        <button
          key={item.occurrence_id}
          className={selected?.occurrence_id === item.occurrence_id ? "active" : ""}
          onClick={() => onSelect(item)}
        >
          {occurrenceTabLabel(item, documentLabels)}
        </button>
      ))}
    </div>
  );
}

function OccurrenceMeta({
  occurrence,
  documentLabels,
}: {
  occurrence: Occurrence;
  documentLabels: Record<string, string>;
}) {
  return (
    <div className="occurrence-meta">
      {occurrence.unit_kind === "table_row" && (
        <strong className="table-origin-badge">
          {occurrence.block_kind === "html_table_recovered"
            ? "表格 · 修复后提取"
            : "表格"}
          {` · 已提取第 ${(occurrence.source_unit_index ?? 0) + 1} 行用于匹配`}
        </strong>
      )}
      <span>来源：{documentLabel(occurrence.document_id, documentLabels)}</span>
      <span className="mono">{occurrence.block_id}</span>
      <span>
        source spans：{occurrence.source_spans.map((span) =>
          span.coordinate_space === "prepared"
            ? `清洗后[${span.prepared_start}, ${span.prepared_end}) → 原文${(span.original_spans ?? []).map((item) => `[${item.start}, ${item.end})`).join("+")}`
            : `[${span.start}, ${span.end})`,
        ).join("、") || "—"}
      </span>
    </div>
  );
}

function ContextPanel({ runId, occurrence }: { runId: string; occurrence: Occurrence }) {
  const [context, setContext] = useState<ContextResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const requestVersion = useRef(0);

  useEffect(() => {
    const version = ++requestVersion.current;
    let active = true;
    setContext(null);
    setError(null);
    const targetBlockIndex = contextBlockIndex(occurrence);
    getContext(
      runId,
      occurrence.document_id,
      targetBlockIndex,
      occurrence.occurrence_id,
    )
      .then((result) => {
        if (active && version === requestVersion.current) setContext(result);
      })
      .catch((reason: Error) => {
        if (active && version === requestVersion.current) setError(reason.message);
      });
    return () => {
      active = false;
    };
  }, [runId, occurrence]);

  async function expand(blockIndex: number) {
    const version = ++requestVersion.current;
    try {
      const result = await getContext(
        runId,
        occurrence.document_id,
        contextBlockIndex(occurrence),
        occurrence.occurrence_id,
        blockIndex,
      );
      if (version === requestVersion.current) setContext(result);
    } catch (reason) {
      if (version === requestVersion.current) {
        setError(reason instanceof Error ? reason.message : "展开失败");
      }
    }
  }

  if (error) return <p className="error-copy">{error}</p>;
  if (!context) return <Loading label="读取上下文…" compact />;

  return (
    <div className="context-blocks">
      {context.blocks.map((block) => {
        const sourceLabel = block.block_kind
          ? `${block.is_target ? "原始 Markdown" : "上下文原始块"} · ${formatBlockKind(block.block_kind)}`
          : null;
        const textAndExpansion = (
          <>
            <p>{block.text}</p>
            {block.truncated && (
              <button className="text-button" onClick={() => expand(block.block_index)}>
                展开完整 block
              </button>
            )}
          </>
        );
        return (
          <article
            className={`context-block ${block.is_target ? "target" : ""} ${isTableBlock(block.block_kind) ? "table-source" : ""}`}
            key={block.source_block_id ?? block.block_id ?? `${block.document_id}-${block.block_index}`}
          >
            <span className="block-number">{block.block_index}</span>
            <div>
              {isTableBlock(block.block_kind) ? (
                <details className="table-source-details">
                  <summary className="context-source-label">{sourceLabel}</summary>
                  {textAndExpansion}
                </details>
              ) : (
                <>
                  {sourceLabel && <span className="context-source-label">{sourceLabel}</span>}
                  {textAndExpansion}
                </>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}

function DetailHeader({ category, groupId, facts }: { category: string; groupId: string; facts: string[] }) {
  const categoryClass = category.split(" ", 1)[0].toLowerCase();
  return (
    <header className="detail-header">
      <div>
        <span className={`category-mark ${categoryClass}`}>{category}</span>
        <h2 className="mono">{groupId}</h2>
      </div>
      <div className="detail-facts">{facts.map((fact) => <span key={fact}>{fact}</span>)}</div>
    </header>
  );
}

function TextPanel({ title, text }: { title: string; text: string }) {
  return (
    <section className="text-panel">
      <h3>{title}</h3>
      <div className="document-text">{text}</div>
    </section>
  );
}

function AlignedTextPanel({
  title,
  text,
  evidence,
  side,
}: {
  title: string;
  text: string;
  evidence: SimilarMember["evidence"];
  side: "left" | "right";
}) {
  const ops = evidence?.alignment_ops ?? [];
  if (ops.length === 0) return <TextPanel title={title} text={text} />;
  return (
    <section className="text-panel">
      <h3>{title}</h3>
      <div className="document-text alignment-text">
        {ops.map((op, index) => {
          const start = side === "left" ? op.left_start : op.right_start;
          const end = side === "left" ? op.left_end : op.right_end;
          if (start === end) return null;
          const displayOp = side === "right" && op.op === "insert"
            ? "insert"
            : side === "left" && op.op === "delete"
              ? "delete"
              : op.op;
          return <mark className={`alignment-${displayOp}`} key={`${index}-${start}`}>{text.slice(start, end)}</mark>;
        })}
      </div>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{typeof value === "number" ? value.toLocaleString() : value}</strong>
    </div>
  );
}

function Loading({ label, compact = false }: { label: string; compact?: boolean }) {
  return <div className={`loading ${compact ? "compact" : ""}`}><span />{label}</div>;
}

function Empty({ text }: { text: string }) {
  return <div className="empty">{text}</div>;
}

function ErrorPanel({ message, onBack }: { message: string; onBack?: () => void }) {
  return (
    <div className="error-panel" role="alert">
      <strong>无法读取</strong>
      <p>{message}</p>
      {onBack && <button onClick={onBack}>返回运行列表</button>}
    </div>
  );
}

function readRouteRoot(): Route {
  return { runId: null, category: "exact", groupId: null, view: "groups" };
}

function supportsSegments(run: RunRecord): boolean {
  return run.algorithm_id === "structured-simhash" && [4, 6].includes(run.result_schema ?? -1);
}

function segmentKindLabel(unitKind: SegmentSummary["unit_kind"]): string {
  if (unitKind === "table_row") return "同一表格";
  if (unitKind === "prose") return "连续正文";
  return "跨类型单项";
}

const UNKNOWN_DATE = "__unknown_date__";
const UNKNOWN_CASE = "__unknown_case__";
const UNVERSIONED = "__unversioned__";

function uniqueValues(values: string[]): string[] {
  return [...new Set(values)];
}

function runDateKey(run: RunRecord): string {
  return run.run_date ?? UNKNOWN_DATE;
}

function runCaseKey(run: RunRecord): string {
  return run.case_sequence ?? UNKNOWN_CASE;
}

function runVersionKey(run: RunRecord): string {
  return run.version === null ? UNVERSIONED : `v:${run.version}`;
}

function runAlgorithmKey(run: RunRecord): string {
  return run.algorithm_id ?? "unknown";
}

function compareUnknownLastDesc(left: string, right: string): number {
  if (left.startsWith("__")) return right.startsWith("__") ? 0 : 1;
  if (right.startsWith("__")) return -1;
  return right.localeCompare(left);
}

function compareUnknownLastAsc(left: string, right: string): number {
  if (left.startsWith("__")) return right.startsWith("__") ? 0 : 1;
  if (right.startsWith("__")) return -1;
  return left.localeCompare(right);
}

function compareVersionKeys(left: string, right: string): number {
  if (left === UNVERSIONED) return right === UNVERSIONED ? 0 : 1;
  if (right === UNVERSIONED) return -1;
  return Number(right.slice(2)) - Number(left.slice(2));
}

function compareRunsNewestFirst(left: RunRecord, right: RunRecord): number {
  const byTime = (right.started_at ?? "").localeCompare(left.started_at ?? "");
  if (byTime !== 0) return byTime;
  return right.run_id.localeCompare(left.run_id);
}

function formatRunDate(value: string): string {
  if (value === UNKNOWN_DATE) return "日期未知";
  const [year, month, day] = value.split("-").map(Number);
  return `${year}年${month}月${day}日`;
}

function formatCaseSequence(value: string, runs: RunRecord[]): string {
  if (value === UNKNOWN_CASE) return "未知测试";
  const count = runs.find((run) => runCaseKey(run) === value)?.document_count;
  return count === null || count === undefined ? value : `${value} · ${count} 份文档`;
}

function formatVersion(value: string): string {
  return value === UNVERSIONED ? "未标版本" : `v${value.slice(2)}`;
}

function formatRunOption(run: RunRecord): string {
  const series = run.series ?? "其他";
  const repeat = run.repeat === null ? "轮次未知" : `r${run.repeat}`;
  const date = run.started_at ? new Date(run.started_at) : null;
  const time = date && !Number.isNaN(date.valueOf())
    ? date.toLocaleTimeString("zh-CN", { hour12: false })
    : "时间未知";
  return `${series} · ${repeat} · ${time}`;
}

function formatAlgorithm(value: string): string {
  if (value === "structured-simhash") return "结构化 SimHash";
  if (value === "local-reuse") return "局部复用";
  if (value === "hybrid-table-prose") return "表格 + 正文融合";
  return "历史 / 未知算法";
}

function metricLabel(value: string | undefined): string {
  if (value === "simhash_hamming") return "SimHash Hamming";
  if (value === "edit_ratio") return "编辑比例";
  return value ?? "证据指标";
}

function formatMetric(value: number | undefined): string {
  if (value === undefined || value === null) return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(3);
}

function metricDirection(evidence: SimilarMember["evidence"]): string {
  if (evidence?.score_direction === "lower") return " ≤ ";
  if (evidence?.score_direction === "higher") return " ≥ ";
  return " / ";
}

function algorithmConfigSummary(overview: Overview): string {
  const config = overview.manifest.config.algorithm;
  if (overview.run.algorithm_id === "hybrid-table-prose") {
    const table = config.table as Record<string, number> | undefined;
    const prose = config.prose as Record<string, number> | undefined;
    return `表格 Hamming ≤ ${table?.hamming_threshold ?? "—"} · 正文编辑比例 ≤ ${prose?.max_edit_ratio ?? "—"}`;
  }
  const flat = config as Record<string, number>;
  if (overview.run.algorithm_id === "local-reuse") {
    return `编辑比例 ≤ ${flat.max_edit_ratio ?? "—"}`;
  }
  return `Hamming ≤ ${flat.hamming_threshold ?? "—"}`;
}

function minimumMatchSummary(overview: Overview): string {
  const config = overview.manifest.config.algorithm;
  if (overview.run.algorithm_id === "hybrid-table-prose") {
    const table = config.table as Record<string, number> | undefined;
    const prose = config.prose as Record<string, number> | undefined;
    return `最短：表格 ${table?.min_match_chars ?? "—"} 字 · 正文 ${prose?.min_match_chars ?? "—"} 字`;
  }
  const flat = config as Record<string, number>;
  return `最短 ${flat.min_match_chars ?? "—"} 字`;
}

function groupSource(groupId: string): string | null {
  if (groupId.startsWith("table-")) return "表格 SimHash";
  if (groupId.startsWith("prose-")) return "正文局部复用";
  return null;
}

function evidenceSide(
  evidence: SimilarMember["evidence"],
  member: SimilarMember,
): "left" | "right" {
  const itemId = member.item_id ?? member.canonical_string_id;
  const left = evidence?.left_item_id ?? evidence?.left_string_id;
  return itemId === left ? "left" : "right";
}

function documentLabel(
  documentId: string,
  documentLabels: Record<string, string>,
): string {
  const label = documentLabels[documentId];
  return label ? `${label}（${documentId}）` : documentId;
}

function documentSources(
  occurrences: Occurrence[],
  documentLabels: Record<string, string>,
): string {
  return uniqueValues(occurrences.map((item) => item.document_id))
    .sort()
    .map((documentId) => documentLabel(documentId, documentLabels))
    .join("、");
}

function contextBlockIndex(occurrence: Occurrence): number {
  return occurrence.source_block_index ?? occurrence.block_index;
}

function occurrenceTabLabel(
  occurrence: Occurrence,
  documentLabels: Record<string, string>,
): string {
  const source = documentLabel(occurrence.document_id, documentLabels);
  if (occurrence.source_block_index === undefined) {
    return `${source} · block ${occurrence.block_index}`;
  }
  const row = occurrence.unit_kind === "table_row"
    ? ` · row ${(occurrence.source_unit_index ?? 0) + 1}`
    : "";
  return `${source} · source block ${occurrence.source_block_index}${row}`;
}

function isTableBlock(blockKind: string | undefined): boolean {
  return blockKind === "html_table"
    || blockKind === "html_table_recovered"
    || blockKind === "pipe_table";
}

function formatBlockKind(blockKind: string): string {
  const labels: Record<string, string> = {
    prose: "正文",
    html_table: "HTML 表格",
    html_table_recovered: "HTML 表格 · 修复后提取",
    pipe_table: "Markdown 管道表格",
    layout_noise: "版式标签",
    non_content: "非正文",
    table_parse_failed: "未解析表格",
  };
  return labels[blockKind] ?? blockKind;
}

function formatDate(value: string | null): string {
  if (!value) return "时间未知";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

function formatSeconds(value: number | null): string {
  return value === null ? "耗时未知" : `${value.toFixed(value < 10 ? 2 : 1)} 秒`;
}

function formatBytes(value: number | null): string {
  if (value === null) return "大小未知";
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MiB`;
  return `${(value / 1024 ** 3).toFixed(2)} GiB`;
}
