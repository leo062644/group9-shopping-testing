"""Controlled variants. Each class replaces one business-rule decision."""

from shop import CATALOG, Shop


class LowerEdge(Shop):
    def quantity_ok(self, quantity):
        return 1 < quantity <= 10


class ExactStock(Shop):
    def has_stock(self, sku, quantity):
        return quantity < self.available(sku)


class StrictThreshold(Shop):
    def discount(self, subtotal):
        return 100 if subtotal > 1000 else 0


class PercentageDiscount(Shop):
    def discount(self, subtotal):
        return subtotal // 10 if subtotal >= 1000 else 0


class FailedPaymentDeducts(Shop):
    def payment_failed(self):
        self.deduct()
        return "payment_failed"


class PurchasedCartRemains(Shop):
    def after_purchase(self):
        pass


class DiscountPersistsAfterRemove(Shop):
    def __init__(self):
        super().__init__()
        self.removed_with_discount = False

    def remove(self, sku):
        self.removed_with_discount = self.snapshot("ok")["discount"] == 100
        return super().remove(sku)

    def set_quantity(self, sku, value):
        self.removed_with_discount = False
        return super().set_quantity(sku, value)

    def checkout(self, approved):
        self.removed_with_discount = False
        return super().checkout(approved)

    def discount(self, subtotal):
        return 100 if self.removed_with_discount else super().discount(subtotal)


class OriginalInventory(Shop):
    def available(self, sku):
        return CATALOG[sku][1]


class LowUpperBoundPilot(Shop):
    def quantity_ok(self, quantity):
        return 1 <= quantity < 10


VARIANTS = {
    "base": Shop,
    "M1": LowerEdge,
    "M2": ExactStock,
    "M3": StrictThreshold,
    "M4": PercentageDiscount,
    "M5": FailedPaymentDeducts,
    "M6": PurchasedCartRemains,
    "M7": DiscountPersistsAfterRemove,
    "M8": OriginalInventory,
    "pilot": LowUpperBoundPilot,
}

DEFECTS = {
    "M1": ("邊界判斷", "錯誤拒絕數量下界 1", [["set", "hub", 1]]),
    "M2": ("邊界判斷", "錯誤拒絕剛好等於庫存的數量", [["set", "case", 5]]),
    "M3": ("金額計算", "小計剛好 1000 元時未折抵", [["set", "hub", 2]]),
    "M4": ("金額計算", "滿額時錯用九折規則", [["set", "kit", 2]]),
    "M5": ("狀態更新", "付款失敗仍扣庫存", [["set", "hub", 2], ["checkout", False]]),
    "M6": ("狀態更新", "結帳成功仍保留購物車", [["set", "hub", 2], ["checkout", True]]),
    "M7": ("規則交互", "移除商品後沿用舊折扣", [["set", "kit", 1], ["remove", "kit"]]),
    "M8": ("規則交互", "結帳後仍以初始庫存驗證數量", [["set", "case", 3], ["checkout", True], ["set", "case", 3]]),
}
