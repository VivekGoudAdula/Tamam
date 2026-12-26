"""Deterministic OpenAI-compatible transport behind the real adapter."""

import json

import httpx

from app.llm import GROQ_CHAT_URL


class Script:
    def __init__(self):
        self.calls = []
        self.plans = {
            "Please bring 2 towels": [
                (
                    "create_task",
                    dict(title="Deliver 2 towels", department="housekeeping", priority="normal"),
                )
            ],
            "Fix AC": [
                ("create_task", dict(title="Fix AC", department="engineering", priority="normal"))
            ],
            "Check out now": [("propose_checkout", {})],
            "Late checkout": [
                (
                    "create_task",
                    dict(title="Late checkout", department="front_desk", priority="normal"),
                )
            ],
        }

    async def respond(self, request):
        assert str(request.url) == GROQ_CHAT_URL
        payload = json.loads(request.content)
        self.calls.append(payload)
        msgs = payload["messages"]
        user = next(i for i in reversed(range(len(msgs))) if msgs[i]["role"] == "user")
        prompt = (
            msgs[user]["content"]
            .removeprefix("<guest_message>")
            .removesuffix("</guest_message>")
            .strip()
        )
        index = sum(m["role"] == "tool" for m in msgs[user + 1 :])
        plan = self.plans.get(prompt, [])
        reply = {
            "content": "Please check your request." if plan else "What would you like help with?"
        }
        if index < len(plan):
            name, args = plan[index]
            assert name in {tool["function"]["name"] for tool in payload["tools"]}
            reply = {
                "tool_calls": [
                    {
                        "type": "function",
                        "id": f"call_{index}",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ]
            }
        elif prompt == "Deliver 2 towels":
            reply = {"content": "2 तौलिए पहुँचाएँ"}
        elif prompt == "2 तौलिए दिए":
            reply = {"content": "Delivered 2 towels"}
        return httpx.Response(200, json={"choices": [{"message": reply}]}, request=request)
