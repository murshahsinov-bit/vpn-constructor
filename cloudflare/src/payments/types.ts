export type PaymentMethod = "sbp" | "card" | "crypto" | "stars";

export type PayCreateRequest = {
  plan_id: string;
  method: PaymentMethod;
  user_id: string;
  initData?: string;
  origin?: string;
};

export type PayCreateResult = {
  ok: boolean;
  payment_url?: string;
  qr_data?: string;
  provider_brand: "TASKO VPN";
  provider?: string;
  transaction_id?: string;
  error?: string;
  detail?: string;
};

export type PlanDef = {
  id: string;
  title: string;
  days: number;
  price_rub: number;
  price_stars: number;
  yoomoney_target: string;
};

export type ProviderCreateInput = {
  env: any;
  plan: PlanDef;
  method: PaymentMethod;
  userId: string;
  orderId: string;
  amountRub: number;
  description: string;
  origin?: string;
};

export type ProviderCreateResult = {
  ok: boolean;
  paymentUrl?: string;
  qrData?: string;
  transactionId?: string;
  provider: string;
  raw?: unknown;
  error?: string;
  detail?: string;
};

export type WebhookHandleResult = {
  ok: boolean;
  status: number;
  body: unknown;
};

export interface PaymentProvider {
  name: string;
  supports(method: PaymentMethod): boolean;
  create(input: ProviderCreateInput): Promise<ProviderCreateResult>;
}
