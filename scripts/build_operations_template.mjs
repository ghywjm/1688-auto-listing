import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const workbook = Workbook.create();

const sheets = [
  {
    name: "pricing_rules",
    tableName: "PricingRulesTable",
    rows: [
      [
        "rule_id",
        "enabled",
        "priority",
        "category_id",
        "style_code",
        "begin_amount",
        "unit_price",
        "currency",
        "rule_version",
      ],
      ["ERASER-01", true, 10, 1033061, "按动橡皮擦", 1, 0.9, "CNY", "2026-07"],
      ["ERASER-01", true, 10, 1033061, "按动橡皮擦", 100, 0.82, "CNY", "2026-07"],
    ],
    widths: [18, 11, 11, 15, 22, 16, 14, 12, 16],
    numberFormats: [
      ["@", "General", "0", "0", "@", "0", "0.0000", "@", "@"],
      ["@", "General", "0", "0", "@", "0", "0.0000", "@", "@"],
    ],
  },
  {
    name: "logistics_profiles",
    tableName: "LogisticsProfilesTable",
    rows: [
      [
        "profile_id",
        "category_id",
        "style_code",
        "send_address_id",
        "freight_type",
        "freight_template_id",
        "freight_template_name",
        "enabled",
      ],
      [
        "ERASER-ZJ",
        1033061,
        "按动橡皮擦",
        90001,
        "freightTemplate",
        11864709,
        "义乌小件模板",
        true,
      ],
    ],
    widths: [18, 15, 22, 18, 20, 22, 24, 11],
    numberFormats: [["@", "0", "@", "0", "@", "0", "@", "General"]],
  },
  {
    name: "common_defaults",
    tableName: "CommonDefaultsTable",
    rows: [
      [
        "profile_id",
        "cbu_unit",
        "minimum_order",
        "online_trade",
        "inventory_reduce",
        "supply_type",
        "upshelf_time",
      ],
      ["ERASER-ZJ", "支", 1, 17410, "2", 1, "立即上架"],
    ],
    widths: [18, 14, 17, 18, 20, 16, 18],
    numberFormats: [["@", "@", "0", "0", "@", "0", "@"]],
  },
];

for (const definition of sheets) {
  const sheet = workbook.worksheets.add(definition.name);
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(1);
  const rowCount = definition.rows.length;
  const columnCount = definition.rows[0].length;
  const range = sheet.getRangeByIndexes(0, 0, rowCount, columnCount);
  range.values = definition.rows;
  const header = sheet.getRangeByIndexes(0, 0, 1, columnCount);
  header.format = {
    fill: "#0F766E",
    font: { bold: true, color: "#FFFFFF" },
    rowHeight: 28,
    verticalAlignment: "center",
  };
  const body = sheet.getRangeByIndexes(1, 0, rowCount - 1, columnCount);
  body.format = {
    fill: "#F8FAFC",
    font: { color: "#0F172A" },
    rowHeight: 24,
    verticalAlignment: "center",
  };
  body.format.numberFormat = definition.numberFormats;
  for (let index = 0; index < definition.widths.length; index += 1) {
    sheet.getRangeByIndexes(0, index, rowCount, 1).format.columnWidth =
      definition.widths[index];
  }
  const table = sheet.tables.add(
    sheet.getRangeByIndexes(0, 0, rowCount, columnCount),
    true,
    definition.tableName,
  );
  table.style = "TableStyleMedium2";
}

await fs.mkdir("config", { recursive: true });
await fs.mkdir(".spreadsheet-preview", { recursive: true });
for (const definition of sheets) {
  const preview = await workbook.render({
    sheetName: definition.name,
    autoCrop: "all",
    scale: 1.5,
    format: "png",
  });
  await fs.writeFile(
    `.spreadsheet-preview/${definition.name}.png`,
    new Uint8Array(await preview.arrayBuffer()),
  );
}

const inspection = await workbook.inspect({
  kind: "workbook,sheet,table",
  maxChars: 6000,
  tableMaxRows: 5,
  tableMaxCols: 10,
});
process.stdout.write(`${inspection.ndjson}\n`);

const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
  options: { useRegex: true, maxResults: 100 },
  summary: "运营模板公式错误扫描",
});
process.stdout.write(`${errors.ndjson}\n`);

const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save("config/operations.template.xlsx");
