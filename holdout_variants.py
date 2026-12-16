"""Six seeded business-rule faults created after the benchmark inputs were frozen."""

from shop import Shop


class RejectTextQuantity(Shop):
    def set_quantity(self, sku, value):
        if isinstance(value, str):
            return "invalid_quantity"
        return super().set_quantity(sku, value)


class AccumulateQuantity(Shop):
    def set_quantity(self, sku, value):
        previous = self.cart.get(sku, 0)
        result = super().set_quantity(sku, value)
        if result == "ok":
            self.cart[sku] += previous
        return result


class DeductFirstLine(Shop):
    def deduct(self):
        sku, quantity = next(iter(self.cart.items()))
        self.stock[sku] -= quantity


class WrongEmptyPaymentStatus(Shop):
    def checkout(self, approved):
        if not self.cart and not approved:
            return "payment_failed"
        return super().checkout(approved)


class ClearAfterRepeatedPaymentFailure(Shop):
    def __init__(self):
        super().__init__()
        self.failures = 0

    def payment_failed(self):
        self.failures += 1
        if self.failures == 2:
            self.cart.clear()
        return super().payment_failed()

    def after_purchase(self):
        self.failures = 0
        super().after_purchase()


class RejectedUpdateDropsLine(Shop):
    def set_quantity(self, sku, value):
        result = super().set_quantity(sku, value)
        if result != "ok":
            self.cart.pop(sku, None)
        return result


HOLDOUT = {
    "H1": (RejectTextQuantity, "拒絕合法的數字字串", [["set", "case", "2"]]),
    "H2": (AccumulateQuantity, "更新同商品時累加舊數量", [["set", "case", 3], ["set", "case", 1]]),
    "H3": (DeductFirstLine, "成功付款只扣第一項商品庫存",
           [["set", "case", 2], ["set", "hub", 1], ["checkout", True]]),
    "H4": (WrongEmptyPaymentStatus, "空車付款回傳付款失敗而非空車", [["checkout", False]]),
    "H5": (ClearAfterRepeatedPaymentFailure, "兩次付款失敗後清空購物車",
           [["set", "case", 2], ["checkout", False], ["checkout", False]]),
    "H6": (RejectedUpdateDropsLine, "拒絕更新時刪除原有商品",
           [["set", "case", 2], ["set", "case", 6]]),
}
