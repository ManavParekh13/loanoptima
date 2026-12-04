"""Engine-level validation errors.

The engine is pure Python and knows nothing about HTTP; the API layer maps
``EngineValidationError`` to a 400 response with the standard error schema.
"""

from __future__ import annotations


class EngineValidationError(ValueError):
    def __init__(self, code: str, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
