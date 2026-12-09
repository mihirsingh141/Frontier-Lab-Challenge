from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from src.utils.llm_provider.base import BaseChatLLMModel, register_provider


@register_provider("openai")
class OpenAIChatLLMModel(BaseChatLLMModel):
    def _create(self) -> BaseChatModel:
        return ChatOpenAI(
            model=self.model_name,
            api_key=self.api_key,
            timeout=self.timeout,
            max_retries=self.max_retries,
            max_tokens=self.max_tokens,
        )
