from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    company_data_dir: Path = REPO_ROOT / "data"
    companies_file: str = "df_Uid_data_hack.csv"
    links_file: str = "df_Fid_Uid_link_hack.csv"
    payments_file: str = "df_Uid_payment_hack.csv"
    company_db_path: Path = REPO_ROOT / "companies.db"
    insights_db_path: Path = REPO_ROOT / "insights.db"

    large_revenue_threshold: float = 15e9
    index_workers: int = 4

    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model_fast: str = "google/gemma-4-26b-a4b-it"
    llm_model_reasoning: str = "z-ai/glm-5.3-flash"
    llm_model_general: str = "qwen/qwen3.6-35b-a3b"
    llm_model_vision: str = "qwen/qwen3-vl-30b-a3b-instruct"
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.2
    llm_reasoning: dict[str, str] = {"reasoning": "low", "general": "off"}
    daily_budget_rub: float = Field(100.0, gt=0, le=499)

    prompt_variants: dict[str, str] = {}

    bank_analytics: str = "backend.bank.search:AlfaBankAnalytics"

    auth_secret: str = ""
    auth_required: bool = True

@lru_cache
def get_settings():
    return Settings()
