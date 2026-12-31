/* Show the SQL exactly as it ran: every space and line break stays. Only colours are added, and the type behind each column. */

const SQL_TOKENS = /--[^\n]*|'(?:[^']|'')*'|"(?:[^"]|"")*"|\d+(?:\.\d+)?|[A-Za-z_]\w*|<>|[<>!=]=|=>|::|\|\||\S/g;
const SQL_KEYWORDS = new Set(("SELECT DISTINCT FROM WHERE GROUP ORDER BY HAVING LIMIT WITH AS ON USING JOIN LEFT RIGHT FULL INNER OUTER CROSS UNION "
  + "ALL AND OR NOT IN IS NULL LIKE BETWEEN CASE WHEN THEN ELSE END ASC DESC NULLS FIRST LAST OVER PARTITION RANGE ROWS PRECEDING FOLLOWING "
  + "CURRENT ROW INTERVAL MONTH DAY FILTER WITHIN EXISTS AT VERSION TRUE FALSE").split(" "));
const DUCKDB_TYPES = { Integer: "BIGINT", String: "VARCHAR", Decimal: "DECIMAL", Float: "DOUBLE", Date: "DATE", DateTime: "TIMESTAMP", Boolean: "BOOLEAN" };

/** The words, strings and signs of the SQL, each with the space or line break before it. */
function sqlTokens(sql) {
  let end = 0;
  return [...sql.matchAll(SQL_TOKENS)].map((match) => {
    const token = { text: match[0], upper: match[0].toUpperCase(), space: sql.slice(end, match.index) };
    end = match.index + match[0].length;
    return token;
  });
}

/** What a word is, and for a column its type and meaning from the Ossie file. */
function describeToken(tokens, i, columns) {
  const { text, upper } = tokens[i], before = tokens[i - 1]?.text, after = tokens[i + 1]?.text;
  if (text.startsWith("--")) return { kind: "comment" };
  if (text.startsWith("'")) return { kind: "string" };
  if (/^\d/.test(text)) return { kind: "number" };
  if (!/^["A-Za-z_]/.test(text)) return { kind: "" };
  if (tokens[i - 1]?.upper !== "AS" && before !== "." && SQL_KEYWORDS.has(upper)) return { kind: "keyword" };
  if (after === "(" && !tokens[i + 1].space) return { kind: "function" };
  if (tokens[i - 1]?.upper === "AS" || after === ".") return { kind: "name" };
  const name = text.replace(/^"|"$/g, "");
  const table = before === "." ? tokens[i - 2].text : "";
  const matches = Object.keys(columns).filter((key) => key.split(".")[1] === name);
  const found = columns[`${table}.${name}`] || (matches.length && columns[matches[0]]);
  return found ? { kind: "column", name, ...found } : { kind: "name" };
}

/** The SQL as HTML. `columns` has a type and a meaning per "table.column". */
function sqlHtml(sql, columns, escape) {
  const hinted = new Set();
  const tokens = sqlTokens(sql);
  return tokens.map((token, i) => {
    const { space } = token;
    const { kind, name, type, meaning } = describeToken(tokens, i, columns);
    if (!kind) return space + escape(token.text);
    if (kind !== "column") return `${space}<span class="sql-${kind}">${escape(token.text)}</span>`;
    const shown = DUCKDB_TYPES[type] || type.toUpperCase();
    const hint = hinted.has(name) ? "" : `<span class="sql-hint" aria-hidden="true">${escape(shown)}</span>`; // the first time is enough
    hinted.add(name);
    return `${space}<span class="sql-column" title="${escape([shown, meaning].filter(Boolean).join(" · "))}">${escape(token.text)}</span>${hint}`;
  }).join("");
}

if (typeof module !== "undefined") module.exports = { sqlHtml, sqlTokens };
