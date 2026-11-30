# python-api
About APIs

A simple FastAPI API that exposes sum and multiplication, plus three endpoints with an AI agent that do the same thing with different frameworks: `/ask_agent1` (PydanticAI), `/ask_agent2` (OpenAI Agents SDK) and `/ask_agent3` (LangChain).

## Installation

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# To run the tests (adds pytest and httpx)
pip install -r requirements-dev.txt
```

## Running

From the project root:

```
# Development with reload
uvicorn app.main:app --reload

# Development with reload (using the venv's uvicorn directly, without activating it)
.venv/bin/uvicorn app.main:app --reload

# Development
python -m app.main

# Production
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4

# Gunicorn as the process manager, with Uvicorn workers
It is the classic option for production on your own servers. Gunicorn manages the processes (restarts the ones that fail, spreads the load) and Uvicorn serves the async requests.
gunicorn app.main:app -k uvicorn.workers.UvicornWorker --workers 4 --bind 0.0.0.0:8000

# Docker
# docker build creates the image following the Dockerfile, and docker run starts a container from it.
# -p 8000:8000 connects port 8000 of your machine to the container's, it is still opened at http://127.0.0.1:8000/
docker build -t my-project .
docker run -p 8000:8000 my-project
```

Then try it in the browser:

- http://127.0.0.1:8000/ (welcome message)
- http://127.0.0.1:8000/health (API status)
- http://127.0.0.1:8000/sum?x=2&y=3 (returns 5; uses the global calculator, no DI)
- http://127.0.0.1:8000/multiply?x=4&y=5 (returns 20; receives the calculator through dependency injection)
- http://127.0.0.1:8000/ask_agent1?question=what is 6 times 7 (PydanticAI agent; uses local Ollama by default, see below)
- http://127.0.0.1:8000/ask_agent2?question=what is 6 times 7 (the same agent with the OpenAI SDK, also with Ollama)
- http://127.0.0.1:8000/ask_agent3?question=what is 6 times 7 (the same agent with LangChain, also with Ollama)
- http://127.0.0.1:8000/docs (interactive documentation)

## Agent with PydanticAI (`/ask_agent1`)

The code is in `app/agents/pydanticai.py` (the typed output, `MathAnswer` and `UnsupportedOperation`, is in `app/schemas.py` and is the same for all the agents). An agent receives a question in natural language, decides whether to use the sum or the multiplication, calls `Calculator` as a tool and returns a typed answer (`MathAnswer`: `operation`, `x`, `y`, `result`, `explanation`).

- **API key (only if you use Anthropic):** with Anthropic every request consumes tokens. Define the key in your terminal before starting the app, without writing it in files of the repo:

  ```
  export ANTHROPIC_API_KEY=...
  ```

- **Changing the model:** the model is read from the `MODEL` environment variable (format `provider:model`). If you do not define it, it uses `ollama:qwen2.5:7b` (local Ollama, `OLLAMA_BASE_URL` defaults to `http://localhost:11434/v1`). To use Anthropic: `export ANTHROPIC_API_KEY=...` and `export MODEL=anthropic:claude-sonnet-5-5`.
- **Free local model with Ollama (for testing):**

  ```
  brew install ollama
  ollama serve                  # leave it running in another terminal
  ollama pull qwen2.5:7b        # ~4.7 GB

  export MODEL=ollama:qwen2.5:7b
  export OLLAMA_BASE_URL=http://localhost:11434/v1
  .venv/bin/uvicorn app.main:app --reload
  ```

  Tested with `/ask_agent1`: `qwen2.5:7b` (recommended, ~2-5 s per question) and `qwen3:8b` (it also gets it right, but it is much slower because it "thinks" before answering). The `llama` models (`llama3.2:1b`, `llama3.1:8b`) failed: they do not return the `MathAnswer` format reliably.
- **Without Ollama running (or without a key if you use Anthropic):** the app starts normally and the other endpoints work. Only the `/ask_agent*` endpoints respond 502 (the agent checks the model when the request is made, not on import).
- **Startup messages:** between `Waiting for application startup` and `Application startup complete` the app logs the model in use (`AI model: ...`). If you use Ollama, it also checks that it responds and that the model is pulled; if not, it prints a `WARNING` with the command to fix it (`ollama serve` or `ollama pull ...`). It is only a warning: the app starts anyway. The code is in the `lifespan` of `app/main.py`.
- **Response codes of the `/ask_agent*` endpoints:**
  - `200`: operation solved (`MathAnswer`).
  - `422`: the question asks for something unsupported (subtraction, division, a greeting...), or the model responded but did not produce a valid output after the retries. Example: `{"detail": "Operation not supported. Available operations: sum, multiply."}`. It is a client error, not a server one. Known limitation: a supported question that the model fails to solve also comes out as 422.
  - `502`: the model is not available (Ollama off, no API key, HTTP error). Generic message `"The AI model failed or is unavailable."`; the detail is logged and not sent to the client.
- **Try it:**

  ```
  curl -s "http://127.0.0.1:8000/ask_agent1?question=what%20is%206%20times%207" | jq
  ```

## Same agent with the OpenAI Agents SDK (`/ask_agent2`)

`app/agents/openai_agents.py` does the same as `pydanticai.py` (same tools, same instructions, same classes from `app/schemas.py`) but with the OpenAI SDK, connected to Ollama. It is useful to compare the two frameworks side by side:

```
curl -s "http://127.0.0.1:8000/ask_agent2?question=what%20is%206%20times%207" | jq
```

- The response codes are the same as in `/ask_agent1` (`main.py` translates them with the shared `run_agent` function; each framework raises different exceptions and each endpoint says which ones are its own).
- It can also be tried on its own, without the API: `.venv/bin/python -m app.agents.openai_agents "what is 6 times 7"`.
- The model is changed with `OPENAI_AGENTS_MODEL` (default `qwen2.5:7b`; `/ask_agent1` uses `MODEL`). The SDK's traces are disabled so an `OPENAI_API_KEY` is not needed.
- With `qwen2.5:7b`, in manual tests (few runs), the PydanticAI agent correctly rejected subtraction and division, while the OpenAI SDK one solved them its own way with a sum or a multiplication.

## Same agent with LangChain (`/ask_agent3`)

`app/agents/langchain_agent.py` does the same as the other two (same tools, same instructions, same classes from `app/schemas.py`) but with LangChain (`create_agent` and `langchain-ollama`), connected to Ollama:

```
curl -s "http://127.0.0.1:8000/ask_agent3?question=what%20is%206%20times%207" | jq
```

- The response codes are the same as in the other endpoints (shared `run_agent` function).
- It can also be tried on its own, without the API: `.venv/bin/python -m app.agents.langchain_agent "what is 6 times 7"`.
- The model is changed with `LANGCHAIN_MODEL` (default `qwen2.5:7b`). `langchain-ollama` talks to Ollama's native API, so it uses `OLLAMA_BASE_URL` without the `/v1` at the end.
- The file is named `langchain_agent.py` so it is not confused with the `langchain` library.
- **LangChain does not retry when the model answers in plain text** instead of calling the output tool (the run just ends with no structured answer, and small local models do this very often). `ask()` retries by hand up to 3 times, keeping the conversation and adding a reminder; if the model still does not comply, the endpoint responds 422. LangChain's `ProviderStrategy` would force the format, but it does not accept a union of two classes.
- Results with `qwen2.5:7b` (manual tests, few runs): `/ask_agent1` and `/ask_agent3` correctly rejected division, subtraction and a greeting, while `/ask_agent2` solved division and subtraction its own way. `/ask_agent3` needed the retry for supported questions (one or two extra model calls per question).

## Tests

```
.venv/bin/python -m pytest -v
```

- `tests/test_multiply_di.py`: tests `/multiply` and replaces the calculator with `app.dependency_overrides`.
- `tests/test_ask_agent2.py`: tests `/ask_agent2` without network or Ollama, by replacing `Runner.run` (the OpenAI SDK has no fake model like `TestModel`). It also checks that the agent registers the tools and uses the shared classes.
- `tests/test_ask_agent3.py`: tests `/ask_agent3` without network or Ollama, by replacing the agent's `ainvoke`. It also checks the manual retry.
- `tests/test_ask_agent1.py`: tests `/ask_agent1` **without an API key and without calling the real model**, using PydanticAI's `TestModel` and `FunctionModel` (fake models). `models.ALLOW_MODEL_REQUESTS = False` makes the test fail if anything tried to call a real model.
- `tests/test_startup.py`: tests the startup check (model in use and Ollama warnings), simulating Ollama.

## Trying the endpoints from the terminal

With the API running at `127.0.0.1:8000`. The quotes around URLs containing `&` are necessary, because otherwise zsh interprets the `&` as "run in the background".

### curl + jq

`curl` comes installed on macOS. `jq` formats the JSON (indentation and colors).

```
# Install jq
brew install jq

# Try it (-s removes curl's progress bar)
curl -s http://127.0.0.1:8000/ | jq
curl -s http://127.0.0.1:8000/health | jq
curl -s "http://127.0.0.1:8000/sum?x=2&y=3" | jq
```

### curl + python -m json.tool

It needs nothing installed, only Python. The format is the same, but without colors.

```
curl -s http://127.0.0.1:8000/ | python3 -m json.tool
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
curl -s "http://127.0.0.1:8000/sum?x=2&y=3" | python3 -m json.tool
```

To see the status code and the headers (for example, the 422 when x is not a number), use `curl -i` without the pipe:

```
curl -i "http://127.0.0.1:8000/sum?x=abc&y=3"
```

---
## Workers in Uvicorn

A worker is an independent process that runs a copy of your application and serves requests. If you configure --workers 4, Uvicorn launches four processes, each with its own copy of the app, and spreads the requests among them.

Why is it useful? Python runs only one thread of code at a time per process (because of the GIL), so with a single process you only use one CPU core. With several workers you can take advantage of several cores. Also, if one process hangs or fails, the others keep serving.

Watch out for two things:
- Each worker has its own memory. If you store data in a global variable (a counter, an in-memory cache), each process will have its own copy and the values are not shared. Databases or Redis are used for that.
- With async, a single worker already serves many concurrent requests while waiting for I/O (database, calls to an LLM). Workers multiply capacity mostly for tasks with a lot of CPU computation.


## Gunicorn

Gunicorn is a Python WSGI/ASGI server that works as a process manager. In this case it does not serve the HTTP requests by itself; what it does is:

Launch and keep alive a fixed number of workers.
Automatically restart the ones that fail.
Handle restarts with no downtime (graceful reload).

That is why it is combined with Uvicorn workers: Gunicorn manages the processes and each of those processes is a UvicornWorker that does speak HTTP and runs the async app.

## Which one to use?
Uvicorn alone with --workers: enough for many cases, especially if the platform (Docker, Kubernetes, Cloud Run) already restarts containers that fail and scales replicas for you.
Gunicorn + UvicornWorker: useful on your own servers or VMs where you want a robust process manager on top of Uvicorn.

In containers, the usual approach today is one Uvicorn instance per container and scaling with more containers, instead of many workers inside one.
