import re
import time

from langchain_groq import ChatGroq

from config import settings

# Backoff cap (seconds): ensures we cross the 60-second TPM window boundary
# so the rate-limit counter resets before the next retry.
_MAX_BACKOFF_SECS = 65.0


def get_strong_llm() -> ChatGroq:
    return ChatGroq(
        model=settings.strong_model,
        api_key=settings.groq_api_key,
        temperature=0.7,
        max_tokens=4096,
    )


def get_fast_llm(max_tokens: int = 2048) -> ChatGroq:
    return ChatGroq(
        model=settings.fast_model,
        api_key=settings.groq_api_key,
        temperature=0.1,
        max_tokens=max_tokens,
    )


def strip_json_fences(text: str) -> str:
    """Remove markdown code fences that LLMs sometimes wrap around JSON output."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(line for line in lines[1:] if line.strip() != "```").strip()
    return text


def _retry_after(err_str: str) -> float | None:
    """Parse 'Please try again in X.XXs' from a Groq rate-limit error string."""
    m = re.search(r'try again in ([\d.]+)s', err_str, re.IGNORECASE)
    return float(m.group(1)) if m else None


def call_with_retry(
    llm: ChatGroq,
    messages,
    max_retries: int | None = None,
    delay: float | None = None,
):
    """Synchronous LLM call with exponential backoff on rate-limit errors.

    With 3 chapters in parallel each making ~8 verifications, all branches
    can hit the 6000 TPM ceiling simultaneously. Strategy:
    - Parse the Groq 'try again in Xs' hint and wait at least that long.
    - Exponential backoff capped at _MAX_BACKOFF_SECS so we cross the 60-second
      TPM window boundary and the counter resets before the next retry."""
    if max_retries is None:
        max_retries = settings.max_llm_retries
    if delay is None:
        delay = settings.groq_retry_delay

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            return llm.invoke(messages)
        except Exception as e:
            err = f"{type(e).__name__} {e}"
            is_rate_limit = (
                "RateLimitError" in err
                or "rate_limit" in err.lower()
                or "429" in err
            )
            if is_rate_limit and attempt < max_retries - 1:
                suggested = _retry_after(err)
                backoff = min(delay * (2 ** attempt), _MAX_BACKOFF_SECS)
                wait    = max(backoff, (suggested or 0) + 1.0)
                print(
                    f"[rate_limit] attempt {attempt + 1}/{max_retries} — "
                    f"sleeping {wait:.1f}s "
                    f"(api suggests {suggested}s)"
                )
                time.sleep(wait)
                last_exc = e
            else:
                raise
    raise last_exc  # type: ignore[misc]
