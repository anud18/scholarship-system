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
  // distribution holds every 分發名單 file picked together; roster holds one 造冊.
  let state = { distribution: [], roster: null };
  // Latest pick per slot; a slower, older read must not overwrite a newer one.
  let loadTokens = { distribution: 0, roster: 0 };

  function setState(patch) {
    state = { ...state, ...patch };
  }

  function setStatus(slot, text, isError) {
    const status = $(`${slot}-status`);
    status.className = isError ? "status error" : "status";
    status.textContent = text;
  }

  async function readFile(slot, file) {
    if (!/\.xlsx$/i.test(file.name)) throw new Error(`「${file.name}」不是 .xlsx 檔案。`);
    const buffer = await file.arrayBuffer();
    const sheets = (await Book.readSheets(buffer))
      .map((sheet, index) => ({ ...sheet, index }))
      .filter((sheet) => CS.classifySheet(sheet.rows).kind === SLOTS[slot].kind);
    if (sheets.length === 0) throw new Error(`「${file.name}」${SLOTS[slot].missing}`);
    return { fileName: file.name, buffer, sheets };
  }

  const describe = (loaded) => `「${loaded.fileName}」：${loaded.sheets.map((s) => `「${s.name}」`).join("、")}`;

  async function loadFiles(slot, files) {
    const token = loadTokens[slot] + 1;
    loadTokens = { ...loadTokens, [slot]: token };
    setStatus(slot, "讀取中…", false);
    try {
      const loaded = await Promise.all(files.map((file) => readFile(slot, file)));
      if (loadTokens[slot] !== token) return;
      setState({ [slot]: slot === "roster" ? loaded[0] : loaded });
      setStatus(slot, loaded.map(describe).join("；"), false);
    } catch (error) {
      if (loadTokens[slot] !== token) return;
      console.error(`${slot} file`, error);
      setState({ [slot]: slot === "roster" ? null : [] });
      setStatus(slot, `無法讀取：${error.message}`, true);
    }
    render();
  }

  // ---- planning -----------------------------------------------------------

  /** → { distribution: [{ file, planned: [{ sheet, plan }] }] | null, roster: [{ sheet, plan }] | null } */
  function buildPlans() {
    if (state.distribution.length === 0) return { distribution: null, roster: null };
    const distribution = state.distribution.map((file) => ({
      file,
      planned: file.sheets.map((sheet) => ({ sheet, plan: CS.planDistributionSheet(sheet.rows) })),
    }));
    if (!state.roster) return { distribution, roster: null };
    const lookup = CS.buildCollegeLookup(distribution.flatMap((d) => d.planned.map((p) => p.plan)));
    const roster = state.roster.sheets.map((sheet) => ({ sheet, plan: CS.planRosterSheet(sheet.rows, lookup) }));
    return { distribution, roster };
  }

  // ---- rendering ----------------------------------------------------------

  /** Union of every sheet's groups, in sorted order: numbered colleges by 編號, then the rest. */
  function groupRows(planned) {
    const byLabel = planned.reduce((acc, { plan }, col) => {
      return plan.groups.reduce((inner, group) => {
        const existing = inner.get(group.label) || { ...group, order: inner.size, counts: planned.map(() => 0) };
        const counts = existing.counts.map((count, i) => (i === col ? group.count : count));
        return new Map(inner).set(group.label, { ...existing, counts });
      }, acc);
    }, new Map());
    return [...byLabel.values()].sort((a, b) => a.tier - b.tier || (a.no ?? 0) - (b.no ?? 0) || a.order - b.order);
  }

  /** One table per file: a row per college group, a count column per sorted sheet. */
  function groupTable(title, planned) {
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
          el(
            "tbody",
            {},
            groupRows(planned).map((row) =>
              el("tr", {}, [
                el("td", { className: "num", text: row.no == null ? "" : String(row.no) }),
                el("td", { text: row.label }),
                ...row.counts.map((count) => numCell(count)),
              ]),
            ),
          ),
          el("tfoot", {}, [
            el("tr", {}, [el("td", {}), el("td", { text: "合計" }), ...totals.map((total) => numCell(total, " strong"))]),
          ]),
        ]),
      ]),
    ];
  }

  function renderWarnings(plans) {
    const planned = [...plans.distribution.flatMap((d) => d.planned), ...(plans.roster || [])];
    const all = planned.flatMap(({ sheet, plan }) =>
      plan.warnings.map((text) => `${SLOTS[plan.kind].label}「${sheet.name}」${text}`),
    );
    const shown = all.slice(0, MAX_WARNINGS_SHOWN);
    const more = all.length - shown.length;
    const items = shown.map((text) => el("li", { text }));
    const list = $("warnings");
    list.hidden = all.length === 0;
    list.replaceChildren(...(more > 0 ? [...items, el("li", { text: `…另有 ${more} 則` })] : items));
  }

  function render() {
    const plans = buildPlans();
    $("results").hidden = plans.distribution === null;
    $("roster-pending").hidden = !(state.roster && state.distribution.length === 0);
    if (!plans.distribution) return;
    renderWarnings(plans);
    $("tables").replaceChildren(
      ...plans.distribution.flatMap(({ file, planned }) => groupTable(`分發名單：${file.fileName}`, planned)),
      ...(plans.roster ? groupTable(`造冊：${state.roster.fileName}`, plans.roster) : []),
    );
    $("download-roster").disabled = plans.roster === null;
    $("download-roster").title = plans.roster === null ? "請先上傳造冊" : "";
  }

  // ---- wiring -------------------------------------------------------------

  const planMap = (planned) => new Map(planned.map(({ sheet, plan }) => [sheet.index, plan]));

  async function download(event, slot) {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const plans = buildPlans();
      const jobs =
        slot === "roster"
          ? [{ file: state.roster, planned: plans.roster }]
          : plans.distribution.map(({ file, planned }) => ({ file, planned }));
      for (const { file, planned } of jobs) {
        await Book.downloadSorted(file.buffer, planMap(planned), CS.sortedFileName(file.fileName));
      }
    } catch (error) {
      console.error("export", error);
      window.alert(`匯出失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  }

  Object.keys(SLOTS).forEach((slot) => bindDropZone($(`${slot}-drop`), $(`${slot}-file`), (files) => loadFiles(slot, files)));
  $("download-distribution").addEventListener("click", (event) => download(event, "distribution"));
  $("download-roster").addEventListener("click", (event) => download(event, "roster"));

  if (typeof ExcelJS === "undefined") {
    setStatus("distribution", "Excel 元件載入失敗，請檢查網路後重新整理頁面。", true);
  }
})();
