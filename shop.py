"""Business rules exercised by the shopping site."""

CATALOG = {
    "penny": (1, 20),
    "cable": (99, 12),
    "case": (100, 5),
    "stand": (499, 3),
    "hub": (500, 12),
    "kit": (1000, 10),
    "pro": (1001, 2),
}


class Shop:
    def __init__(self):
        self.cart = {}
        self.stock = {sku: stock for sku, (_, stock) in CATALOG.items()}

    def quantity_ok(self, quantity):
        return 1 <= quantity <= 10

    def available(self, sku):
        return self.stock[sku]

    def has_stock(self, sku, quantity):
        return quantity <= self.available(sku)

    def set_quantity(self, sku, value):
        if isinstance(value, str) and value.isascii() and value.isdecimal():
            value = int(value)
        if type(value) is not int or not self.quantity_ok(value):
            return "invalid_quantity"
        if not self.has_stock(sku, value):
            return "insufficient_stock"
        self.cart[sku] = value
        return "ok"

    def remove(self, sku):
        self.cart.pop(sku, None)
        return "ok"

    def deduct(self):
        for sku, quantity in self.cart.items():
            self.stock[sku] -= quantity

    def payment_failed(self):
        return "payment_failed"

    def after_purchase(self):
        self.cart.clear()

    def checkout(self, approved):
        if not self.cart:
            return "empty_cart"
        if not approved:
            return self.payment_failed()
        self.deduct()
        self.after_purchase()
        return "purchased"

    def discount(self, subtotal):
        return 100 if subtotal >= 1000 else 0

    def snapshot(self, status):
        subtotal = sum(CATALOG[sku][0] * qty for sku, qty in self.cart.items())
        discount = self.discount(subtotal)
        return {"status": status, "cart": dict(self.cart), "stock": dict(self.stock),
                "subtotal": subtotal, "discount": discount, "total": subtotal - discount}

    def execute(self, step):
        command, *args = step
        if command == "set":
            status = self.set_quantity(*args)
        elif command == "remove":
            status = self.remove(*args)
        else:
            status = self.checkout(*args)
        return self.snapshot(status)
