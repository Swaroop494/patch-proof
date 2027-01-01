-- Catalog
CREATE TABLE IF NOT EXISTS products (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku         text NOT NULL UNIQUE,
    barcode     text NOT NULL,
    name        text NOT NULL,
    category    text NOT NULL,
    price_cents bigint NOT NULL CHECK (price_cents >= 0),
    active      boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS products_barcode ON products (barcode);
CREATE INDEX IF NOT EXISTS products_category ON products (category, price_cents);

-- Inventory
CREATE TABLE IF NOT EXISTS stock (
    product_id          bigint PRIMARY KEY,
    stock               integer NOT NULL,
    reserved            integer NOT NULL DEFAULT 0,
    low_stock_threshold integer NOT NULL DEFAULT 5
);
CREATE TABLE IF NOT EXISTS reservations (
    order_id   bigint NOT NULL,
    product_id bigint NOT NULL,
    quantity   integer NOT NULL CHECK (quantity > 0),
    status     text NOT NULL DEFAULT 'held' CHECK (status IN ('held', 'committed', 'released', 'returned')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, product_id)
);
CREATE INDEX IF NOT EXISTS reservations_held ON reservations (created_at) WHERE status = 'held';

-- Orders
CREATE TABLE IF NOT EXISTS cart_items (
    user_id    bigint NOT NULL,
    product_id bigint NOT NULL,
    quantity   integer NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS coupons (
    code             text PRIMARY KEY,
    percent_off      integer CHECK (percent_off BETWEEN 1 AND 100),
    amount_off_cents bigint CHECK (amount_off_cents > 0),
    max_uses         integer NOT NULL,
    uses             integer NOT NULL DEFAULT 0,
    CHECK (num_nonnulls(percent_off, amount_off_cents) = 1)
);
CREATE TABLE IF NOT EXISTS orders (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         bigint NOT NULL,
    idempotency_key text NOT NULL,
    status          text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'paid', 'shipped', 'delivered', 'cancelling', 'cancelled', 'failed')),
    coupon_code     text REFERENCES coupons (code),
    subtotal_cents  bigint NOT NULL,
    discount_cents  bigint NOT NULL,
    tax_cents       bigint NOT NULL,
    total_cents     bigint NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    shipped_at      timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS orders_idempotency ON orders (user_id, idempotency_key);
CREATE INDEX IF NOT EXISTS orders_history ON orders (user_id, id DESC);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id         bigint NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    product_id       bigint NOT NULL,
    name             text NOT NULL,
    unit_price_cents bigint NOT NULL,
    quantity         integer NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, product_id)
);

-- Payments
CREATE TABLE IF NOT EXISTS payments (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id       bigint NOT NULL,
    amount_cents   bigint NOT NULL CHECK (amount_cents > 0),
    status         text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'captured', 'declined')),
    refunded_cents bigint NOT NULL DEFAULT 0,
    created_at     timestamptz NOT NULL DEFAULT now()
);
-- A declined card may be replaced by another one, so only live payments are limited to one per order.
CREATE UNIQUE INDEX IF NOT EXISTS payments_one_live ON payments (order_id) WHERE status <> 'declined';
CREATE TABLE IF NOT EXISTS refunds (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_id      bigint NOT NULL REFERENCES payments (id),
    idempotency_key text NOT NULL,
    amount_cents    bigint NOT NULL CHECK (amount_cents > 0),
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'succeeded')),
    UNIQUE (payment_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS webhook_events (
    event_id    text PRIMARY KEY,
    type        text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);

-- The payment provider's own books. No service of the shop reads or writes these.
CREATE TABLE IF NOT EXISTS provider_charges (
    idempotency_key text PRIMARY KEY,
    reference       text NOT NULL,
    amount_cents    bigint NOT NULL,
    status          text NOT NULL,
    refunded_cents  bigint NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS provider_refunds (
    idempotency_key text PRIMARY KEY,
    charge_key      text NOT NULL REFERENCES provider_charges (idempotency_key),
    amount_cents    bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_events (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    type         text NOT NULL,
    charge_key   text NOT NULL,
    amount_cents bigint NOT NULL,
    delivered    boolean NOT NULL DEFAULT false
);
