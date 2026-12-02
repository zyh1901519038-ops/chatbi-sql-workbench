"""Runtime settings for the API and OpenAI-compatible provider."""

import os
from dataclasses import dataclass, field

DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"


@dataclass(frozen=True, slots=True)
class Settings:
    public_demo_mode: bool = False
    demo_rate_limit_rpm: int = 30
    llm_api_key: str | None = field(default=None, repr=False)
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_model: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            public_demo_mode=os.getenv("PUBLIC_DEMO_MODE", "").lower() in {"true", "1", "yes"},
            demo_rate_limit_rpm=max(1, int(os.getenv("DEMO_RATE_LIMIT_RPM", "30"))),
            llm_api_key=os.getenv("LLM_API_KEY") or None,
            llm_base_url=os.getenv("LLM_BASE_URL", DEFAULT_LLM_BASE_URL),
            llm_model=os.getenv("LLM_MODEL") or None,
        )
