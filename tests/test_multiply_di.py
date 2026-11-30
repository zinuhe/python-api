from fastapi.testclient import TestClient

from app.main import app, get_calculator

client = TestClient(app)


# Normal test: uses the real calculator that get_calculator() provides.
def test_multiply_with_real_calculator():
    response = client.get("/multiply", params={"x": 4, "y": 5})

    assert response.status_code == 200
    assert response.json() == {"x": 4, "y": 5, "result": 20}


# DI test: we replace the dependency with a fake calculator.
# The result 999 cannot come from a real multiplication, so if it shows up,
# it proves the handler used the injected dependency and not one it created itself.
def test_multiply_with_fake_calculator():
    class FakeCalculator:
        def multiply(self, x: int, y: int) -> int:
            return 999

    app.dependency_overrides[get_calculator] = lambda: FakeCalculator()
    try:
        response = client.get("/multiply", params={"x": 4, "y": 5})
    finally:
        # We always clear the override so it does not affect other tests.
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"x": 4, "y": 5, "result": 999}


# FastAPI validates the types before reaching the handler: x is not an integer.
def test_multiply_rejects_non_integer():
    response = client.get("/multiply", params={"x": "abc", "y": 5})

    assert response.status_code == 422
