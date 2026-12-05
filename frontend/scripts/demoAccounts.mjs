const ROLE_HEADER = "role";
const DIVIDER_CELL = /^:?-{3,}:?$/;

function readCell(cell) {
  return cell.replace(/\*\*/g, "").replace(/`/g, "").trim();
}

/**
 * Reads the Markdown table in docs/demo-accounts.md into role/email/password
 * rows. Only table lines are considered; the header and separator rows are
 * skipped.
 */
export function parseDemoAccounts(markdown) {
  const accounts = [];
  for (const line of markdown.split(/\r?\n/)) {
    if (!line.trim().startsWith("|")) continue;

    const cells = line
      .split("|")
      .slice(1, -1)
      .map(readCell);
    if (cells.length < 3) continue;

    const [role, email, password] = cells;
    if (!role || role.toLowerCase() === ROLE_HEADER || DIVIDER_CELL.test(role)) continue;
    if (!email || !password) continue;

    accounts.push({ role: role.toLowerCase(), email, password });
  }
  return accounts;
}

export function findDemoAccount(accounts, role) {
  return accounts.find((account) => account.role === role.toLowerCase());
}
