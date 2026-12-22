class Invalid(ValueError):
    """The request cannot be carried out as given (HTTP 400)."""


class NotFound(LookupError):
    """The item does not exist, or belongs to someone else (HTTP 404)."""
