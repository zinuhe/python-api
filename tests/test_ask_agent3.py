import httpx
import ollama
import pytest
from fastapi.testclient import TestClient
from langchain.agents.structured_output import StructuredOutputError
from langgraph.errors import GraphRecursionError

from app.agents import langchain_agent
from app.main import app
from app.schemas import MathAnswer, UnsupportedOperation

client = TestClient(app)

UNSUPPORTED = {"detail": "Operation not supported. Available operations: sum, multiply."}
MODEL_ERROR = {"detail": "The AI model failed or is unavailable."}

ANSWER = MathAnswer(operation="multiply", x=6, y=7, result=42, explanation="6 times 7")


# LangChain has no fake model that fits our agent, so we replace the agent's ainvoke (the one that
# would call the model) with a function that returns what the script says or raises an error.
# Each item of "script" is a result dict, or an exception to raise. The calls are recorded in
# "calls" so tests can check what was sent. monkeypatch undoes the change when each test ends.
def fake_agent(monkeypatch, *script):
    calls = []
    steps = iter(script)

    async def ainvoke(state):
        calls.append(state["messages"])
        step = next(steps)
        if isinstance(step, Exception):
            raise step
        return step

    monkeypatch.setattr(langchain_agent.agent, "ainvoke", ainvoke)
    return calls


def final(output):
    return {"structured_response": output, "messages": []}


# Importing the module only builds the agent: it does not call any model or the network.
def test_tools_call_the_calculator():
    assert langchain_agent.sum_numbers.invoke({"x": 2, "y": 3}) == 5
    assert langchain_agent.multiply_numbers.invoke({"x": 6, "y": 7}) == 42


def test_ask_agent3_returns_typed_answer(monkeypatch):
    fake_agent(monkeypatch, final(ANSWER))

    response = client.get("/ask_agent3", params={"question": "what is 6 times 7"})

    assert response.status_code == 200
    assert response.json() == ANSWER.model_dump()


def test_ask_agent3_requires_question():
    assert client.get("/ask_agent3").status_code == 422


# Small models often answer in plain text instead of calling the output tool. LangChain does not
# retry in that case, so ask() does: it keeps the conversation and adds a reminder.
def test_ask_agent3_retries_when_the_model_answers_in_plain_text(monkeypatch):
    plain_text = {
        "structured_response": None,
        "messages": [{"role": "assistant", "content": "The result is 42."}],
    }
    calls = fake_agent(monkeypatch, plain_text, final(ANSWER))

    response = client.get("/ask_agent3", params={"question": "what is 6 times 7"})

    assert response.status_code == 200
    assert response.json() == ANSWER.model_dump()
    assert len(calls) == 2
    # The second attempt keeps what the model said and ends with the reminder.
    assert calls[1][0] == {"role": "assistant", "content": "The result is 42."}
    assert calls[1][-1] == {"role": "user", "content": langchain_agent.REMINDER}


# If the model never delivers the structured output, after all the attempts it is treated as an
# unsupported operation (422), like the other agents.
def test_ask_agent3_returns_422_when_the_model_never_gives_structured_output(monkeypatch):
    no_output = {"structured_response": None, "messages": []}
    calls = fake_agent(monkeypatch, *[no_output] * langchain_agent.MAX_ATTEMPTS)

    response = client.get("/ask_agent3", params={"question": "hello"})

    assert response.status_code == 422
    assert response.json() == UNSUPPORTED
    assert len(calls) == langchain_agent.MAX_ATTEMPTS


def test_ask_agent3_unsupported_operation_returns_422(monkeypatch):
    fake_agent(monkeypatch, final(UnsupportedOperation(reason="division is not available")))

    response = client.get("/ask_agent3", params={"question": "what is 10 divided by 5"})

    assert response.status_code == 422
    # The message is fixed: the model's reason is not exposed to the client.
    assert response.json() == UNSUPPORTED


@pytest.mark.parametrize(
    "error",
    [StructuredOutputError("bad output"), GraphRecursionError("too many steps")],
)
def test_ask_agent3_returns_422_on_invalid_output_errors(monkeypatch, error):
    fake_agent(monkeypatch, error)

    response = client.get("/ask_agent3", params={"question": "what is 2 to the power of 3"})

    assert response.status_code == 422
    assert response.json() == UNSUPPORTED


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("secret internal detail"),
        ollama.ResponseError("model 'x' not found", 404),
    ],
)
def test_ask_agent3_returns_502_when_the_model_is_unavailable(monkeypatch, error):
    fake_agent(monkeypatch, error)

    response = client.get("/ask_agent3", params={"question": "what is 6 times 7"})

    assert response.status_code == 502
    assert response.json() == MODEL_ERROR
    assert "secret" not in response.text
