import pytest
from fastapi.testclient import TestClient
from pydantic_ai import models
from pydantic_ai.exceptions import ModelConnectionError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel

from app.agents.pydanticai import agent, multiply_numbers, sum_numbers
from app.main import app

client = TestClient(app)

# Safety net: if any test tried to call a real model, it fails instead of spending tokens.
models.ALLOW_MODEL_REQUESTS = False


# The tools are plain Python functions, so they can be tested without an agent or a model.
def test_tools_call_the_calculator():
    assert sum_numbers(2, 3) == 5
    assert multiply_numbers(6, 7) == 42


# TestModel is a fake PydanticAI model: it does not call any API.
# custom_output_args fixes the final answer that "the model returns".
# With this we test the endpoint (route, validation and output format) without an API key.
def test_ask_returns_typed_answer():
    fake = TestModel(
        custom_output_args={
            "operation": "multiply",
            "x": 6,
            "y": 7,
            "result": 42,
            "explanation": "6 times 7",
        }
    )

    with agent.override(model=fake):
        response = client.get("/ask_agent1", params={"question": "what is 6 times 7"})

    assert response.status_code == 200
    assert response.json() == {
        "operation": "multiply",
        "x": 6,
        "y": 7,
        "result": 42,
        "explanation": "6 times 7",
    }


# FunctionModel lets us write the model's "script" by hand:
#   turn 1: the model asks to call the multiply_numbers(6, 7) tool
#   turn 2: now with the tool's result, it delivers the final answer.
# If the endpoint's result is 42, it is because the tool really ran
# (it called Calculator.multiply) and the agent used its result.
def test_ask_runs_the_tool_through_the_agent():
    def scripted_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tool_return = next(
            (
                part
                for message in messages
                for part in message.parts
                if isinstance(part, ToolReturnPart)
            ),
            None,
        )
        if tool_return is None:
            return ModelResponse(
                parts=[ToolCallPart("multiply_numbers", {"x": 6, "y": 7})]
            )
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    {
                        "operation": "multiply",
                        "x": 6,
                        "y": 7,
                        "result": tool_return.content,
                        "explanation": "used multiply_numbers",
                    },
                )
            ]
        )

    with agent.override(model=FunctionModel(scripted_model)):
        response = client.get("/ask_agent1", params={"question": "what is 6 times 7"})

    assert response.status_code == 200
    assert response.json()["result"] == 42


# "question" is required: FastAPI responds 422 before reaching the agent.
def test_ask_requires_question():
    response = client.get("/ask_agent1")

    assert response.status_code == 422


# If the agent decides the question is not supported (for example a division), it returns
# UnsupportedOperation. The endpoint turns it into a 422 with a clear message (client error).
def test_ask_unsupported_operation_returns_422():
    def scripted_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        # We pick the UnsupportedOperation output tool among the available ones.
        tool = next(t for t in info.output_tools if t.name.endswith("UnsupportedOperation"))
        return ModelResponse(parts=[ToolCallPart(tool.name, {"reason": "division is not available"})])

    with agent.override(model=FunctionModel(scripted_model)):
        response = client.get("/ask_agent1", params={"question": "what is 10 divided by 5"})

    assert response.status_code == 422
    # The message is fixed: the model's reason ("division is not available") is not exposed.
    assert response.json() == {
        "detail": "Operation not supported. Available operations: sum, multiply."
    }


# If the model is not available (Ollama off, HTTP error...), it is a server error:
# 502 with a generic message, without leaking the internal detail to the client.
def test_ask_returns_502_when_the_model_is_unavailable():
    def broken_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelConnectionError("test-model", "secret internal detail")

    with agent.override(model=FunctionModel(broken_model)):
        response = client.get("/ask_agent1", params={"question": "what is 6 times 7"})

    assert response.status_code == 502
    assert response.json() == {"detail": "The AI model failed or is unavailable."}
    assert "secret" not in response.text


# If the model responds but never manages a valid output (it usually happens with questions that
# are neither a sum nor a multiplication), it is treated as an unsupported operation: 422, not 502.
def test_ask_returns_422_when_the_model_gives_no_valid_output():
    def rambling_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        # It always calls the output tool with invalid arguments.
        tool = next(t for t in info.output_tools if t.name.endswith("MathAnswer"))
        return ModelResponse(parts=[ToolCallPart(tool.name, {"operation": "power"})])

    with agent.override(model=FunctionModel(rambling_model)):
        response = client.get("/ask_agent1", params={"question": "what is 2 to the power of 3"})

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Operation not supported. Available operations: sum, multiply."
    }
