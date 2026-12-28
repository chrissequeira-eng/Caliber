"""The local chat model, built from the run configuration."""

from langchain_ollama import ChatOllama

from caliber.config import RunConfig, Settings


def build_model(run_config: RunConfig, settings: Settings) -> ChatOllama:
    """A Qwen3 model served by Ollama.

    thinking_mode maps to Ollama's reasoning switch: off means the model answers directly.
    num_ctx is set explicitly because Ollama's default context window is small and can
    silently cut off the 14 tool descriptions.
    """
    return ChatOllama(
        model=run_config.model_name,
        base_url=settings.ollama_base_url,
        temperature=run_config.temperature,
        num_ctx=run_config.num_ctx,
        reasoning=run_config.thinking_mode,
    )
