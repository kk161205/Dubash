export type Language = "Hindi" | "English";
// The user may write and hear any of these. Suppliers are spoken to in Hindi or English.
export const USER_LANGUAGES = [
  "Hindi",
  "English",
  "Bengali",
  "Gujarati",
  "Kannada",
  "Malayalam",
  "Marathi",
  "Odia",
  "Punjabi",
  "Tamil",
  "Telugu",
] as const;
export type UserLanguage = (typeof USER_LANGUAGES)[number];
export type Job = "buy" | "repair";
export type Supplier = { name: string; language: Language | null };
export type Plan = {
  job: Job;
  item: string | null;
  quantity: number | null;
  needed_by: string | null;
  max_price_rupees: string | null;
  place: string | null;
  user_language: UserLanguage;
  shareable_facts: string[];
  missing: string[];
};
/** A real business from the web. */
export type Found = {
  name: string;
  phone: string;
  area: string | null;
  known_for: string | null;
  source: string;
  site: string;
};
export type Turn = {
  speaker: "dubash" | "supplier";
  language: string | null;
  heard_text: string;
  interrupted: boolean | number;
};
export type Offer = {
  id: string;
  price_paise: number | null;
  quantity: number | null;
  delivery_date: string | null;
  confirmed: number;
  final: number;
  // What it includes, only for a first call. "missing" says which needs it does not meet.
  terms?: Terms;
  all_in_paise?: number;
  all_in_total_paise?: number;
  missing?: string[];
};
export type Terms = {
  gst: "included" | "extra" | "none" | null;
  gst_percent: number | null;
  bill: boolean | null;
  delivery: "included" | "extra" | "none" | null;
  delivery_paise: number | null;
  delivery_percent: number | null;
  warranty_months: number | null;
  brand: string | null;
};
export type Conversation = {
  id: string;
  supplier: string;
  kind: "quote" | "confirm";
  state: "live" | "finished" | "interrupted";
  outcome: string | null;
  best_time: string | null;
  wants_person: string | null;
  has_recording: boolean;
  waits_for_you: boolean;
  proof: { words: string; from_seconds: number; to_seconds: number } | null;
  problem: string | null;
  turns: Turn[];
  offer: Offer | null;
  // Every price it gave, in order.
  prices: number[];
  moves: { move: string; rival_price_paise: number | null }[];
  // Real offers from others that Dubash really spoke about.
  rivals_told: number[];
};
export type Shop = {
  id: string;
  name: string;
  phone: string;
  area: string | null;
  source: string;
  // The directory that forwards the number, such as IndiaMART.
  through: string | null;
  // Opens WhatsApp with the enquiry filled in. Null for a landline.
  whatsapp: string | null;
};
export type RealQuote = {
  shop_id: string;
  shop: string;
  price_paise: number | null;
  all_in_paise: number | null;
  all_in_total_paise: number | null;
  cost_is_known: boolean;
  delivery_date: string | null;
  terms: Terms;
  missing: string[];
  // The shop's own words, oldest first.
  words: string[];
  // For the user to send. Null when there is nothing left to ask.
  next_message: string | null;
  next_whatsapp: string | null;
  go_ahead: string | null;
  go_ahead_whatsapp: string | null;
};
export type Order = {
  title: string;
  practice: boolean;
  // The supplier has said yes to it again.
  agreed: boolean;
  lines: { name: string; value: string }[];
  text: string;
};
export type Task = {
  id: string;
  shops: Shop[];
  // Only for real shops, without practice suppliers.
  real: boolean;
  state: string;
  job: Job;
  item: string;
  quantity: number;
  // "kg", for a thing that is not sold by the piece.
  unit?: string | null;
  needed_by: string;
  must_have: string[];
  // A message for real shops, which the user sends. It never holds the highest price.
  enquiry: string;
  // Real shops that answered, the best first. Never mix them with the practice offers.
  real_quotes: RealQuote[];
  // Hidden while someone plays the shopkeeper, and null if the user named none.
  max_price_paise: number | null;
  game: { cost_paise: number } | null;
  user_language: UserLanguage;
  conversations: Conversation[];
  follow_ups: { supplier: string; due_at: string; state: "waiting" | "missed" }[];
  good_offers: string[];
  closest_offer: string | null;
  report: string | null;
  report_language: string | null;
};
export type Status = {
  sarvam_key_set: boolean;
  voice_agent_set: boolean;
  live_voice_enabled: boolean;
  can_search: boolean;
  can_call: boolean;
  public_demo: boolean;
};
export type Credits = {
  spent_today_paise: number;
  budget_paise: number;
  spent_total_paise: number;
  total_budget_paise: number;
};

declare global {
  interface Window {
    pywebview?: {
      api: {
        come_back: () => Promise<void>;
        rest: () => Promise<void>;
        details: (task: string) => Promise<void>;
      };
    };
    dubashListen?: () => void;
  }
}

export async function call(path: string, body?: unknown, method?: string): Promise<Response> {
  const form = body instanceof FormData;
  const reply = await fetch(`/api${path}`, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: body === undefined || form ? undefined : { "Content-Type": "application/json" },
    body: body === undefined || form ? body : JSON.stringify(body),
  }).catch(() => {
    throw new Error("Dubash is not answering. Wait a minute, then try again.");
  });
  if (reply.ok) return reply;
  const detail = (await reply.json().catch(() => ({}))).detail;
  throw new Error(
    typeof detail === "string"
      ? detail
      : reply.status === 422
        ? "Some details are missing or not valid."
        : `The server answered ${reply.status}.`,
  );
}

export const read = async <T>(path: string, body?: unknown): Promise<T> =>
  (await call(path, body)).json();

export const rupees = (paise: number) =>
  (paise / 100).toLocaleString("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: paise % 100 ? 2 : 0,
  });

export const clock = (moment: string) =>
  new Date(moment).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });

export const day = (date: string) =>
  new Date(`${date}T00:00`).toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
