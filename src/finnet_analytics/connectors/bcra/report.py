"""What goes with a month of the BCRA, and what can be wrong with it."""


class SourceFileError(ValueError):
    """A file is missing, is not the one of the table, or says something that the connector does not know."""


class MonthRejectedError(ValueError):
    """The balance sheets of a month cannot be used. `reasons` has all of them, and each one starts with its code."""

    def __init__(self, month: str, reasons: tuple[str, ...]) -> None:
        super().__init__("\n".join([f"{month} cannot be used", *reasons]))
        self.month = month
        self.reasons = reasons
