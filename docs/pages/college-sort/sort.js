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
    const firstSeen = new Map();
    return (college) => {
      if (college.index >= 0) return college.index;
      const base = college.unresolved ? UNRESOLVED_RANK_BASE : UNKNOWN_RANK_BASE;
      const key = `${base}:${college.label}`;
      if (!firstSeen.has(key)) firstSeen.set(key, firstSeen.size);
      return base + firstSeen.get(key);
    };
  }

  /** entries: [{ rowIndex, name, college }] in sheet order → stable plan. */
  function buildPlan(kind, rows, headerRow, entries, seqColumn, warnings) {
    const rankOf = makeRanker();
    const ranked = entries.map((entry, i) => ({ ...entry, rank: rankOf(entry.college), i }));
    const sorted = [...ranked].sort((a, b) => a.rank - b.rank || a.i - b.i);

    const groups = [];
    sorted.forEach((entry) => {
      const last = groups[groups.length - 1];
      if (last && last.rank === entry.rank) {
        last.count += 1;
        return;
      }
      const no = entry.college.index >= 0 ? entry.college.index + 1 : null;
      groups.push({ rank: entry.rank, no, label: entry.college.label, count: 1 });
    });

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
      groups: groups.map(({ no, label, count }) => ({ no, label, count })),
      warnings,
    };
  }

  function planDistributionSheet(rows) {
    const { headerRow } = classifySheet(rows);
    const header = rows[headerRow];
    const nameCol = columnOf(header, NAME_HEADER);
    const collegeCol = columnOf(header, COLLEGE_HEADER);
    const warnings = [];
    const entries = dataRowIndexes(rows, headerRow, nameCol).map((rowIndex) => {
      const row = rows[rowIndex] || [];
      const name = compact(row[nameCol]);
      const college = resolveCollege(row[collegeCol]);
      if (college.index === -1) {
        warnings.push(`第 ${rowIndex + 1} 列「${name || "（無姓名）"}」的學院「${college.label}」不在各學院編號表中，排在最後。`);
      }
      return { rowIndex, name, college };
    });
    return buildPlan("distribution", rows, headerRow, entries, findSeqColumn(rows, headerRow), warnings);
  }

  /** 姓名 → { college, ambiguous } from every 分發名單 sheet plan. */
  function buildCollegeLookup(distributionPlans) {
    const lookup = new Map();
    distributionPlans.forEach((plan) =>
      plan.entries.forEach(({ name, college }) => {
        if (!name) return;
        const seen = lookup.get(name);
        if (!seen) lookup.set(name, { college, ambiguous: false, labels: [college.label] });
        else if (!seen.labels.includes(college.label)) {
          lookup.set(name, { ...seen, ambiguous: true, labels: [...seen.labels, college.label] });
        }
      }),
    );
    return lookup;
  }

  function planRosterSheet(rows, lookup) {
    const { headerRow } = classifySheet(rows);
    const nameCol = columnOf(rows[headerRow], NAME_HEADER);
    const warnings = [];
    const entries = dataRowIndexes(rows, headerRow, nameCol).map((rowIndex) => {
      const name = compact((rows[rowIndex] || [])[nameCol]);
      const hit = lookup.get(name);
      const where = `第 ${rowIndex + 1} 列「${name || "（無姓名）"}」`;
      if (!hit) {
        warnings.push(`${where}在分發名單中找不到，排在最後。`);
        return { rowIndex, name, college: { index: -1, label: NOT_FOUND_LABEL, unresolved: true } };
      }
      if (hit.ambiguous) {
        warnings.push(`${where}在分發名單中出現在多個學院（${hit.labels.join("、")}），排在最後。`);
        return { rowIndex, name, college: { index: -1, label: AMBIGUOUS_LABEL, unresolved: true } };
      }
      // A college outside 各學院編號 is already warned about on the 分發名單 row.
      return { rowIndex, name, college: hit.college };
    });
    return buildPlan("roster", rows, headerRow, entries, -1, warnings);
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
