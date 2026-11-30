"""Same agent as pydanticai.py, but with LangChain (to compare the frameworks).

It is used in the API at /ask_agent3. It can also be tried on its own from the project root:

    .venv/bin/python -m app.agents.langchain_agent "what is 6 times 7"

It uses Ollama by default, like the other agents (OLLAMA_BASE_URL and the model can be changed with
environment variables).

The file is named langchain_agent.py (not langchain.py) so it does not get confused with the
"langchain" library itself.
"""

import asyncio
import os
import sys

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain.tools import tool
from langchain_ollama import ChatOllama

from app.calculator import Calculator
from app.schemas import MathAnswer, UnsupportedOperation

calculator = Calculator()

# Model name in Ollama (without the "ollama:" prefix that PydanticAI uses).
OLLAMA_MODEL = os.getenv("LANGCHAIN_MODEL", "qwen2.5:7b")

# langchain-ollama talks to Ollama's native API, so the address has no "/v1" at the end
# (the other agents use Ollama's OpenAI-compatible API, which does have it).
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").removesuffix("/v1")

# Creating the model does not make any network request.
model = ChatOllama(model=OLLAMA_MODEL, base_url=OLLAMA_URL)


# @tool is the equivalent of @agent.tool_plain in PydanticAI: it uses the type hints and the
# docstring to describe the tool to the model.
@tool
def sum_numbers(x: int, y: int) -> int:
    """Add two integers."""
    return calculator.sum(x, y)


@tool
def multiply_numbers(x: int, y: int) -> int:
    """Multiply two integers."""
    return calculator.multiply(x, y)


agent = create_agent(
    model,
    tools=[sum_numbers, multiply_numbers],
    system_prompt=(
        "Answer the question using the available tools. "
        "Never compute the result yourself. "
        "The only supported operations are the sum and the multiplication of two integers. "
        "If the question asks for any other operation (subtraction, division, etc.) or is not "
        "a math question, return UnsupportedOperation with the reason; do not try to solve it."
    ),
    # Same as in the other agents: it can return either of the two shared classes. ToolStrategy
    # exposes them to the model as tools whose arguments are the fields of each class.
    response_format=ToolStrategy(MathAnswer | UnsupportedOperation),
)


class NoStructuredOutput(Exception):
    """The model never delivered its answer in the MathAnswer / UnsupportedOperation format."""


# Between attempts the model is reminded to deliver its answer through the output tools.
MAX_ATTEMPTS = 3
REMINDER = (
    "Give your final answer now by calling one of the output tools "
    "(MathAnswer or UnsupportedOperation)."
)


async def ask(question: str) -> MathAnswer | UnsupportedOperation:
    # ainvoke runs the agent loop (model, tool, model...) until the final answer. The typed
    # output comes in the "structured_response" key of the result.
    #
    # Unlike PydanticAI, LangChain does not retry when the model answers in plain text instead of
    # calling an output tool: the run just ends and "structured_response" is None. Small local
    # models do this often, so we retry by hand, keeping the conversation and adding a reminder.
    messages = [{"role": "user", "content": question}]
    for _ in range(MAX_ATTEMPTS):
        result = await agent.ainvoke({"messages": messages})
        if result.get("structured_response") is not None:
            return result["structured_response"]
        messages = [*result["messages"], {"role": "user", "content": REMINDER}]
    raise NoStructuredOutput(f"No structured output after {MAX_ATTEMPTS} attempts")


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or "what is 6 times 7"
    print(asyncio.run(ask(question)))
