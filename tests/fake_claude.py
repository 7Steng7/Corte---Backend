"""Answers like the Claude API, without leaving the computer."""

import json
from typing import Any

import anthropic
import httpx2


class FakeClaude:
    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.headers: httpx2.Headers | None = None
        self.iterations: list[dict[str, Any]] | None = None

    def says(
        self, *summary: str, explanations: tuple[str, ...] = (), observations: tuple[str, ...] = ()
    ) -> None:
        self.replies(summary=summary, explanations=explanations, observations=observations)

    def replies(self, **answer: Any) -> None:
        self.answers.append(json.dumps(answer))

    def fails(self, status: int) -> None:
        self.answers.append(status)

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(self._answer)
        return anthropic.AsyncAnthropic(
            api_key="test", max_retries=0, http_client=httpx2.AsyncClient(transport=transport)
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        self.headers = request.headers
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            error = {"type": "api_error", "message": "x"}
            return httpx2.Response(answer, json={"type": "error", "error": error})
        stop = "end_turn" if answer.endswith("}") else "max_tokens"
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": self.requests[-1]["model"],
                "content": [{"type": "text", "text": answer}],
                "stop_reason": stop,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "iterations": self.iterations,
                },
            },
        )
