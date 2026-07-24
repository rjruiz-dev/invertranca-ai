"""Pydantic models for MCP tool input validation.

Every tool argument is validated BEFORE execution.
Rejects malformed calls with structured errors matching the spec contract.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class QuoteInput(BaseModel):
    ticker: str = Field(..., min_length=1, description="U.S. underlying ticker symbol")
    user_id: str = Field(..., min_length=1)


class IndicatorInput(BaseModel):
    ticker: str = Field(..., min_length=1)
    timeframe: str = Field(default="1d", pattern=r"^(1d|1wk|1mo)$")
    user_id: str = Field(..., min_length=1)


class PortfolioInput(BaseModel):
    user_id: str = Field(..., min_length=1)


class ConcentrationInput(BaseModel):
    user_id: str = Field(..., min_length=1)
    threshold: float = Field(default=0.20, ge=0.01, le=1.0)


class AlertInput(BaseModel):
    ticker: str = Field(..., min_length=1)
    condition: str = Field(..., pattern=r"^(>|<)$")
    target_price: float = Field(..., gt=0)
    user_id: str = Field(..., min_length=1)

    @field_validator("ticker")
    @classmethod
    def ticker_non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("ticker is required")
        return v.strip().upper()


class ThesisInput(BaseModel):
    ticker: str = Field(..., min_length=1)
    prediction: str = Field(..., pattern=r"^(bullish|bearish|neutral)$")
    target_price: float = Field(..., gt=0)
    rationale: str = Field(default="", max_length=2000)
    user_id: str = Field(..., min_length=1)


class CloseThesisInput(BaseModel):
    thesis_id: int = Field(..., gt=0)
    actual_price: float = Field(..., gt=0)
    user_id: str = Field(..., min_length=1)


class ListThesisInput(BaseModel):
    user_id: str = Field(..., min_length=1)
    status: str | None = Field(default=None, pattern=r"^(open|closed)$")


class CompareInput(BaseModel):
    ticker_a: str = Field(..., min_length=1, description="First U.S. underlying ticker symbol")
    ticker_b: str = Field(..., min_length=1, description="Second U.S. underlying ticker symbol")
    user_id: str = Field(..., min_length=1)

    @field_validator("ticker_a", "ticker_b")
    @classmethod
    def ticker_non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("ticker is required")
        return v.strip().upper()


class AlertEvaluateInput(BaseModel):
    user_id: str = Field(..., min_length=1)
