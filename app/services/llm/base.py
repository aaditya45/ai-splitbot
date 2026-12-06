from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class LLMResult:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    tools_used: list[str]


class LLMProvider(Protocol):
    async def generate(self, context: list[dict], chat_id: UUID, user_id: str) -> LLMResult:
        ...

    async def close(self) -> None:
        ...
