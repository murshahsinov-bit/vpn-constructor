export interface D1PreparedStatement {
  bind(...values: unknown[]): D1PreparedStatement;
  first<T = Record<string, unknown>>(colName?: string): Promise<T | null>;
  all<T = Record<string, unknown>>(): Promise<{ results: T[] }>;
  run(): Promise<unknown>;
}

export interface D1Database {
  prepare(query: string): D1PreparedStatement;
  exec(query: string): Promise<unknown>;
}

export interface Env {
  LICENSE_SECRET?: string;
  ADMIN_TOKEN?: string;
  ADMIN_IDS?: string;
  BOT_TOKEN?: string;
  BOT_URL?: string;
  SUPPORT_URL?: string;
  PLAVER_MARKER?: string;
  CRYPTOBOT_TOKEN?: string;
  CRYPTO_PAY_API_TOKEN?: string;
  CRYPTOBOT_API_TOKEN?: string;
  ONEPLAT_SHOP_ID?: string;
  ONEPLAT_SECRET_KEY?: string;
  SNAPEX_API_KEY?: string;
  SNAPEX_WEBHOOK_SECRET?: string;
  ROLLYPAY_API_KEY?: string;
  ROLLYPAY_WEBHOOK_SECRET?: string;
  CF_VLESS_EMERGENCY_LINK?: string;
  CF_VLESS_EMERGENCY_LINKS?: string;
  CF_WARP_WIREGUARD_LINK?: string;
  CF_WARP_WIREGUARD_LINKS?: string;
  CUSTOM_FREE_NODES?: string;
  SUB_EXPIRE_BUTTON_LINK?: string;
  HWID_ENFORCE_SUBS?: string;
  HWID_DAILY_DEVICE_LIMIT?: string;
  TRIAL_TTL_DAYS?: string;
  GITHUB_APK_RELEASE_URL?: string;
  SNAPSHOT_URL?: string;
  SNAPSHOT_TTL_SECONDS?: string;
  PUBLIC_BASE_URL?: string;
  SUBSCRIPTION_BASE_URL?: string;
  GRAMADS_TOKEN?: string;
  SUBGRAM_API_KEY?: string;
  FLYER_API_KEY?: string;
  ADSGRAM_BLOCK_ID?: string;
  ONCLICKA_SPOT_ID?: string;
  REFERRAL_PERCENT?: string;
  MIN_PAYOUT_RUB?: string;
  DB?: D1Database;
}

export async function dbEnsure(env: Env): Promise<D1Database> {
  if (!env.DB) throw new Error("D1 binding DB is not configured");
  return env.DB;
}
