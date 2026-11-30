import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import ollama
import openai
import uvicorn
from agents.exceptions import (
    AgentsException,
    MaxTurnsExceeded,
    ModelBehaviorError,
    ModelRefusalError,
    ModelTimeoutError,
)
from agents.exceptions import UserError as AgentsUserError
from fastapi import Depends, FastAPI, HTTPException
from langchain.agents.structured_output import StructuredOutputError
from langchain_core.exceptions import LangChainException
from langgraph.errors import GraphRecursionError
from pydantic_ai.exceptions import (
    AgentRunError,
    ContentFilterError,
    ModelAPIError,
    UnexpectedModelBehavior,
    UserError,
)

# We import the Calculator class from app/calculator.py.
# Since we are inside the "app" package, the import uses the full path from the project root.
from app.calculator import Calculator

# The agents live in app/agents/: pydanticai.py (PydanticAI), openai_agents.py (OpenAI Agents SDK)
# and langchain_agent.py (LangChain). Each one exposes ask(question). We use them in /ask_agent1,
# /ask_agent2 and /ask_agent3.
# The output (MathAnswer, UnsupportedOperation) is in app/schemas.py, shared by all of them.
from app.agents import langchain_agent, openai_agents, pydanticai
from app.agents.pydanticai import MODEL, ollama_problem
from app.schemas import MathAnswer, UnsupportedOperation

logger = logging.getLogger(__name__)

# Fixed messages for the ask endpoints: they never include model text or internal details.
UNSUPPORTED_DETAIL = "Operation not supported. Available operations: sum, multiply."
MODEL_ERROR_DETAIL = "The AI model failed or is unavailable."

# Uvicorn's logger: its messages come out with the same format (INFO:     ...) and level as the
# startup ones. With logging.getLogger(__name__) the info messages would not show (the default
# level is WARNING).
startup_logger = logging.getLogger("uvicorn.error")


# lifespan: code that runs on startup (before the yield) and on shutdown (after it).
# Uvicorn prints "Waiting for application startup" before and "Application startup complete" after,
# so our messages come out between those two lines.
@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_logger.info("AI model: %s", MODEL)
    problem = await ollama_problem()
    if problem:
        # Only a warning: the app starts anyway and the other endpoints keep working.
        startup_logger.warning(problem)
    yield
    # Whatever is written after the yield runs on shutdown (also useful to close connections).
    # Uvicorn's own "Shutting down" cannot be edited from the app, so this is a message of our own.
    startup_logger.info("👋 Bye!")


ASK_RESPONSES = {
    422: {"description": "Operation not supported"},
    502: {"description": "The AI model failed or is unavailable"},
}


# Logic shared by the /ask_agent* endpoints: runs the agent and translates its errors to HTTP codes.
# Each framework raises different exceptions, so each endpoint says which ones are its own:
#   unavailable:    the model does not respond or is misconfigured -> 502 (server error).
#   invalid_output: the model responded but never produced a valid output -> 422. With questions
#                   that are neither a sum nor a multiplication (a greeting, "2 to the power of 3")
#                   this is what usually happens, so it is treated as an unsupported operation.
#                   Known risk: a supported question the model fails to solve also comes out as 422.
#   failed:         any other agent failure -> 502.
# The messages sent to the client are fixed: the detail (and the model's reason) is only logged.
async def run_agent(
    ask: Callable[[str], Awaitable[MathAnswer | UnsupportedOperation]],
    question: str,
    *,
    unavailable: tuple[type[Exception], ...],
    invalid_output: tuple[type[Exception], ...],
    failed: tuple[type[Exception], ...],
) -> MathAnswer:
    try:
        output = await ask(question)
    except unavailable:
        logger.exception("The model is unavailable while answering %r", question)
        raise HTTPException(status_code=502, detail=MODEL_ERROR_DETAIL)
    except invalid_output:
        logger.warning("The model gave no valid output for %r", question, exc_info=True)
        raise HTTPException(status_code=422, detail=UNSUPPORTED_DETAIL)
    except failed:
        logger.exception("The agent failed while answering %r", question)
        raise HTTPException(status_code=502, detail=MODEL_ERROR_DETAIL)

    if isinstance(output, UnsupportedOperation):
        # The model's reason can come in any language, so it is only written to the log.
        logger.info("Unsupported operation for %r: %s", question, output.reason)
        raise HTTPException(status_code=422, detail=UNSUPPORTED_DETAIL)
    return output


# FastAPI application instance: the routes and the logic are defined here.
app = FastAPI(lifespan=lifespan)

# We create a Calculator object. We reuse it in the routes.
calculator = Calculator()

# @app.get("/") is a decorator that registers the function below as the handler
# for GET requests to the "/" route.
# When someone visits that address, FastAPI runs the function and returns its result as JSON.
@app.get("/")
async def inicio():
    return {"message": "Hello from FastAPI!"}

# Health check route: used to verify that the API is alive and responding.
# Tools such as Docker, Kubernetes or load balancers usually query it periodically.
@app.get("/health")
async def health():
    return {"status": "ok"}

# Handler that calls the sum() method of the Calculator class.
# The x and y parameters are received as query params, for example: /sum?x=2&y=3
# FastAPI automatically converts the values to int and validates that they are numbers.
@app.get("/sum")
async def suma(x: int, y: int):
    result = calculator.sum(x, y)
    return {"x": x, "y": y, "result": result}

# --- Dependency injection (DI) ---
# "Provider" function: it tells FastAPI how to create the dependency.
# If the calculator needs configuration tomorrow, only this function has to change.
def get_calculator() -> Calculator:
    return Calculator()

# Compare with /sum: there the handler uses the global "calculator" variable (created by main.py).
# Here the handler receives the calculator as a parameter: Depends(get_calculator) makes
# FastAPI call get_calculator() on every request and pass the result in as "calc".
# The handler does not know how the calculator is created, and in tests it can be replaced
# with app.dependency_overrides[get_calculator].
@app.get("/multiply")
async def multiplicacion(x: int, y: int, calc: Calculator = Depends(get_calculator)):
    result = calc.multiply(x, y)
    return {"x": x, "y": y, "result": result}

# Natural-language question, for example: /ask_agent1?question=what is 6 times 7
# The agent decides which tool (sum or multiplication) to use and returns a MathAnswer.
# Annotating the return type as MathAnswer makes FastAPI document and validate the response.
#
# The endpoints do the same thing with different frameworks, so they can be compared:
#   /ask_agent1: PydanticAI (app/agents/pydanticai.py)
#   /ask_agent2: OpenAI Agents SDK (app/agents/openai_agents.py), also with Ollama
#   /ask_agent3: LangChain (app/agents/langchain_agent.py), also with Ollama
#
# Response codes (see run_agent):
#   200: operation solved (MathAnswer).
#   422: the question asks for something unsupported (for example a division), or the model did
#        not produce a valid output. Client error.
#   502: the model is not available (Ollama off, no API key, HTTP error...). Server error,
#        with a generic message: the detail is logged, not sent to the client.
@app.get("/ask_agent1", responses=ASK_RESPONSES)
async def ask_agent1(question: str) -> MathAnswer:
    return await run_agent(
        pydanticai.ask,
        question,
        # Connection, HTTP, content filter or configuration (Ollama off, missing API key).
        unavailable=(ModelAPIError, ContentFilterError, UserError),
        # The model did not produce a valid output after all the retries.
        invalid_output=(UnexpectedModelBehavior,),
        failed=(AgentRunError,),
    )


@app.get("/ask_agent2", responses=ASK_RESPONSES)
async def ask_agent2(question: str) -> MathAnswer:
    return await run_agent(
        openai_agents.ask,
        question,
        # OpenAI client errors (connection, HTTP, timeout) or SDK configuration errors.
        unavailable=(openai.OpenAIError, ModelTimeoutError, AgentsUserError),
        # Invalid output, too many turns without reaching an answer, or the model refused.
        invalid_output=(ModelBehaviorError, MaxTurnsExceeded, ModelRefusalError),
        failed=(AgentsException,),
    )


@app.get("/ask_agent3", responses=ASK_RESPONSES)
async def ask_agent3(question: str) -> MathAnswer:
    return await run_agent(
        langchain_agent.ask,
        question,
        # Ollama not reachable (httpx errors) or an HTTP error from it, such as a model not pulled.
        unavailable=(httpx.HTTPError, ollama.ResponseError),
        # The model never delivered a valid structured output, or the agent loop went on too long.
        invalid_output=(
            langchain_agent.NoStructuredOutput,
            StructuredOutputError,
            GraphRecursionError,
        ),
        failed=(LangChainException,),
    )

# The if __name__ == "__main__" block only runs when you launch this file
# directly (python -m app.main), not when another module imports it.
# This prevents the server from starting by accident.
if __name__ == "__main__":
    # Here we pass 'app' as an object, so there is no need to write "app.main:app" as a string.
    # This form has no --reload. For automatic reload, use:
    #     uvicorn.run("app.main:app", reload=True)
    # In that case the module name must be given as a string.
    uvicorn.run(app, host="127.0.0.1", port=8000)
