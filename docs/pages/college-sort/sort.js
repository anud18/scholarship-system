/*
 * 造冊 / 分發名單 依學院排序 — pure ordering logic (no DOM, no network).
 *
 * Works on a sheet as plain rows (arrays of cell values). A 分發名單 sheet
 * has a 學院 column; a 造冊 sheet does not, so its rows get their college by
 * looking the student's 姓名 up in the 分發名單. Rows are ordered by the
 * office's 各學院編號 (ApplicantStats.COLLEGES), stable within a college;
 * colleges outside that table come next, then rows whose college cannot be
 * determined. A plan only lists the new row order — workbook.js moves the
 * actual cells so the file keeps its formatting.
 *
 * Loaded as a classic <script> (window.CollegeSort) and via require() in
 * the Node tests.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("../applicant-stats/stats.js"));
  } else {
    root.CollegeSort = factory(root.ApplicantStats);
  }
})(typeof self !== "undefined" ? self : this, function (ApplicantStats) {
  "use strict";

  const { COLLEGES, resolveCollege } = ApplicantStats;

  const MAX_HEADER_SCAN = 10;
  const NAME_HEADER = "姓名";
  const COLLEGE_HEADER = "學院";
  const ROSTER_ID_HEADER = "身分證字號";
  const SEQ_HEADER = "序號";
  const NOT_FOUND_LABEL = "（分發名單查無此人）";
  const AMBIGUOUS_LABEL = "（分發名單中學院不唯一）";
  const SORTED_SUFFIX = "_依學院排序";

  // Sort ranks: template colleges by 編號, then other college names, then unresolved rows.
  const UNKNOWN_RANK_BASE = COLLEGES.length;
  const UNRESOLVED_RANK_BASE = 1e6;

  const compact = (value) => (value == null ? "" : String(value).replace(/\s+/g, ""));

  function findHeaderRow(rows) {
    const limit = Math.min(rows.length, MAX_HEADER_SCAN);
    for (let r = 0; r < limit; r += 1) {
      if ((rows[r] || []).some((cell) => compact(cell) === NAME_HEADER)) return r;
    }
    return -1;
  }

  const columnOf = (row, label) => (row || []).findIndex((cell) => compact(cell) === label);

  /** → { kind: "distribution" | "roster" | "other", headerRow } */
  function classifySheet(rows) {
    const headerRow = findHeaderRow(rows);
    if (headerRow === -1) return { kind: "other", headerRow };
    const header = rows[headerRow];
    if (columnOf(header, COLLEGE_HEADER) !== -1) return { kind: "distribution", headerRow };
    if (columnOf(header, ROSTER_ID_HEADER) !== -1) return { kind: "roster", headerRow };
    return { kind: "other", headerRow };
  }

  /** 序號 may sit in a header row above 姓名 (merged down), so search them all. */
  function findSeqColumn(rows, headerRow) {
    for (let r = 0; r <= headerRow; r += 1) {
      const col = columnOf(rows[r], SEQ_HEADER);
      if (col !== -1) return col;
    }
    return -1;
  }

  /** Data rows run from below the header to the last row that has a 姓名. */
  function dataRowIndexes(rows, headerRow, nameCol) {
    let last = rows.length - 1;
    while (last > headerRow && compact((rows[last] || [])[nameCol]) === "") last -= 1;
    const indexes = [];
    for (let r = headerRow + 1; r <= last; r += 1) indexes.push(r);
    return indexes;
  }

  function makeRanker() {
    const baseOf = (college) => (college.unresolved ? UNRESOLVED_RANK_BASE : UNKNOWN_RANK_BASE);
    const keyOf = (college) => `${baseOf(college)}:${college.label}`;
    return (colleges) => {
      const firstSeen = [...new Set(colleges.filter((c) => c.index < 0).map(keyOf))];
      return (college) => (college.index >= 0 ? college.index : baseOf(college) + firstSeen.indexOf(keyOf(college)));
    };
  }

  const rankFor = makeRanker();

  /** 0 = numbered college, 1 = college outside the table, 2 = unresolved row. */
  const tierOf = (college) => (college.index >= 0 ? 0 : college.unresolved ? 2 : 1);

  /** Consecutive entries of the same rank → [{ rank, tier, no, label, count }]. */
  function groupRuns(sorted) {
    return sorted.reduce((groups, entry) => {
      const last = groups[groups.length - 1];
      if (last && last.rank === entry.rank) {
        return [...groups.slice(0, -1), { ...last, count: last.count + 1 }];
      }
      const no = entry.college.index >= 0 ? entry.college.index + 1 : null;
      const group = { rank: entry.rank, tier: tierOf(entry.college), no, label: entry.college.label, count: 1 };
      return [...groups, group];
    }, []);
  }

  /** entries: [{ rowIndex, name, college, warning }] in sheet order → stable plan. */
  function buildPlan(kind, rows, headerRow, entries, seqColumn) {
    const rankOf = rankFor(entries.map((entry) => entry.college));
    const ranked = entries.map((entry, i) => ({ ...entry, rank: rankOf(entry.college), i }));
    const sorted = [...ranked].sort((a, b) => a.rank - b.rank || a.i - b.i);

    const firstDataRow = headerRow + 1;
    const seqValue = seqColumn === -1 ? null : Number((rows[firstDataRow] || [])[seqColumn]);
    return {
      kind,
      headerRow,
      firstDataRow,
      order: sorted.map((entry) => entry.rowIndex),
      entries: sorted.map(({ name, college }) => ({ name, college })),
      seqColumn,
      seqStart: Number.isInteger(seqValue) ? seqValue : 1,
      groups: groupRuns(sorted),
      warnings: entries.map((entry) => entry.warning).filter(Boolean),
    };
  }

  function planDistributionSheet(rows) {
    const { headerRow } = classifySheet(rows);
    const header = rows[headerRow];
    const nameCol = columnOf(header, NAME_HEADER);
    const collegeCol = columnOf(header, COLLEGE_HEADER);
    const entries = dataRowIndexes(rows, headerRow, nameCol).map((rowIndex) => {
      const row = rows[rowIndex] || [];
      const name = compact(row[nameCol]);
      const college = resolveCollege(row[collegeCol]);
      const warning =
        college.index === -1
          ? `第 ${rowIndex + 1} 列「${name || "（無姓名）"}」的學院「${college.label}」不在各學院編號表中，排在最後。`
          : null;
      return { rowIndex, name, college, warning };
    });
    return buildPlan("distribution", rows, headerRow, entries, findSeqColumn(rows, headerRow));
  }

  /** 姓名 → { college, ambiguous, labels } from every 分發名單 sheet plan (any number of files). */
  function buildCollegeLookup(distributionPlans) {
    const named = distributionPlans.flatMap((plan) => plan.entries).filter(({ name }) => name);
    return named.reduce((lookup, { name, college }) => {
      const seen = lookup.get(name);
      if (!seen) return new Map(lookup).set(name, { college, ambiguous: false, labels: [college.label] });
      if (seen.labels.includes(college.label)) return lookup;
      return new Map(lookup).set(name, { ...seen, ambiguous: true, labels: [...seen.labels, college.label] });
    }, new Map());
  }

  const unresolved = (label) => ({ index: -1, label, unresolved: true });

  function rosterEntry(rowIndex, name, hit, isDuplicate) {
    const where = `第 ${rowIndex + 1} 列「${name || "（無姓名）"}」`;
    if (!hit) {
      return { rowIndex, name, college: unresolved(NOT_FOUND_LABEL), warning: `${where}在分發名單中找不到，排在最後。` };
    }
    if (hit.ambiguous) {
      const warning = `${where}在分發名單中出現在多個學院（${hit.labels.join("、")}），排在最後。`;
      return { rowIndex, name, college: unresolved(AMBIGUOUS_LABEL), warning };
    }
    if (isDuplicate) {
      // Two roster rows with one 姓名 may be two different students: never guess.
      const warning = `${where}在此工作表出現不只一次，無法以姓名確認學院，排在最後。`;
      return { rowIndex, name, college: unresolved(AMBIGUOUS_LABEL), warning };
    }
    // A college outside 各學院編號 is already warned about on the 分發名單 row.
    return { rowIndex, name, college: hit.college, warning: null };
  }

  function planRosterSheet(rows, lookup) {
    const { headerRow } = classifySheet(rows);
    const nameCol = columnOf(rows[headerRow], NAME_HEADER);
    const named = dataRowIndexes(rows, headerRow, nameCol).map((rowIndex) => ({
      rowIndex,
      name: compact((rows[rowIndex] || [])[nameCol]),
    }));
    const countOf = (name) => named.filter((row) => row.name === name).length;
    const entries = named.map(({ rowIndex, name }) =>
      rosterEntry(rowIndex, name, lookup.get(name), name !== "" && countOf(name) > 1),
    );
    return buildPlan("roster", rows, headerRow, entries, -1);
  }

  /** Plain-row version of what workbook.js does to the real sheet (used by tests). */
  function applyOrder(rows, plan) {
    const moved = plan.order.map((rowIndex, k) => {
      const row = [...rows[rowIndex]];
      if (plan.seqColumn !== -1) row[plan.seqColumn] = plan.seqStart + k;
      return row;
    });
    const end = plan.firstDataRow + plan.order.length;
    return [...rows.slice(0, plan.firstDataRow), ...moved, ...rows.slice(end)];
  }

  function sortedFileName(fileName) {
    const base = String(fileName).replace(/\.xlsx$/i, "");
    return `${base}${SORTED_SUFFIX}.xlsx`;
  }

  return {
    classifySheet,
    planDistributionSheet,
    planRosterSheet,
    buildCollegeLookup,
    applyOrder,
    sortedFileName,
  };
});
