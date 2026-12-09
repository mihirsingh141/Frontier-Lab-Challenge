from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.chat_models import BaseChatModel

from src.utils.llm_provider.base import BaseChatLLMModel, register_provider


@register_provider("anthropic")
class AnthropicChatLLMModel(BaseChatLLMModel):
    def _create(self) -> BaseChatModel:
        return ChatAnthropic(
            model=self.model_name,
            api_key=self.api_key,
            timeout=self.timeout,
            max_retries=self.max_retries,
            max_tokens=self.max_tokens,
        )
