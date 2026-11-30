from typing import Literal

from pydantic import BaseModel


# Shared typed output: all the agents (PydanticAI, OpenAI Agents SDK...) return this same class,
# so the endpoint and the tests do not depend on the framework that produces it.
class MathAnswer(BaseModel):
    # Literal limits the allowed values: this way every model must use exactly one of these two
    # names, instead of inventing variants ("multiplication", "multiplicación", etc.).
    operation: Literal["sum", "multiply"]
    x: int
    y: int
    result: int
    explanation: str


# Second possible output: the agent returns it when the question asks for something it cannot do
# (for example a division). Without this option, the model would have no valid output for that case
# and the request would end in a 500 error. The endpoint turns it into a 422 with a clear message.
class UnsupportedOperation(BaseModel):
    reason: str
