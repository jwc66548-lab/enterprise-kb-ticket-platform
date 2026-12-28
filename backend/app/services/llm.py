"""大模型客户端：OpenAI 兼容 SSE 流式调用（DeepSeek / OpenAI）+ 离线摘录降级实现。"""

from __future__ import annotations

import asyncio
import json
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.services.text import significant_tokens

logger = get_logger("app.llm")

CONTEXT_BLOCK_RE = re.compile(
    r"\[(\d+)\]\s*来源：《(.*?)》(?: - (.*?))?\n(.*?)(?=\n\n\[\d+\]\s*来源：|\n\n【用户问题】)",
    re.S,
)
QUESTION_RE = re.compile(r"【用户问题】\n(.*?)\n", re.S)
SENTENCE_RE = re.compile(r"[^。！？!?\n]+[。！？!?]?")


class BaseLLM(ABC):
    provider: str = "base"
    model: str = "base"
    mode: str = "remote"

    @abstractmethod
    def astream(self, messages: list[dict[str, str]], **kwargs) -> AsyncIterator[str]:
        """以异步生成器形式流式返回回答增量。"""

    async def acomplete(self, messages: list[dict[str, str]], **kwargs) -> str:
        parts: list[str] = []
        async for delta in self.astream(messages, **kwargs):
            parts.append(delta)
        return "".join(parts)


class OpenAICompatibleLLM(BaseLLM):
    """兼容 OpenAI /chat/completions 协议的流式客户端（DeepSeek 直接可用）。"""

    def __init__(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        timeout: float = 60.0,
    ):
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    async def astream(self, messages: list[dict[str, str]], **kwargs) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "stream": True,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        timeout = httpx.Timeout(self.timeout, connect=10.0)

        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="ignore")
                        logger.error("LLM 接口返回错误", extra={"status": response.status_code, "body": body[:300]})
                        raise ExternalServiceError(
                            f"大模型服务返回错误（HTTP {response.status_code}），请检查 API Key 与模型配置"
                        )
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        content = delta.get("content")
                        if content:
                            yield content
            except httpx.TimeoutException as exc:
                raise ExternalServiceError("大模型服务响应超时，请稍后重试") from exc
            except httpx.HTTPError as exc:
                raise ExternalServiceError(f"无法连接大模型服务: {exc}") from exc


class OfflineExtractiveLLM(BaseLLM):
    """离线演示模式：从 Prompt 的【参考资料】中抽取与问题最相关的句子并标注引用。

    保证在未配置任何 API Key 的情况下，流式问答、引用溯源、评测链路都能完整跑通。
    """

    provider = "offline"
    model = "extractive-demo"
    mode = "offline"

    def __init__(self, stream_delay: float = 0.0):
        self.stream_delay = stream_delay

    def _compose(self, messages: list[dict[str, str]]) -> str:
        user_content = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_content = msg.get("content", "")
                break
        blocks = CONTEXT_BLOCK_RE.findall(user_content)
        question_match = QUESTION_RE.search(user_content)
        question = question_match.group(1).strip() if question_match else ""

        if not blocks:
            return "抱歉，当前没有可用的参考资料，无法回答该问题。"

        q_tokens = set(significant_tokens(question))

        # 逐句打分，再按块聚合（保留上下文相邻句，避免截断关键金额 / 步骤）
        block_sentences: dict[int, list[str]] = {}
        block_best: dict[int, tuple[float, int]] = {}
        for idx_str, _title, _section, content in blocks:
            idx = int(idx_str)
            sentences = [s.strip() for s in SENTENCE_RE.findall(content) if s.strip()]
            if not sentences:
                continue
            block_sentences[idx] = sentences
            best_score, best_pos = 0.0, 0
            for pos, sentence in enumerate(sentences):
                s_tokens = set(significant_tokens(sentence))
                score = len(q_tokens & s_tokens) / max(1, len(q_tokens))
                if score > best_score:
                    best_score, best_pos = score, pos
            block_best[idx] = (best_score, best_pos)

        picked = sorted(block_best.items(), key=lambda item: item[1][0], reverse=True)[:2]
        # 输出时按参考资料编号顺序排列，保证 [1]（精排最相关）在最前面
        ranked_blocks = sorted(picked, key=lambda item: item[0])

        lines = ["根据知识库中的相关资料，整理如下：", ""]
        for idx, (_score, best_pos) in ranked_blocks:
            sentences = block_sentences[idx]
            order: list[int] = []
            for pos in (best_pos, best_pos - 1, best_pos + 1, 0, 1, 2):
                if 0 <= pos < len(sentences) and pos not in order:
                    order.append(pos)
                if len(order) >= 3:
                    break
            snippet = "".join(sentences[p] for p in sorted(order))[:260].strip()
            lines.append(f"{snippet}[{idx}]")
            lines.append("")
        lines.append(
            "（当前为离线演示模式：未配置大模型 API Key，以上内容摘录自命中的知识库片段；"
            "配置 LLM_API_KEY 后将由大模型生成完整回答。）"
        )
        return "\n".join(lines)

    async def astream(self, messages: list[dict[str, str]], **kwargs) -> AsyncIterator[str]:
        answer = self._compose(messages)
        step = 6
        for i in range(0, len(answer), step):
            if self.stream_delay:
                await asyncio.sleep(self.stream_delay)
            yield answer[i : i + step]


def build_llm(settings: Settings) -> BaseLLM:
    provider, base_url, api_key = settings.resolved_llm()
    if provider == "offline":
        logger.warning("未配置 LLM_API_KEY，使用离线摘录模式（extractive-demo）")
        return OfflineExtractiveLLM(stream_delay=0.0 if settings.env == "test" else 0.01)
    logger.info("使用大模型 provider=%s model=%s base=%s", provider, settings.llm_model, base_url)
    return OpenAICompatibleLLM(
        provider=provider,
        base_url=base_url or "",
        api_key=api_key or "",
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
        timeout=settings.llm_timeout,
    )
