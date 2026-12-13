import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname || ".", "..");

// Check migration file exists and has required tables
const migPath = resolve(root, "cloudflare/migrations/0012_payments_security.sql");
const mig = readFileSync(migPath, "utf8");

if (!mig.includes("processed_payments")) {
  throw new Error("0012_payments_security.sql missing processed_payments table");
}
if (!mig.includes("payments_log")) {
  throw new Error("0012_payments_security.sql missing payments_log table");
}
if (!mig.includes("provider_payment_id")) {
  throw new Error("0012_payments_security.sql missing provider_payment_id column");
}
if (!mig.includes("idx_payments_log_provider_payment")) {
  throw new Error("0012_payments_security.sql missing unique index idx_payments_log_provider_payment");
}
console.log("OK: payments security migration checks passed");

// Check worker.ts has key security patterns
const workerPath = resolve(root, "cloudflare/worker.ts");
const worker = readFileSync(workerPath, "utf8");

if (!worker.includes("INSERT OR IGNORE INTO processed_payments")) {
  throw new Error("worker.ts missing idempotency INSERT OR IGNORE into processed_payments");
}
if (!worker.includes("changes") && !worker.includes("changed")) {
  throw new Error("worker.ts missing idempotency change check after processed_payments insert");
}

if (!worker.includes("verifyCryptoBotWebhookSignature")) {
  throw new Error("worker.ts missing verifyCryptoBotWebhookSignature call");
}
if (!worker.includes('error: "invalid_signature"')) {
  throw new Error("worker.ts missing invalid_signature 403 response for CryptoBot webhook");
}
if (!worker.includes("getInvoices")) {
  throw new Error("worker.ts missing CryptoBot getInvoices recheck");
}
if (!worker.includes("refundStarPayment")) {
  throw new Error("worker.ts missing refundStarPayment call in admin refund flow");
}
if (!worker.includes("payments_log")) {
  throw new Error("worker.ts missing payments_log writes");
}

console.log("OK: payments security worker pattern checks passed");
