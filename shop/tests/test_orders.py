import pytest


async def bought(shop, user=1, product=2, quantity=1, key="k", coupon=None):
    await shop.orders.post("/cart/items", json={"product_id": product, "quantity": quantity}, headers=shop.auth(user))
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def pay(shop, order_id, user=1, card="tok_visa"):
    return await shop.orders.post(f"/orders/{order_id}/pay", json={"card_token": card}, headers=shop.auth(user))


async def test_cart_adds_up(shop):
    for quantity in (1, 2):
        cart = await shop.orders.post("/cart/items", json={"product_id": 1, "quantity": quantity}, headers=shop.auth(1))
    assert cart.json()["lines"] == [{"product_id": 1, "name": "Cotton Cord 10 m", "unit_price_cents": 650, "quantity": 3}]
    assert cart.json()["subtotal_cents"] == 1950


async def test_cart_has_a_limit_per_product(shop):
    await shop.orders.post("/cart/items", json={"product_id": 1, "quantity": 50}, headers=shop.auth(1))
    more = await shop.orders.post("/cart/items", json={"product_id": 1, "quantity": 1}, headers=shop.auth(1))
    assert more.status_code == 409


async def test_cart_lines_change_and_go(shop):
    me = shop.auth(1)
    await shop.orders.post("/cart/items", json={"product_id": 1, "quantity": 1}, headers=me)
    assert (await shop.orders.put("/cart/items/1", json={"quantity": 7}, headers=me)).json()["lines"][0]["quantity"] == 7
    assert (await shop.orders.delete("/cart/items/1", headers=me)).status_code == 204
    assert (await shop.orders.get("/cart", headers=me)).json()["lines"] == []


async def test_checkout_adds_tax_and_empties_the_cart(shop):
    order = (await bought(shop, quantity=2)).json()
    assert (order["subtotal_cents"], order["tax_cents"], order["total_cents"]) == (960, 79, 1039)
    assert (await shop.orders.get("/cart", headers=shop.auth(1))).json()["lines"] == []


async def test_a_coupon_lowers_the_subtotal(shop):
    order = (await bought(shop, product=5, coupon="WELCOME10")).json()
    assert (order["subtotal_cents"], order["discount_cents"]) == (1150, 115)


async def test_an_unknown_coupon_is_refused(shop):
    assert (await bought(shop, coupon="NOPE")).status_code == 404


async def test_a_used_up_coupon_is_refused(shop):
    for user in (1, 2, 3):
        assert (await bought(shop, user=user, coupon="LAUNCH20")).status_code == 201
    assert (await bought(shop, user=4, coupon="LAUNCH20")).status_code == 409


async def test_repeating_a_checkout_returns_the_same_order(shop):
    first, second = await bought(shop), await bought(shop)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]


async def test_an_empty_cart_cannot_be_bought(shop):
    headers = {**shop.auth(1), "Idempotency-Key": "k"}
    assert (await shop.orders.post("/checkout", json={}, headers=headers)).status_code == 422


async def test_an_order_goes_from_paid_to_delivered(shop):
    order_id, admin = (await bought(shop)).json()["id"], shop.auth(9, admin=True)
    assert (await pay(shop, order_id)).json()["status"] == "paid"
    assert (await shop.orders.post(f"/orders/{order_id}/ship", headers=admin)).json()["status"] == "shipped"
    assert (await shop.orders.post(f"/orders/{order_id}/deliver", headers=admin)).json()["status"] == "delivered"
    assert (await shop.orders.post(f"/orders/{order_id}/cancel", headers=shop.auth(1))).status_code == 409


async def test_a_declined_card_leaves_the_order_open(shop):
    order_id = (await bought(shop)).json()["id"]
    assert (await pay(shop, order_id, card="tok_declined")).status_code == 402
    assert (await pay(shop, order_id)).json()["status"] == "paid"


async def test_cancelling_a_paid_order_returns_money_and_goods(shop):
    order_id = (await bought(shop, quantity=3)).json()["id"]
    await pay(shop, order_id)
    assert (await shop.orders.post(f"/orders/{order_id}/cancel", headers=shop.auth(1))).json()["status"] == "cancelled"
    payment = (await shop.payments.get(f"/payments/{order_id}", headers=shop.auth(9, admin=True))).json()
    assert payment["refunded_cents"] == payment["amount_cents"] > 0
    assert (await shop.inventory.get("/stock/2")).json()["available"] == 40


@pytest.mark.parametrize("path", ["/orders/1", "/orders"])
async def test_orders_need_a_signed_in_user(shop, path):
    assert (await shop.orders.get(path)).status_code == 401


async def test_orders_of_others_do_not_exist(shop):
    order_id = (await bought(shop)).json()["id"]
    assert (await shop.orders.get(f"/orders/{order_id}", headers=shop.auth(2))).status_code == 404


async def test_history_is_newest_first_and_paged(shop):
    ids = [(await bought(shop, key=f"k{n}")).json()["id"] for n in range(3)]
    page = (await shop.orders.get("/orders", params={"limit": 2}, headers=shop.auth(1))).json()
    assert [order["id"] for order in page["items"]] == [ids[2], ids[1]] and page["next_before"] == ids[1]
    rest = (await shop.orders.get("/orders", params={"before": ids[1]}, headers=shop.auth(1))).json()
    assert [order["id"] for order in rest["items"]] == [ids[0]] and rest["next_before"] is None


async def test_the_invoice_of_a_paid_order(shop):
    order_id = (await bought(shop, quantity=2)).json()["id"]
    assert (await shop.orders.get(f"/orders/{order_id}/invoice", headers=shop.auth(1))).status_code == 409
    await pay(shop, order_id)
    invoice = (await shop.orders.get(f"/orders/{order_id}/invoice", headers=shop.auth(1))).json()
    assert invoice["number"] == "INV-000001" and invoice["lines"][0]["amount_cents"] == 960


async def test_the_account_summary_counts_paid_orders(shop):
    order = (await bought(shop)).json()
    assert (await shop.orders.get("/account/summary", headers=shop.auth(1))).json() == {"orders": 0, "spent_cents": 0}
    await pay(shop, order["id"])
    assert (await shop.orders.get("/account/summary", headers=shop.auth(1))).json() == {"orders": 1, "spent_cents": order["total_cents"]}
