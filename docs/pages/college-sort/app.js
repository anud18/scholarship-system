/* 造冊與分發名單依學院排序 — page wiring. All parsing happens in this tab; see sort.js. */
(function () {
  "use strict";

  const CS = window.CollegeSort;
  const Book = window.CollegeSortWorkbook;
  const { $, el, bindDropZone } = window.RenewalDom;

  const MAX_WARNINGS_SHOWN = 30;

  const SLOTS = Object.freeze({
    distribution: { kind: "distribution", label: "分發名單", missing: "找不到含「學院」、「姓名」欄的工作表，請確認是否為分發名單。" },
    roster: { kind: "roster", label: "造冊", missing: "找不到含「姓名」、「身分證字號」欄的工作表，請確認是否為造冊。" },
  });

  // Each loaded file: { fileName, buffer, sheets: [{ index, name, rows }] } (sheets = the ones to sort).
  let state = { distribution: null, roster: null };

  function setState(patch) {
    state = { ...state, ...patch };
  }

  function setStatus(slot, text, isError) {
    const status = $(`${slot}-status`);
    status.className = isError ? "status error" : "status";
    status.textContent = text;
  }

  async function loadFile(slot, file) {
    const { kind, missing } = SLOTS[slot];
    setStatus(slot, "讀取中…", false);
    try {
      if (!/\.xlsx$/i.test(file.name)) throw new Error("只支援 .xlsx 檔案。");
      const buffer = await file.arrayBuffer();
      const sheets = (await Book.readSheets(buffer))
        .map((sheet, index) => ({ ...sheet, index }))
        .filter((sheet) => CS.classifySheet(sheet.rows).kind === kind);
      if (sheets.length === 0) throw new Error(missing);
      setState({ [slot]: { fileName: file.name, buffer, sheets } });
      setStatus(slot, `「${file.name}」：${sheets.map((s) => `「${s.name}」`).join("、")}`, false);
    } catch (error) {
      console.error(`${slot} file`, error);
      setState({ [slot]: null });
      setStatus(slot, `無法讀取：${error.message}`, true);
    }
    render();
  }

  // ---- planning -----------------------------------------------------------

  /** → { distribution: [{ sheet, plan }] | null, roster: [...] | null } */
  function buildPlans() {
    if (!state.distribution) return { distribution: null, roster: null };
    const distribution = state.distribution.sheets.map((sheet) => ({ sheet, plan: CS.planDistributionSheet(sheet.rows) }));
    if (!state.roster) return { distribution, roster: null };
    const lookup = CS.buildCollegeLookup(distribution.map((d) => d.plan));
    const roster = state.roster.sheets.map((sheet) => ({ sheet, plan: CS.planRosterSheet(sheet.rows, lookup) }));
    return { distribution, roster };
  }

  // ---- rendering ----------------------------------------------------------

  /** One table per file: a row per college group, a count column per sorted sheet. */
  function groupTable(title, planned) {
    const labels = [];
    const rowsByLabel = new Map();
    planned.forEach(({ plan }, col) =>
      plan.groups.forEach((group) => {
        if (!rowsByLabel.has(group.label)) {
          labels.push(group.label);
          rowsByLabel.set(group.label, { no: group.no, counts: planned.map(() => 0) });
        }
        rowsByLabel.get(group.label).counts[col] = group.count;
      }),
    );
    const totals = planned.map(({ plan }) => plan.order.length);
    const numCell = (value, cls = "") => el("td", { className: `num${value === 0 ? " zero" : ""}${cls}`, text: String(value) });
    return [
      el("h3", { text: title }),
      el("div", { className: "table-wrap" }, [
        el("table", { className: "stats" }, [
          el("thead", {}, [
            el("tr", {}, [
              el("th", { className: "num", text: "編號" }),
              el("th", { text: "學院（排序後順序）" }),
              ...planned.map(({ sheet }) => el("th", { className: "num", text: sheet.name })),
            ]),
          ]),
          el("tbody", {}, labels.map((label) => {
            const row = rowsByLabel.get(label);
            return el("tr", {}, [
              el("td", { className: "num", text: row.no == null ? "" : String(row.no) }),
              el("td", { text: label }),
              ...row.counts.map((count) => numCell(count)),
            ]);
          })),
          el("tfoot", {}, [
            el("tr", {}, [el("td", {}), el("td", { text: "合計" }), ...totals.map((total) => numCell(total, " strong"))]),
          ]),
        ]),
      ]),
    ];
  }

  function renderWarnings(plans) {
    const all = [...(plans.distribution || []), ...(plans.roster || [])].flatMap(({ sheet, plan }) =>
      plan.warnings.map((text) => `${SLOTS[plan.kind].label}「${sheet.name}」${text}`),
    );
    const shown = all.slice(0, MAX_WARNINGS_SHOWN);
    const more = all.length - shown.length;
    const list = $("warnings");
    list.hidden = all.length === 0;
    const items = shown.map((text) => el("li", { text }));
    list.replaceChildren(...(more > 0 ? [...items, el("li", { text: `…另有 ${more} 則` })] : items));
  }

  function render() {
    const plans = buildPlans();
    $("results").hidden = plans.distribution === null;
    $("roster-pending").hidden = !(state.roster && !state.distribution);
    if (!plans.distribution) return;
    renderWarnings(plans);
    $("tables").replaceChildren(
      ...groupTable(`分發名單：${state.distribution.fileName}`, plans.distribution),
      ...(plans.roster ? groupTable(`造冊：${state.roster.fileName}`, plans.roster) : []),
    );
    $("download-roster").disabled = plans.roster === null;
    $("download-roster").title = plans.roster === null ? "請先上傳造冊" : "";
  }

  // ---- wiring -------------------------------------------------------------

  async function download(event, slot) {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const file = state[slot];
      const planned = buildPlans()[slot];
      const byIndex = new Map(planned.map(({ sheet, plan }) => [sheet.index, plan]));
      await Book.downloadSorted(file.buffer, byIndex, CS.sortedFileName(file.fileName));
    } catch (error) {
      console.error("export", error);
      window.alert(`匯出失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  }

  Object.keys(SLOTS).forEach((slot) =>
    bindDropZone($(`${slot}-drop`), $(`${slot}-file`), ([file]) => loadFile(slot, file)),
  );
  $("download-distribution").addEventListener("click", (event) => download(event, "distribution"));
  $("download-roster").addEventListener("click", (event) => download(event, "roster"));

  if (typeof ExcelJS === "undefined") {
    setStatus("distribution", "Excel 元件載入失敗，請檢查網路後重新整理頁面。", true);
  }
})();
