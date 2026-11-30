import os

import httpx
from pydantic_ai import Agent

from app.calculator import Calculator

# MathAnswer and UnsupportedOperation live in app/schemas.py and are shared with the other agents.
# PydanticAI validates the model's response against those classes and, if it does not match, asks
# the model to correct it.
from app.schemas import MathAnswer, UnsupportedOperation

calculator = Calculator()


# Model to use, in provider:model format. It is read from the MODEL environment variable so it can
# be changed without touching the code. By default, a local model with Ollama (free, no key):
# it requires Ollama to be running and the model to be pulled (ollama pull qwen2.5:7b).
# To use Anthropic: export ANTHROPIC_API_KEY and MODEL=anthropic:claude-sonnet-5-5
# (or uncomment the line below and comment out the Ollama one).
# MODEL = os.getenv("MODEL", "anthropic:claude-sonnet-5-5")
MODEL = os.getenv("MODEL", "ollama:qwen2.5:7b")

# PydanticAI requires OLLAMA_BASE_URL to use the Ollama provider. If you did not define it,
# we use Ollama's default local address.
os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434/v1")

OLLAMA_BASE_URL = os.environ["OLLAMA_BASE_URL"]


# Checks at startup whether Ollama responds and whether the model is pulled. Returns a text with
# the problem, or None if everything is fine (or if the model is not an Ollama one). It never
# raises: it is only a warning, the app starts anyway. "transport" lets tests simulate Ollama.
async def ollama_problem(
    model: str = MODEL,
    base_url: str = OLLAMA_BASE_URL,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    if not model.startswith("ollama:"):
        return None
    name = model.removeprefix("ollama:")
    base_url = base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2, transport=transport) as client:
            response = await client.get(f"{base_url}/models")
            response.raise_for_status()
            installed = {item["id"] for item in response.json()["data"]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return (
            f"Ollama is not reachable at {base_url}. Start it with 'ollama serve'; "
            "/ask_agent1 and /ask_agent2 will return 502 until then."
        )
    if name not in installed:
        return f"Model '{name}' is not installed in Ollama. Run: ollama pull {name}"
    return None


# The agent. defer_model_check=True avoids requiring the key or the URL when the module is imported
# (so the app and the tests start without them); the check is done in agent.run().
agent = Agent(
    MODEL,
    # A list of types means "it can return any of these".
    output_type=[MathAnswer, UnsupportedOperation],
    instructions=(
        "Answer the question using the available tools. "
        "Never compute the result yourself. "
        "The only supported operations are the sum and the multiplication of two integers. "
        "If the question asks for any other operation (subtraction, division, etc.) or is not "
        "a math question, return UnsupportedOperation with the reason; do not try to solve it."
    ),
    defer_model_check=True,
    # Retries if the model returns an invalid output or calls a tool incorrectly.
    # The default value (1) falls short with small local models.
    retries=4,
)


# @agent.tool_plain registers a function as a tool the model can decide to call.
# "plain" means the tool does not need context (RunContext).
# PydanticAI uses the type hints and the docstring to describe the tool to the model.
@agent.tool_plain
def sum_numbers(x: int, y: int) -> int:
    """Add two integers."""
    return calculator.sum(x, y)


@agent.tool_plain
def multiply_numbers(x: int, y: int) -> int:
    """Multiply two integers."""
    return calculator.multiply(x, y)


async def ask(question: str) -> MathAnswer | UnsupportedOperation:
    # Entry point shared with the other agents: takes the question and returns the typed output.
    result = await agent.run(question)
    return result.output
