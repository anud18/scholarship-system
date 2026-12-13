/*
 * 造冊 / 分發名單 依學院排序 — ExcelJS glue. Reads the uploaded .xlsx as
 * plain rows for sort.js, then moves each data row's cells (value, style,
 * height) into the planned order on a fresh copy of the workbook, so
 * the download keeps the original formatting, merged headers, freeze panes
 * and untouched sheets (e.g. 造冊資訊).
 */
(function () {
  "use strict";

  const XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  const CHECK_WIDTHS = Object.freeze([14, 22, 14]);
  const VISUAL_STYLE_KEYS = Object.freeze(["font", "border", "fill", "alignment"]);

  /** ExcelJS cell value → the plain value sort.js compares. */
  function plainValue(value) {
    if (value == null || typeof value !== "object" || value instanceof Date) return value;
    if (Array.isArray(value.richText)) return value.richText.map((part) => part.text).join("");
    if ("text" in value) return value.text; // hyperlink
    if ("result" in value) return value.result; // formula
    if ("error" in value) return value.error;
    return String(value);
  }

  const isFormula = (value) =>
    value != null && typeof value === "object" && ("formula" in value || "sharedFormula" in value);

  function sheetRows(worksheet) {
    const rows = [];
    for (let r = 1; r <= worksheet.rowCount; r += 1) {
      const row = worksheet.getRow(r);
      const values = [];
      for (let c = 1; c <= worksheet.columnCount; c += 1) values.push(plainValue(row.getCell(c).value));
      rows.push(values);
    }
    return rows;
  }

  async function loadWorkbook(buffer) {
    const workbook = new ExcelJS.Workbook();
    await workbook.xlsx.load(buffer);
    return workbook;
  }

  /** → [{ name, rows }] for every worksheet, in workbook order. */
  async function readSheets(buffer) {
    const workbook = await loadWorkbook(buffer);
    return workbook.worksheets.map((worksheet) => ({ name: worksheet.name, rows: sheetRows(worksheet) }));
  }

  function rangeRows(range) {
    const rowsOf = (address) => Number(/\d+$/.exec(address)[0]);
    const [start, end = start] = range.split(":");
    return [rowsOf(start), rowsOf(end)];
  }

  function assertNoMergesInData(worksheet, firstRow, lastRow) {
    const overlapping = (worksheet.model.merges || []).find((range) => {
      const [top, bottom] = rangeRows(range);
      return bottom >= firstRow && top <= lastRow;
    });
    if (overlapping) {
      throw new Error(`工作表「${worksheet.name}」的資料列含合併儲存格（${overlapping}），無法安全排序。`);
    }
  }

  function snapshotRow(worksheet, rowNumber, width) {
    const row = worksheet.getRow(rowNumber);
    const cells = [];
    for (let c = 1; c <= width; c += 1) {
      const cell = row.getCell(c);
      if (cell.note) {
        throw new Error(`工作表「${worksheet.name}」第 ${rowNumber} 列含儲存格註解，無法安全排序。`);
      }
      // Moved formulas would keep pointing at their old rows.
      if (isFormula(cell.value)) {
        throw new Error(`工作表「${worksheet.name}」${cell.address} 含公式，無法安全排序；請先將公式轉為數值。`);
      }
      cells.push({ value: cell.value, style: structuredClone(cell.style || {}) });
    }
    return { height: row.height, hidden: row.hidden, cells };
  }

  const fingerprint = (snapshot, skipCol) =>
    JSON.stringify(snapshot.cells.filter((_, c) => c !== skipCol).map((cell) => plainValue(cell.value)));

  /**
   * Write one check cell, looking like the row's last data cell. Only the visual
   * style is copied: a date/custom number format would garble 編號 and 序號.
   */
  function writeCheckCell(row, col, value, styleSource) {
    const source = structuredClone(styleSource.style || {});
    const cell = row.getCell(col);
    cell.value = value;
    cell.style = Object.fromEntries(VISUAL_STYLE_KEYS.filter((key) => source[key]).map((key) => [key, source[key]]));
  }

  /** 排序學院編號 / 排序學院 / 分發名單序號 so the new order can be checked in Excel. */
  function writeCheckColumns(worksheet, plan) {
    if (plan.checkColumn === -1 || plan.checkColumn === 0) return;
    const lastDataCol = plan.checkColumn; // 1-based index of the column just before the check block
    const header = worksheet.getRow(plan.headerRow + 1);
    plan.checkHeaders.forEach((label, i) => {
      const col = plan.checkColumn + 1 + i;
      writeCheckCell(header, col, label, header.getCell(lastDataCol));
      const column = worksheet.getColumn(col);
      if (!column.width) column.width = CHECK_WIDTHS[i];
    });
    plan.checkValues.forEach((values, k) => {
      const row = worksheet.getRow(plan.firstDataRow + 1 + k);
      values.forEach((value, i) => writeCheckCell(row, plan.checkColumn + 1 + i, value, row.getCell(lastDataCol)));
    });
  }

  /** Rewrite the data rows of one worksheet in plan.order (0-based row indexes). */
  function reorderWorksheet(worksheet, plan) {
    const firstRow = plan.firstDataRow + 1;
    const lastRow = plan.firstDataRow + plan.order.length;
    if (plan.order.length === 0) return;
    assertNoMergesInData(worksheet, firstRow, lastRow);

    // Move every column (incl. old check columns and anything after them); the
    // check columns are overwritten afterwards.
    const width = worksheet.columnCount;
    const before = plan.order.map((rowIndex) => snapshotRow(worksheet, rowIndex + 1, width));
    before.forEach((snapshot, k) => {
      const row = worksheet.getRow(firstRow + k);
      row.height = snapshot.height;
      row.hidden = snapshot.hidden;
      snapshot.cells.forEach((source, c) => {
        const cell = row.getCell(c + 1);
        cell.value = c === plan.seqColumn ? plan.seqStart + k : source.value;
        cell.style = source.style;
      });
    });

    // Every original row must still be there exactly once (序號 aside).
    const key = (snapshots) => snapshots.map((s) => fingerprint(s, plan.seqColumn)).sort().join("\n");
    const after = plan.order.map((_, k) => snapshotRow(worksheet, firstRow + k, width));
    if (key(after) !== key(before)) {
      throw new Error(`工作表「${worksheet.name}」排序後資料不一致，已停止匯出。`);
    }
    writeCheckColumns(worksheet, plan);
  }

  /** plans: Map<worksheet index, plan>. Downloads a sorted copy of the original file. */
  async function downloadSorted(buffer, plans, fileName) {
    const workbook = await loadWorkbook(buffer);
    plans.forEach((plan, index) => reorderWorksheet(workbook.worksheets[index], plan));
    const output = await workbook.xlsx.writeBuffer();
    window.RenewalDom.saveBlob(new Blob([output], { type: XLSX_MIME }), fileName);
  }

  window.CollegeSortWorkbook = { readSheets, downloadSorted };
})();
