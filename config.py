from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Groq
    groq_api_key: str = "not-set"

    # Models
    strong_model: str = "llama-3.3-70b-versatile"
    fast_model: str = "llama-3.1-8b-instant"

    # Rate limiting
    groq_retry_delay: float = 2.0

    # Thresholds
    fact_check_confidence_threshold: float = 0.70
    term_dedup_similarity_threshold: float = 0.92
    local_corpus_similarity_threshold: float = 0.85

    # Revision budgets
    max_fact_revisions: int = 3
    max_consistency_revisions: int = 2
    max_style_revisions: int = 2
    min_style_score: float = 0.65

    # Retry budgets
    max_llm_retries: int = 8          # retries for rate-limit errors in call_with_retry
    max_commit_retries: int = 3       # retries for optimistic locking conflicts in consistency node

    # Paths
    ledger_db_path: str = "./data/ledger.db"
    chroma_path: str = "./data/chroma"
    corpus_path: str = "./data/corpus"
    checkpoint_db_path: str = "./data/checkpoints.db"
    output_dir: str = "./output"
    embedding_model: str = "all-MiniLM-L6-v2"

    model_config = {"env_file": ".env", "extra": "ignore"}

    @field_validator("groq_api_key")
    @classmethod
    def _require_api_key(cls, v: str) -> str:
        if v == "not-set":
            raise ValueError(
                "GROQ_API_KEY is not set. "
                "Get a free key at https://console.groq.com and add it to .env."
            )
        return v


settings = Settings()
