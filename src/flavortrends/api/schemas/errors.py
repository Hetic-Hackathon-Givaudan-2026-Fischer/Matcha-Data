"""Format documenté des erreurs : `{"detail", "code"}` ; les 422 gardent le format FastAPI."""
from __future__ import annotations

from pydantic import BaseModel, Field

from ..core.errors import ErrorCode


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Phrase lisible, en français")
    code: ErrorCode = Field(..., description="Cas d'erreur, stable : à tester côté client")


class ValidationErrorItem(BaseModel):
    type: str
    loc: list[str | int] = Field(..., examples=[["query", "geo"]])
    msg: str
    input: object | None = None
    ctx: dict | None = None


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationErrorItem]
