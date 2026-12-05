import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { findDemoAccount, parseDemoAccounts } from "./demoAccounts.mjs";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const docsPath = join(scriptDir, "..", "..", "docs", "demo-accounts.md");
const generatedPath = join(scriptDir, "..", "features", "auth", "demoAccount.generated.ts");

const fixture = [
  "| Role | Email | Password | Access |",
  "|---|---|---|---|",
  "| **Admin** | `admin@example.test` | `admin-pass` | all |",
  "| **Sales** | `sales@example.test` | `sales-pass` | some |",
  "| **HR** | `hr@example.test` | `hr-pass` | one |",
].join("\n");

test("the Sales row is parsed with its email and password", () => {
  const sales = findDemoAccount(parseDemoAccounts(fixture), "sales");

  assert.deepEqual(sales, {
    role: "sales",
    email: "sales@example.test",
    password: "sales-pass",
  });
});

test("the generated config matches the Sales row in docs/demo-accounts.md", () => {
  const sales = findDemoAccount(parseDemoAccounts(readFileSync(docsPath, "utf8")), "sales");
  assert.ok(sales, "docs/demo-accounts.md must contain a Sales row");

  const generated = readFileSync(generatedPath, "utf8");
  assert.ok(generated.includes(JSON.stringify(sales.email)), "generated email is stale");
  assert.ok(generated.includes(JSON.stringify(sales.password)), "generated password is stale");
});

test("the generated config does not surface Admin or HR emails", () => {
  const generated = readFileSync(generatedPath, "utf8");
  const otherAccounts = parseDemoAccounts(readFileSync(docsPath, "utf8")).filter(
    (account) => account.role !== "sales"
  );

  for (const account of otherAccounts) {
    assert.ok(!generated.includes(account.email), `generated config leaked ${account.role} email`);
  }
});
