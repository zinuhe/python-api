"""Same agent as pydanticai.py, but with the OpenAI Agents SDK (to compare the two).

It is used in the API at /ask_agent2. It can also be tried on its own from the project root:

    .venv/bin/python -m app.agents.openai_agents "what is 6 times 7"

It uses Ollama by default, like the other agent (OLLAMA_BASE_URL and the model can be changed with
environment variables).
"""

import asyncio
import os
import sys

from agents import (
    Agent,
    OpenAIChatCompletionsModel,
    Runner,
    function_tool,
    set_tracing_disabled,
)
from openai import AsyncOpenAI

from app.calculator import Calculator
from app.schemas import MathAnswer, UnsupportedOperation

calculator = Calculator()

# By default the SDK sends its traces to the OpenAI platform and requires an OPENAI_API_KEY. With a
# local model we have neither the key nor the wish to send traces, so they are disabled.
set_tracing_disabled(True)

# Model name in Ollama (without the "ollama:" prefix that PydanticAI uses).
OLLAMA_MODEL = os.getenv("OPENAI_AGENTS_MODEL", "qwen2.5:7b")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Ollama exposes an OpenAI-compatible API. The OpenAI SDK requires an api_key, but Ollama ignores
# it: any text works. Creating the client does not make any network request.
model = OpenAIChatCompletionsModel(
    model=OLLAMA_MODEL,
    openai_client=AsyncOpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama"),
)


# @function_tool is the equivalent of @agent.tool_plain in PydanticAI: it uses the type hints and
# the docstring to describe the tool to the model.
@function_tool
def sum_numbers(x: int, y: int) -> int:
    """Add two integers."""
    return calculator.sum(x, y)


@function_tool
def multiply_numbers(x: int, y: int) -> int:
    """Multiply two integers."""
    return calculator.multiply(x, y)


agent = Agent(
    name="Calculator",
    model=model,
    instructions=(
        "Answer the question using the available tools. "
        "Never compute the result yourself. "
        "The only supported operations are the sum and the multiplication of two integers. "
        "If the question asks for any other operation (subtraction, division, etc.) or is not "
        "a math question, return UnsupportedOperation with the reason; do not try to solve it."
    ),
    tools=[sum_numbers, multiply_numbers],
    # Same as in PydanticAI: it can return either of the two shared classes.
    output_type=MathAnswer | UnsupportedOperation,
)


async def ask(question: str) -> MathAnswer | UnsupportedOperation:
    # Runner executes the agent loop (model, tool, model...) until the final answer.
    result = await Runner.run(agent, question)
    return result.final_output


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or "what is 6 times 7"
    print(asyncio.run(ask(question)))
