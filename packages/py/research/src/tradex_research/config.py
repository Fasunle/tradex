"""Research settings (prefix ``TRADEX_``). The Anthropic key is never read here: the SDK takes it
from ``ANTHROPIC_API_KEY`` or an ``ant auth login`` session, so Tradex never holds it."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from tradex_research.agent import DEFAULT_MODEL


class ResearchSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRADEX_", env_file=".env", extra="ignore")

    research_model: str = DEFAULT_MODEL
    research_effort: str = "medium"
    research_monthly_budget_usd: Decimal = Decimal(150)  # doc 07 D7, enforced per day
    research_max_report_cost_usd: Decimal = Decimal("1.50")
    research_web_tools: bool = True
    research_spend_log: Path = Path("var/claude-spend.jsonl")
