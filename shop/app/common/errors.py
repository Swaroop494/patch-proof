class ShopError(Exception):
    """An expected failure. Its detail is written for the caller and is safe to show."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class NotFound(ShopError):
    def __init__(self, what: str) -> None:
        super().__init__(404, f"{what} not found")


class Conflict(ShopError):
    def __init__(self, detail: str) -> None:
        super().__init__(409, detail)


class Unavailable(ShopError):
    """A dependency did not answer. The caller may try again."""

    def __init__(self, dependency: str) -> None:
        super().__init__(503, f"{dependency} is unavailable, try again later")
