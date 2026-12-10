"""Build the chat model from environment variables."""

import os

from langchain_core.language_models import BaseChatModel

OLLAMA_URL = "http://localhost:11434/v1"


def model_settings() -> tuple[str, str]:
    provider = os.environ.get("LLM_PROVIDER", "").lower()
    model = os.environ.get("LLM_MODEL", "")
    if not provider or not model:
        raise ValueError("Set LLM_PROVIDER and LLM_MODEL in .env (see .env.example).")
    return provider, model


def build_llm() -> BaseChatModel:
    provider, model = model_settings()
    base_url = os.environ.get("LLM_BASE_URL") or None

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model)

    from langchain_openai import AzureChatOpenAI, ChatOpenAI

    if provider == "ollama":  # Ollama accepts OpenAI-style requests and needs no real key
        return ChatOpenAI(
            model=model, base_url=base_url or OLLAMA_URL, api_key="ollama", temperature=0
        )
    if provider == "openai":
        return ChatOpenAI(model=model, base_url=base_url, temperature=0)
    if provider == "azure_openai":
        return AzureChatOpenAI(azure_deployment=model, temperature=0)
    raise ValueError(f"Unknown LLM_PROVIDER: {provider}")
