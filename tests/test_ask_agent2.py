from types import SimpleNamespace

import httpx
import openai
import pytest
from agents.exceptions import MaxTurnsExceeded, ModelBehaviorError, ModelTimeoutError
from fastapi.testclient import TestClient

from app.agents import openai_agents
from app.main import app
from app.schemas import MathAnswer, UnsupportedOperation

client = TestClient(app)

UNSUPPORTED = {"detail": "Operation not supported. Available operations: sum, multiply."}
MODEL_ERROR = {"detail": "The AI model failed or is unavailable."}


# The OpenAI SDK has no fake model like PydanticAI's TestModel, so we replace Runner.run (the one
# that would call the model) with a function that returns whatever we want or raises an error.
# This way we test the endpoint (route, output format and codes) without Ollama or network.
# monkeypatch undoes the change when each test ends.
def fake_run(monkeypatch, *, output=None, error=None):
    async def run(agent, question):
        if error is not None:
            raise error
        return SimpleNamespace(final_output=output)

    monkeypatch.setattr(openai_agents.Runner, "run", run)


# Importing the module only builds the agent: it does not call any model or the network.
def test_agent_registers_the_calculator_tools():
    assert {tool.name for tool in openai_agents.agent.tools} == {
        "sum_numbers",
        "multiply_numbers",
    }


# Guarantees the goal of app/schemas.py: both agents return the same classes.
def test_agent_uses_the_shared_output_classes():
    assert openai_agents.agent.output_type == MathAnswer | UnsupportedOperation


def test_ask_agent2_returns_typed_answer(monkeypatch):
    answer = MathAnswer(operation="multiply", x=6, y=7, result=42, explanation="6 times 7")
    fake_run(monkeypatch, output=answer)

    response = client.get("/ask_agent2", params={"question": "what is 6 times 7"})

    assert response.status_code == 200
    assert response.json() == answer.model_dump()


def test_ask_agent2_requires_question():
    assert client.get("/ask_agent2").status_code == 422


def test_ask_agent2_unsupported_operation_returns_422(monkeypatch):
    fake_run(monkeypatch, output=UnsupportedOperation(reason="division is not available"))

    response = client.get("/ask_agent2", params={"question": "what is 10 divided by 5"})

    assert response.status_code == 422
    # The message is fixed: the model's reason is not exposed to the client.
    assert response.json() == UNSUPPORTED


@pytest.mark.parametrize(
    "error",
    [ModelBehaviorError("bad json"), MaxTurnsExceeded("too many turns")],
)
def test_ask_agent2_returns_422_when_the_model_gives_no_valid_output(monkeypatch, error):
    fake_run(monkeypatch, error=error)

    response = client.get("/ask_agent2", params={"question": "what is 2 to the power of 3"})

    assert response.status_code == 422
    assert response.json() == UNSUPPORTED


@pytest.mark.parametrize(
    "error",
    [
        openai.APIConnectionError(request=httpx.Request("POST", "http://ollama.test")),
        ModelTimeoutError(30),
    ],
)
def test_ask_agent2_returns_502_when_the_model_is_unavailable(monkeypatch, error):
    fake_run(monkeypatch, error=error)

    response = client.get("/ask_agent2", params={"question": "what is 6 times 7"})

    assert response.status_code == 502
    assert response.json() == MODEL_ERROR
