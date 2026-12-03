
# Backend Testing

## REQ5 - Code Coverage

Backend tests are written using Pytest and pytest-cov. A separate PostgreSQL database runs in Docker to avoid affecting the application data during testing.

## Test Files

- `backend/tests/conftest.py` - Test setup, database and JWT authentication.
- `backend/tests/test_api.py` - API tests.
- `backend/requirements-test.txt` - Testing dependencies.
- `compose.test.yml` - Docker test environment.

## Test Cases

- Backend health check.
- Missing, invalid and expired JWT tokens.
- Creating and retrieving grocery lists.
- Empty and whitespace-only list names.
- Invalid item quantities.

## Results

Tested on 2 December 2026.

| Metric | Result |
|---|---:|
| Total tests | 11 |
| Passed | 11 |
| Failed | 0 |
| Total statements | 346 |
| Covered statements | 182 |
| Missing statements | 164 |
| Required coverage | 50% |
| Actual coverage | **52.60%** |

## How to Run the Tests

Start Docker Desktop and run the following command from the project root:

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
