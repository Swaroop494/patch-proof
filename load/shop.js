// Steady load on the live shop: docker compose run --rm k6
import { check } from "k6";
import crypto from "k6/crypto";
import encoding from "k6/encoding";
import http from "k6/http";

export const options = {
  scenarios: {
    visitors: { executor: "constant-arrival-rate", exec: "browse", rate: 20, duration: "30s", preAllocatedVUs: 20 },
    customers: { executor: "constant-arrival-rate", exec: "buy", rate: 2, duration: "30s", preAllocatedVUs: 20 },
  },
  thresholds: { http_req_failed: ["rate<0.01"], http_req_duration: ["p(95)<250"], checks: ["rate>0.99"] },
};

/** The same token that shop/app/common/tokens.py issues. */
function signedIn(user) {
  const body = encoding.b64encode(JSON.stringify({ sub: user, admin: false, exp: Math.floor(Date.now() / 1000) + 600 }), "url");
  return { Authorization: `Bearer ${body}.${crypto.hmac("sha256", __ENV.TOKEN_SECRET, body, "hex")}`, "Content-Type": "application/json" };
}

export function browse() {
  const page = http.get(`http://catalog:8000/products?size=10&page=${1 + Math.floor(Math.random() * 3)}`, { tags: { name: "list" } });
  check(page, { "products are listed": (r) => r.status === 200 });
}

export function buy() {
  // A new customer each time. Cancelling gives the goods back, so the stock lasts.
  const user = 1000 + Math.floor(Math.random() * 1e9), headers = signedIn(user), shop = "http://orders:8000";
  http.post(`${shop}/cart/items`, JSON.stringify({ product_id: 1 + Math.floor(Math.random() * 7), quantity: 1 }), { headers });
  const order = http.post(`${shop}/checkout`, "{}", { headers: { ...headers, "Idempotency-Key": "k6" } });
  if (!check(order, { "checked out": (r) => r.status === 201 })) return;
  const at = (step) => http.post(`${shop}/orders/${order.json("id")}/${step}`, JSON.stringify({ card_token: "tok_visa" }), { headers, tags: { name: step } });
  check(at("pay"), { paid: (r) => r.status === 200 });
  check(at("cancel"), { cancelled: (r) => r.status === 200 });
}
