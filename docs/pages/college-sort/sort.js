/*
 * 造冊 / 分發名單 依學院排序 — pure ordering logic (no DOM, no network).
 *
 * Works on a sheet as plain rows (arrays of cell values). A 分發名單 sheet
 * has a 學院 column; a 造冊 sheet does not, so its rows get their college by
 * looking the student's 姓名 up in the 分發名單. Rows are ordered by the
 * office's 各學院編號 (ApplicantStats.COLLEGES); within a college a 分發名單
 * keeps its own order and a 造冊 follows the sorted 分發名單's order, so the
 * two files line up row for row. Colleges outside that table come next, then
 * rows whose college cannot be determined. 造冊 sheets also get check
 * columns (排序學院編號 / 排序學院 / 分發名單序號) so the order can be
 * verified in Excel. A plan only lists the new row order and those values —
 * workbook.js moves the actual cells so the file keeps its formatting.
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
  const STUDENT_ID_HEADER = "學號";
  const SEQ_HEADER = "序號";
  const NOT_FOUND_LABEL = "（分發名單查無此人）";
  const AMBIGUOUS_LABEL = "（分發名單中學院不唯一）";
  const SORTED_SUFFIX = "_依學院排序";
  const CHECK_HEADERS = Object.freeze(["排序學院編號", "排序學院", "分發名單序號"]);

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

  /**
   * entries: [{ rowIndex, name, college, warning, position?, distSeq? }] in sheet
   * order → plan. Within a college, entries with a 分發名單 position follow it;
   * the rest keep sheet order after them.
   */
  function buildPlan(kind, rows, headerRow, entries, seqColumn, checkColumn) {
    const unplaced = (i) => Number.MAX_SAFE_INTEGER - entries.length + i;
    const placed = entries.map((entry, i) => ({ ...entry, within: entry.position == null ? unplaced(i) : entry.position }));
    // Colleges outside the table rank by first appearance in 分發名單 order, so a 造冊 matches it.
    const rankOf = rankFor([...placed].sort((a, b) => a.within - b.within).map((entry) => entry.college));
    const ranked = placed.map((entry) => ({ ...entry, rank: rankOf(entry.college) }));
    const sorted = [...ranked].sort((a, b) => a.rank - b.rank || a.within - b.within);

    const firstDataRow = headerRow + 1;
    const seqValue = seqColumn === -1 ? null : Number((rows[firstDataRow] || [])[seqColumn]);
    const seqStart = Number.isInteger(seqValue) ? seqValue : 1;
    const hasCheck = checkColumn !== -1;
    return {
      kind,
      headerRow,
      firstDataRow,
      order: sorted.map((entry) => entry.rowIndex),
      entries: sorted.map(({ name, college, studentId }, k) => ({
        name,
        college,
        studentId: studentId || null,
        seq: seqColumn === -1 ? null : seqStart + k,
      })),
      seqColumn,
      seqStart,
      checkColumn,
      checkHeaders: hasCheck ? CHECK_HEADERS : [],
      checkValues: hasCheck
        ? sorted.map(({ college, distSeq }) => [
            college.index >= 0 ? college.index + 1 : null,
            college.label,
            distSeq == null ? null : distSeq,
          ])
        : [],
      groups: groupRuns(sorted),
      warnings: entries.map((entry) => entry.warning).filter(Boolean),
    };
  }

  function planDistributionSheet(rows) {
    const { headerRow } = classifySheet(rows);
    const header = rows[headerRow];
    const nameCol = columnOf(header, NAME_HEADER);
    const collegeCol = columnOf(header, COLLEGE_HEADER);
    const idCol = columnOf(header, STUDENT_ID_HEADER);
    const entries = dataRowIndexes(rows, headerRow, nameCol).map((rowIndex) => {
      const row = rows[rowIndex] || [];
      const name = compact(row[nameCol]);
      const studentId = idCol === -1 ? null : compact(row[idCol]) || null;
      const college = resolveCollege(row[collegeCol]);
      const warning =
        college.index === -1
          ? `第 ${rowIndex + 1} 列「${name || "（無姓名）"}」的學院「${college.label}」不在各學院編號表中，排在最後。`
          : null;
      return { rowIndex, name, college, studentId, warning };
    });
    return buildPlan("distribution", rows, headerRow, entries, findSeqColumn(rows, headerRow), -1);
  }

  /**
   * 姓名 → { college, position, seq, studentId, ambiguous, namesake, labels } from
   * every 分發名單 sheet plan (any number of files, in upload order). position is
   * the student's place across the sorted 分發名單 sheets; seq is their renumbered
   * 序號. ambiguous: the name appears under more than one college. namesake: it
   * appears twice in one college and no matching 學號 shows it is the same student,
   * so position/seq cannot be attributed (the 造冊 has no 學號 to tell them apart).
   */
  function buildCollegeLookup(distributionPlans) {
    const named = distributionPlans
      .flatMap((plan) => plan.entries)
      .map((entry, position) => ({ ...entry, position }))
      .filter(({ name }) => name);
    return named.reduce((lookup, { name, college, position, seq, studentId }) => {
      const seen = lookup.get(name);
      if (!seen) {
        const first = { college, position, seq, studentId, ambiguous: false, namesake: false, labels: [college.label] };
        return new Map(lookup).set(name, first);
      }
      if (!seen.labels.includes(college.label)) {
        return new Map(lookup).set(name, { ...seen, ambiguous: true, labels: [...seen.labels, college.label] });
      }
      const sameStudent = studentId != null && studentId === seen.studentId;
      return sameStudent ? lookup : new Map(lookup).set(name, { ...seen, namesake: true });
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
    if (hit.namesake) {
      // The college is certain, but which namesake's 分發名單 place is not: keep the
      // row in its college, after the matched rows, with no 分發名單序號.
      const warning = `${where}在分發名單同一學院有同名者，無法確認分發名單序號，排在該學院最後。`;
      return { rowIndex, name, college: hit.college, warning };
    }
    // A college outside 各學院編號 is already warned about on the 分發名單 row.
    return { rowIndex, name, college: hit.college, warning: null, position: hit.position, distSeq: hit.seq };
  }

  const filledWidth = (row) => (row || []).reduce((width, cell, c) => (compact(cell) === "" ? width : c + 1), 0);

  /**
   * Reuse the check columns of an already-sorted 造冊 when all three are still
   * side by side; otherwise append a fresh set after the last filled column.
   */
  function checkColumnOf(rows, headerRow) {
    const header = rows[headerRow] || [];
    const existing = columnOf(header, CHECK_HEADERS[0]);
    const intact = existing !== -1 && CHECK_HEADERS.every((label, i) => compact(header[existing + i]) === label);
    if (intact) return existing;
    return rows.reduce((width, row) => Math.max(width, filledWidth(row)), 0);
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
    return buildPlan("roster", rows, headerRow, entries, -1, checkColumnOf(rows, headerRow));
  }

  /** Plain-row version of what workbook.js does to the real sheet (used by tests). */
  function applyOrder(rows, plan) {
    const at = plan.checkColumn;
    const withCheck = (row, values) =>
      at === -1 ? row : [...row.slice(0, at), ...values, ...row.slice(at + values.length)];
    const moved = plan.order.map((rowIndex, k) => {
      const row = [...rows[rowIndex]];
      if (plan.seqColumn !== -1) row[plan.seqColumn] = plan.seqStart + k;
      return withCheck(row, plan.checkValues[k] || []);
    });
    const end = plan.firstDataRow + plan.order.length;
    const head = rows.slice(0, plan.firstDataRow);
    const header = withCheck([...head[plan.headerRow]], plan.checkHeaders);
    return [...head.slice(0, plan.headerRow), header, ...head.slice(plan.headerRow + 1), ...moved, ...rows.slice(end)];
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
