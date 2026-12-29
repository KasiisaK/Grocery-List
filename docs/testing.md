
# Backend Testing

## Code Coverage

Backend tests are written using Pytest and pytest-cov. A separate PostgreSQL database runs in Docker to avoid affecting the application data during testing.

## Test Files

- `backend/tests/conftest.py` - Test setup, database and JWT authentication.
- `backend/tests/test_api.py` - Backend API tests.
- `backend/requirements-test.txt` - Testing dependencies.
- `compose.test.yml` - Docker test environment.
- `tests/microservices/conftest.py` - The same for the microservices, one database for each service.
- `tests/microservices/test_api.py` - Tests of the microservices.
- `tests/microservices/test_recipes.py` - Tests of the recipe import.
- `compose.microservices.test.yml` - Docker test environment for the microservices.

## Test Cases

- Backend health check.
- Missing, invalid and expired JWT tokens.
- Empty and whitespace-only list names.
- Invalid item quantities.
- Creating, reading, updating and deleting grocery lists.
- Creating, reading, updating and deleting grocery items.
- Private list access.
- Viewer permissions.

The microservices are also tested for:

- API documentation that matches the endpoints in the code.
- Account deletion, also when Keycloak fails.
- Events that are delivered twice or in the wrong order.
- Reading recipes: 26 ways to write an ingredient, and pages with and without a recipe.
- Blocked addresses for recipe links, also after a redirect. No test uses the internet.
- Changing the number of servings, and amounts that were changed by hand.

## Results

### v1

Tested on 3 December 2026.

| Metric | Result |
|---|---:|
| Total tests | 15 |
| Passed | 15 |
| Failed | 0 |
| Total statements | 346 |
| Covered statements | 257 |
| Missing statements | 89 |

| Actual coverage | **74.28%** |

The original Flask backend achieved 74.28% coverage.
The test run fails if coverage falls below 50%.

### Microservices

Tested on 29 December 2026.

| Metric | Result |
|---|---:|
| Total tests | 108 |
| Passed | 108 |
| Failed | 0 |
| Total statements | 977 |
| Covered statements | 722 |
| Missing statements | 255 |

| Actual coverage | **74%** |

Most of what is missing is `common/events.py`: the tests call the event handlers directly, without RabbitMQ.

## How to Run the Tests

Start Docker and run the following command from the project root:

```bash
docker compose -p grocery-tests -f compose.test.yml up --abort-on-container-exit --exit-code-from tests
```

For the microservices:

```bash
docker compose -p grocery-ms-tests -f compose.microservices.test.yml up --abort-on-container-exit --exit-code-from tests
```

## View Coverage Results

The reports for the microservices are in `reports/microservices/htmlcov` instead.

Overall coverage report:

```powershell
Start-Process ".\reports\htmlcov\index.html"
```

Coverage for each backend function:

```powershell
Start-Process ".\reports\htmlcov\function_index.html"
```
