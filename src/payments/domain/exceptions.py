class InvalidPaymentAmount(ValueError):
    pass


class InvalidPaymentState(ValueError):
    pass


class IdempotencyConflict(ValueError):
    pass


class PaymentNotFound(LookupError):
    pass
