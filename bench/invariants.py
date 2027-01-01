"""What must be true of the shop's data at rest, whatever traffic came before. Knows the rules, not the bugs."""

TAX_BASIS_POINTS = 825  # app.common.settings

# rule, service it points to, query whose rows are violations and whose first column describes them
RULES = [
    ("Stock is never negative or oversold", "inventory", """
        SELECT format('product %s has %s in stock and %s reserved', product_id, stock, reserved) FROM stock
        WHERE stock < 0 OR reserved < 0 OR reserved > stock"""),
    ("Reserved stock matches the open reservations", "inventory", """
        SELECT format('product %s has %s reserved, its reservations hold %s', product_id, reserved, held)
        FROM stock JOIN LATERAL (SELECT coalesce(sum(quantity), 0) AS held FROM reservations r
            WHERE r.product_id = stock.product_id AND r.status = 'held') AS open ON true
        WHERE reserved <> held"""),
    ("No order is charged twice", "payments", """
        SELECT format('%s was charged %s times', reference, count(*)) FROM provider_charges
        WHERE status = 'captured' GROUP BY reference HAVING count(*) > 1"""),
    ("No refund exceeds its payment", "payments", """
        SELECT format('%s paid %s and got %s back', c.reference, c.amount_cents, sum(r.amount_cents))
        FROM provider_charges c JOIN provider_refunds r ON r.charge_key = c.idempotency_key
        GROUP BY c.idempotency_key HAVING sum(r.amount_cents) > c.amount_cents"""),
    # Only once nothing is under way any more: no open refund, no event the shop has yet to accept.
    ("The shop's books match the provider's", "payments", """
        SELECT format('order %s: %s refunded here, %s at the provider', p.order_id, p.refunded_cents, c.refunded_cents)
        FROM payments p JOIN provider_charges c ON c.idempotency_key = 'payment-' || p.id
        WHERE p.status = 'captured' AND p.refunded_cents <> least(c.refunded_cents, p.amount_cents)
          AND NOT EXISTS (SELECT FROM refunds r WHERE r.payment_id = p.id AND r.status = 'pending')
          AND NOT EXISTS (SELECT FROM provider_events e WHERE e.charge_key = c.idempotency_key AND NOT e.delivered)"""),
    ("A coupon is used at most as often as allowed", "orders", """
        SELECT format('%s allows %s uses, counts %s and is on %s live orders', code, max_uses, uses, live)
        FROM coupons JOIN LATERAL (SELECT count(*) AS live FROM orders o
            WHERE o.coupon_code = coupons.code AND o.status NOT IN ('cancelled', 'failed')) AS used ON true
        WHERE live > max_uses OR uses <> live"""),
    ("An order's amounts add up", "orders", f"""
        SELECT format('order %s: %s - %s + %s tax = %s', o.id, subtotal_cents, discount_cents, tax_cents, total_cents)
        FROM orders o LEFT JOIN coupons c ON c.code = o.coupon_code
        JOIN LATERAL (SELECT sum(unit_price_cents * quantity) AS lines FROM order_lines l WHERE l.order_id = o.id) AS s ON true
        WHERE subtotal_cents <> lines
           OR discount_cents <> CASE WHEN c.percent_off IS NOT NULL THEN (2 * subtotal_cents * c.percent_off + 100) / 200
                WHEN c.amount_off_cents IS NOT NULL THEN least(c.amount_off_cents, subtotal_cents) ELSE 0 END
           OR tax_cents <> (2 * (subtotal_cents - discount_cents) * {TAX_BASIS_POINTS} + 10000) / 20000
           OR total_cents <> subtotal_cents - discount_cents + tax_cents"""),
    ("A paid order is paid in full and its goods are taken", "orders", """
        SELECT format('order %s is %s', o.id, o.status) FROM orders o
        WHERE o.status IN ('paid', 'shipped', 'delivered') AND (
            (o.total_cents > 0 AND NOT EXISTS (SELECT FROM payments p
                WHERE p.order_id = o.id AND p.status = 'captured' AND p.amount_cents = o.total_cents))
            OR EXISTS (SELECT FROM order_lines l LEFT JOIN reservations r USING (order_id, product_id)
                WHERE l.order_id = o.id AND (r.status IS DISTINCT FROM 'committed' OR r.quantity <> l.quantity)))"""),
    ("A cancelled order keeps neither money nor goods", "orders", """
        SELECT format('order %s is %s', o.id, o.status) FROM orders o
        WHERE o.status IN ('cancelled', 'failed') AND (
            EXISTS (SELECT FROM provider_charges c WHERE c.reference = 'order-' || o.id AND c.status = 'captured'
                AND c.refunded_cents < c.amount_cents)
            OR EXISTS (SELECT FROM reservations r WHERE r.order_id = o.id AND r.status IN ('held', 'committed')))"""),
    ("A cart holds at most 50 of one product", "orders", """
        SELECT format('user %s has %s of product %s', user_id, quantity, product_id) FROM cart_items WHERE quantity > 50"""),
]  # fmt: skip


async def violations(db) -> list[dict]:
    return [{"rule": rule, "service": service, "detail": row[0]} for rule, service, query in RULES for row in await db.fetch(query)]
