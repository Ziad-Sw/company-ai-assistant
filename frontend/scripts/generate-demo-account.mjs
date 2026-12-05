import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { findDemoAccount, parseDemoAccounts } from "./demoAccounts.mjs";

const SALES_ROLE = "sales";
const scriptDir = dirname(fileURLToPath(import.meta.url));
const docsPath = join(scriptDir, "..", "..", "docs", "demo-accounts.md");
const outputPath = join(scriptDir, "..", "features", "auth", "demoAccount.generated.ts");

function renderConfig(account) {
  return `// AUTO-GENERATED from docs/demo-accounts.md by frontend/scripts/generate-demo-account.mjs.
// Do not edit by hand: update docs/demo-accounts.md and run \`npm run generate:demo\`.
// Only the Sales demo account is exposed on the login page; Admin and HR are intentionally not surfaced.

import type { DemoAccount } from "./types";

export const SALES_DEMO_ACCOUNT: DemoAccount = {
  role: "sales",
  email: ${JSON.stringify(account.email)},
  password: ${JSON.stringify(account.password)},
};
`;
}

function main() {
  if (!existsSync(docsPath)) {
    if (existsSync(outputPath)) {
      console.warn(`[demo-account] ${docsPath} not found; keeping the committed generated file.`);
      return;
    }
    throw new Error(`[demo-account] Source of truth not found: ${docsPath}`);
  }

  const salesAccount = findDemoAccount(
    parseDemoAccounts(readFileSync(docsPath, "utf8")),
    SALES_ROLE
  );
  if (!salesAccount) {
    throw new Error(`[demo-account] No Sales row found in ${docsPath}`);
  }

  writeFileSync(outputPath, renderConfig(salesAccount), "utf8");
  console.log(`[demo-account] Wrote ${outputPath} from docs/demo-accounts.md.`);
}

main();
