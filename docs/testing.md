
# Backend Testing

## REQ5 - Code Coverage

Backend tests are written using Pytest and pytest-cov. A separate PostgreSQL database runs in Docker to avoid affecting the application data during testing.

## Test Files

- `backend/tests/conftest.py` - Test setup, database and JWT authentication.
- `backend/tests/test_api.py` - Backend API tests.
- `backend/requirements-test.txt` - Testing dependencies.
- `compose.test.yml` - Docker test environment.

## Test Cases

- Backend health check.
- Missing, invalid and expired JWT tokens.
- Empty and whitespace-only list names.
- Invalid item quantities.
- Creating, reading, updating and deleting grocery lists.
- Creating, reading, updating and deleting grocery items.
- Private list access.
- Viewer permissions.

## Results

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
The new microservices have not yet been included in the coverage measurement.

## How to Run the Tests

Start Docker and run the following command from the project root:

```bash
docker compose -p grocery-tests -f compose.test.yml up --abort-on-container-exit --exit-code-from tests
```

## View Coverage Results

Overall coverage report:

```powershell
Start-Process ".\reports\htmlcov\index.html"
```

Coverage for each backend function:

```powershell
Start-Process ".\reports\htmlcov\function_index.html"
```
