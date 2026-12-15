// Run: node --test docs/pages/college-sort/sort.test.js
// Fixtures are synthetic — never paste rows from a real 造冊 / 分發名單 (they hold PII).
const test = require("node:test");
const assert = require("node:assert/strict");
const CS = require("./sort.js");

// Same layout as the system's 分發名單 export: title, two header rows (序號 is
// merged down into the second), data from the 4th row.
const DISTRIBUTION = [
  ["115學年度博士生獎學金分發名單－測試獎學金"],
  ["序號", "基本資料", null, null, "學籍資料"],
  [null, "學院", "系所", "姓名", "學號"],
  [11, "醫學院", "甲所", "王甲", "S01"],
  [12, "人社院", "乙所", "王乙", "S02"],
  [13, "醫學院", "丙所", "王丙", "S03"],
  [14, "外太空學院", "丁所", "王丁", "S04"],
  [15, "7. 電機學院", "戊所", "王戊", "S05"],
];

// Same layout as the system's 造冊 export: one header row, no 學院 column.
const ROSTER = [
  ["身分證字號", "姓名", "帳號", "說明"],
  ["假身分證1", "王丙", "假帳號1", "a"],
  ["假身分證2", "王丁", "假帳號2", "b"],
  ["假身分證3", "陳無", "假帳號3", "c"],
  ["假身分證4", " 王 乙 ", "假帳號4", "d"],
  ["假身分證5", "王甲", "假帳號5", "e"],
];

test("classifySheet tells a 分發名單 sheet from a 造冊 sheet and skips the rest", () => {
  assert.equal(CS.classifySheet(DISTRIBUTION).kind, "distribution");
  assert.equal(CS.classifySheet(ROSTER).kind, "roster");
  assert.equal(CS.classifySheet([["造冊代碼", "ROSTER-1"], ["學年度", 115]]).kind, "other");
  assert.equal(CS.classifySheet([]).kind, "other");
});

test("planDistributionSheet sorts by 學院編號, keeps in-college order, renumbers 序號", () => {
  const plan = CS.planDistributionSheet(DISTRIBUTION);
  assert.equal(plan.firstDataRow, 3);
  // 人社院(1) → 電機學院(7) → 醫學院(16, original order 甲 then 丙) → unknown last
  assert.deepEqual(plan.order, [4, 7, 3, 5, 6]);
  assert.equal(plan.seqColumn, 0);
  assert.equal(plan.seqStart, 11);
  assert.deepEqual(
    plan.groups.map((g) => [g.no, g.label, g.count]),
    [
      [1, "人文藝術與社會學院", 1],
      [7, "電機學院", 1],
      [16, "醫學院", 2],
      [null, "外太空學院", 1],
    ],
  );
  assert.match(plan.warnings.join("\n"), /外太空學院/);
});

test("sorted rows are a permutation of the input rows", () => {
  const plan = CS.planDistributionSheet(DISTRIBUTION);
  const before = DISTRIBUTION.slice(plan.firstDataRow).map((r) => r[3]).sort();
  const after = CS.applyOrder(DISTRIBUTION, plan).slice(plan.firstDataRow).map((r) => r[3]).sort();
  assert.deepEqual(after, before);
});

test("applyOrder rewrites 序號 from the sheet's first number and leaves headers alone", () => {
  const plan = CS.planDistributionSheet(DISTRIBUTION);
  const sorted = CS.applyOrder(DISTRIBUTION, plan);
  assert.deepEqual(sorted.slice(0, 3), DISTRIBUTION.slice(0, 3));
  assert.deepEqual(sorted.slice(3).map((r) => [r[0], r[3]]), [
    [11, "王乙"],
    [12, "王戊"],
    [13, "王甲"],
    [14, "王丙"],
    [15, "王丁"],
  ]);
  assert.equal(DISTRIBUTION[3][3], "王甲", "input is not mutated");
});

test("planRosterSheet looks colleges up by 姓名 and puts unmatched names last", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.equal(plan.firstDataRow, 1);
  assert.equal(plan.seqColumn, -1);
  // 王乙(人社院) → 王甲, 王丙 (醫學院, in the sorted 分發名單's order) → 王丁 (unknown college) → 陳無 (not found)
  assert.deepEqual(plan.order, [4, 5, 1, 2, 3]);
  const { no, label, count } = plan.groups.at(-1);
  assert.deepEqual({ no, label, count }, { no: null, label: "（分發名單查無此人）", count: 1 });
  assert.match(plan.warnings.join("\n"), /第 4 列.*分發名單中找不到/);
});

test("a name listed under two different colleges is ambiguous, not guessed", () => {
  const second = [
    ...DISTRIBUTION.slice(0, 3),
    [20, "理學院", "己所", "王甲", "S99"],
  ];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION), CS.planDistributionSheet(second)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.equal(plan.order.at(-1), 5, "王甲 sorts last with the unresolved rows");
  assert.match(plan.warnings.join("\n"), /王甲.*多個學院/);
});

test("two roster rows sharing one 姓名 are not guessed into the 分發名單 student's college", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const withTwin = [...ROSTER, ["假身分證6", "王甲", "假帳號6", "f"]];
  const plan = CS.planRosterSheet(withTwin, lookup);
  assert.deepEqual(plan.order.slice(-3), [3, 5, 6], "陳無, then both 王甲 rows, in sheet order");
  assert.equal(plan.warnings.filter((w) => /王甲.*不只一次/.test(w)).length, 2);
});

test("roster colleges can come from several 分發名單 files (e.g. a 續領 list)", () => {
  const renewal = [["序號", "學院", "姓名"], [1, "理學院", "陳無"]];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION), CS.planDistributionSheet(renewal)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.equal(plan.warnings.some((w) => /陳無/.test(w)), false);
  assert.deepEqual(plan.order, [4, 3, 5, 1, 2], "理學院(5) sits between 人社院(1) and 醫學院(16)");
});

test("roster sheets get 排序學院編號 / 排序學院 / 分發名單序號 check columns", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.equal(plan.checkColumn, 4, "appended right after the last column");
  const sorted = CS.applyOrder(ROSTER, plan);
  assert.deepEqual(sorted[0].slice(4), ["排序學院編號", "排序學院", "分發名單序號"]);
  assert.deepEqual(sorted.slice(1).map((r) => [r[1].trim(), ...r.slice(4)]), [
    ["王 乙", 1, "人文藝術與社會學院", 11],
    ["王甲", 16, "醫學院", 13],
    ["王丙", 16, "醫學院", 14],
    ["王丁", null, "外太空學院", 15],
    ["陳無", null, "（分發名單查無此人）", null],
  ]);
});

test("same-college namesakes in the 分發名單 keep the college but never borrow the other student's 序號", () => {
  // Two different students named 王甲 in 醫學院 (S01 at 序號 13, S09 at 序號 15); the 造冊 has one.
  const withNamesake = [...DISTRIBUTION, [16, "醫學院", "己所", "王甲", "S09"]];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(withNamesake)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  const sorted = CS.applyOrder(ROSTER, plan);
  assert.deepEqual(sorted.slice(1).map((r) => [r[1].trim(), ...r.slice(4)]), [
    ["王 乙", 1, "人文藝術與社會學院", 11],
    ["王丙", 16, "醫學院", 14],
    ["王甲", 16, "醫學院", null],
    ["王丁", null, "外太空學院", 16],
    ["陳無", null, "（分發名單查無此人）", null],
  ]);
  assert.match(plan.warnings.join("\n"), /王甲.*同名/);
});

test("one student listed in two 分發名單 sheets (same 學號) is not treated as a namesake", () => {
  const second = [["序號", "學院", "姓名", "學號"], [1, "醫學院", "王甲", "S01"]];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION), CS.planDistributionSheet(second)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.equal(plan.warnings.some((w) => /王甲/.test(w)), false);
  const sorted = CS.applyOrder(ROSTER, plan);
  assert.deepEqual(sorted.find((r) => r[1] === "王甲").slice(4), [16, "醫學院", 13]);
});

test("a same-college namesake without a 學號 to tell them apart is also treated as a namesake", () => {
  const noIds = [["序號", "學院", "姓名"], [1, "醫學院", "王甲"]];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION), CS.planDistributionSheet(noIds)]);
  const plan = CS.planRosterSheet(ROSTER, lookup);
  assert.match(plan.warnings.join("\n"), /王甲.*同名/);
});

test("a re-uploaded sorted 造冊 is still a roster and its check columns are overwritten, not duplicated", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const once = CS.applyOrder(ROSTER, CS.planRosterSheet(ROSTER, lookup));
  assert.equal(CS.classifySheet(once).kind, "roster");
  const plan = CS.planRosterSheet(once, lookup);
  assert.equal(plan.checkColumn, 4);
  assert.deepEqual(CS.applyOrder(once, plan), once);
});

test("colleges outside the table come in the 分發名單's order in the 造冊 too", () => {
  const dist = [
    ["序號", "學院", "姓名"],
    [1, "外太空學院", "甲"],
    [2, "月球學院", "乙"],
  ];
  const roster = [
    ["身分證字號", "姓名"],
    ["假1", "乙"],
    ["假2", "甲"],
  ];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(dist)]);
  const sorted = CS.applyOrder(roster, CS.planRosterSheet(roster, lookup));
  assert.deepEqual(sorted.slice(1).map((r) => [r[1], r[4]]), [
    ["甲", 1],
    ["乙", 2],
  ]);
});

test("check columns are reused only when all three are side by side", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const once = CS.applyOrder(ROSTER, CS.planRosterSheet(ROSTER, lookup));
  const broken = once.map((row) => [...row.slice(0, 5), ...row.slice(6)]); // 排序學院 deleted
  assert.equal(CS.planRosterSheet(broken, lookup).checkColumn, 6, "fresh set after the last filled column");
});

test("columns after the check columns move with their row", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const once = CS.applyOrder(ROSTER, CS.planRosterSheet(ROSTER, lookup));
  const withNote = once.map((row, r) => [...row, r === 0 ? "備註" : `note-${row[1].trim()}`]);
  const again = CS.applyOrder(withNote, CS.planRosterSheet(withNote, lookup));
  again.slice(1).forEach((row) => assert.equal(row[7], `note-${row[1].trim()}`));
});

test("trailing empty cells do not push the check columns to the right", () => {
  const padded = ROSTER.map((row) => [...row, null, ""]);
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  assert.equal(CS.planRosterSheet(padded, lookup).checkColumn, 4);
});

test("distribution sheets get no check columns", () => {
  assert.equal(CS.planDistributionSheet(DISTRIBUTION).checkColumn, -1);
});

test("the same student on two distribution sheets under one college is not ambiguous", () => {
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION), CS.planDistributionSheet(DISTRIBUTION)]);
  assert.equal(lookup.get("王甲").college.label, "醫學院");
});

test("data stops at the last row with a 姓名; trailing notes stay put", () => {
  const withNotes = [...ROSTER, [null, null, null, null], ["備註：測試", null, null, null]];
  const lookup = CS.buildCollegeLookup([CS.planDistributionSheet(DISTRIBUTION)]);
  const plan = CS.planRosterSheet(withNotes, lookup);
  assert.equal(plan.order.length, 5);
  const sorted = CS.applyOrder(withNotes, plan);
  assert.deepEqual(sorted.slice(-2), withNotes.slice(-2));
});

test("sortedFileName appends the suffix before the extension", () => {
  assert.equal(CS.sortedFileName("造冊.xlsx"), "造冊_依學院排序.xlsx");
  assert.equal(CS.sortedFileName("分發名單 (6).XLSX"), "分發名單 (6)_依學院排序.xlsx");
});
