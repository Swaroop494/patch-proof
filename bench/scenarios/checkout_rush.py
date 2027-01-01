"""Everyone wants the last units at the same moment."""

from scenarios._traffic import INDIGO, SCISSORS, checkout, fill_cart, pay, together


async def run(shop) -> None:
    for product, users in ((SCISSORS, range(1, 13)), (INDIGO, range(21, 33))):
        for user in users:
            await fill_cart(shop, user, {product: 1})
        answers = await together(*(checkout(shop, user, "rush") for user in users))
        for user, answer in zip(users, answers, strict=True):
            if answer.status_code == 201:
                await pay(shop, user, answer.json()["id"])
