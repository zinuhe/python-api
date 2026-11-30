# Class that groups math operations.
# Being in its own module, it can be imported from app/main.py or other modules.
class Calculator:
    # Instance method: takes two integers and returns their sum.
    # "self" is the reference to the current Calculator object (required in instance methods).
    def sum(self, x: int, y: int) -> int:
        return x + y

    # Same as sum(), but multiplies. Used in the /multiply endpoint, which receives the calculator via DI.
    def multiply(self, x: int, y: int) -> int:
        return x * y
