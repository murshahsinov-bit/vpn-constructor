import { createHmac, createHash } from "node:crypto";

// Simulate CryptoBot signature: HMAC-SHA256 of raw body, key = SHA-256(apiToken)
function computeCryptoBotSignature(rawBody: string, token: string): string {
  const secretHash = createHash("sha256").update(token, "utf8").digest(); // 32 bytes
  const mac = createHmac("sha256", secretHash).update(rawBody, "utf8").digest("hex");
  return mac;
}

const token = "TEST_CRYPTOPAY_TOKEN_123";
const rawBody = JSON.stringify({ update_type: "invoice_paid", payload: { invoice_id: "1", status: "paid" } });

const sig = computeCryptoBotSignature(rawBody, token);

// Valid signature must match
if (computeCryptoBotSignature(rawBody, token) !== sig) {
  throw new Error("Signature computation not deterministic");
}

// Tampered body must not match
const badSig = computeCryptoBotSignature(rawBody + "x", token);
if (badSig === sig) {
  throw new Error("Tampered body produced same signature (unexpected)");
}

// Wrong token must not match
const wrongSig = computeCryptoBotSignature(rawBody, token + "x");
if (wrongSig === sig) {
  throw new Error("Wrong token produced same signature (unexpected)");
}

console.log("OK: CryptoBot signature HMAC-SHA256(raw, SHA256(token)) logic verified");
