export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export type Profile = {
  city: string | null;
  address: string | null;
  lat: number | null;
  lng: number | null;
  diet: Diet | null;
  allergens: string[];
  budget: number | null;
  revision: number;
};
export type User = { id: string; email: string };
export type Dish = {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  unit_price_paise: number;
  prep_minutes: number;
  rating: number;
  eta_minutes: number | null;
  eta_is_estimated: boolean;
};
export type Restaurant = {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  is_open: boolean;
  open_hours: string;
};
export type Match = Restaurant & {
  eligible_dishes: Dish[];
  matched_dish_count: number;
  min_price_paise: number;
  min_eta_minutes: number;
};
export type Search = { restaurants: Match[]; next_cursor: string | null };
export type Menu = { restaurant: Restaurant; dishes: Dish[]; next_cursor: string | null };
export type CartLine = { dish: Dish; quantity: number; line_total_paise: number };
export type Cart = {
  id: string;
  version: number;
  restaurant_id: string | null;
  items: CartLine[];
  total_paise: number;
  currency: "INR";
  eta_minutes: number | null;
  eta_is_estimated: boolean;
  constraints: {
    max_total_paise: number | null;
    effective_max_total_paise: number | null;
    approved_budget_paise: number | null;
    diet: Diet | null;
    exclude_allergens: string[];
    max_eta_minutes: number | null;
    min_spice: number | null;
    max_spice: number | null;
    quantity_targets: { dish_id: string; quantity: number }[];
  };
  warnings: { code: string; message: string }[];
};
export type CartControl =
  | { operation: "add" | "remove"; dish_id: string }
  | { operation: "switch_restaurant"; dish_id: string; expected_cart_version: number }
  | { operation: "quantity"; dish_id: string; quantity: number }
  | { operation: "clear" | "review" }
  | { operation: "budget"; new_limit_paise: number };
export type Stage = "approve" | "high_value" | "budget" | "switch_restaurant";
export type Pending = {
  reference: string;
  stage: Stage;
  cart: Cart;
  total_paise: number;
  expires_at: string;
  requires_extra_confirmation: boolean;
  switch_candidate?: Recommendation | null;
  switch_quantity?: number | null;
};
export type Recommendation = { restaurant: string; dish: Dish; reason?: string | null };
export type RestaurantRecommendation = { restaurant: Match; reason: string };
export type OrderStatus =
  "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";
export type Order = {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  city: string;
  total_paise: number;
  currency: "INR";
  status: OrderStatus;
  placed_at: string;
  estimated_delivery_at: string;
  eta_minutes: number;
  eta_is_estimated: boolean;
  simulation_mode: "standard" | "accelerated";
  items: {
    dish_id: string;
    name: string;
    quantity: number;
    unit_price_paise: number;
    line_total_paise: number;
  }[];
  events: { status: OrderStatus; effective_at: string; reason: string | null }[];
};
export type Orders = { orders: Order[]; next_offset: number | null };
export type Conversation = { id: string; revision: number; updated_at: string };
export type Message = {
  role: "user" | "assistant";
  text: string;
  artifacts?: {
    recommendations: Recommendation[];
    restaurants?: RestaurantRecommendation[];
    activity: Activity[];
    cart_snapshot: { cart: Cart | null } | null;
    order_snapshot: { order: Order } | null;
  } | null;
};
export type ConversationDetail = Conversation & {
  messages: Message[];
  active_turn_id: string | null;
  state: { pending: Pending | null; recommendations: Recommendation[]; error_code: string | null };
};
export type Activity = {
  type: "tool_started" | "tool_finished";
  operation: string;
  status: "running" | "ok" | "error";
  code: string | null;
  elapsed_ms: number | null;
};
export type TurnEvent =
  | { type: "turn_started"; turn_id: string }
  | Activity
  | { type: "message_delta"; text: string }
  | { type: "recommendations"; items: Recommendation[]; restaurants?: RestaurantRecommendation[] }
  | { type: "cart_updated"; cart: Cart | null }
  | { type: "preview_ready" | "approval_required"; action: Pending; revision: number }
  | { type: "order_updated"; order: Order }
  | { type: "turn_error"; code: string; message: string }
  | { type: "turn_finished"; revision: number };

export const cities = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
export const diets: Record<Diet, string> = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-vegetarian",
};
export const allergens = ["peanut", "tree_nut", "dairy", "egg", "gluten", "shellfish", "soy"];
export const money = (paise: number) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: paise % 100 ? 2 : 0,
  }).format(paise / 100);
export const label = (value: string) =>
  value
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());
