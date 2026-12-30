# Grocery List

A web application for creating grocery lists and sharing them with others. It is built as **microservices** in Python and
React, communicates through **RabbitMQ**, and is deployed to **Kubernetes** automatically with GitHub Actions and Argo CD.

**Live:** https://group-13-m7011e-ltu.se · **API documentation:** https://group-13-m7011e-ltu.se/api-docs

![Grocery List in the browser: a list with items, amounts and members](docs/images/app.png)

This project was made for the course **M7011E Design of Dynamic Web Systems** at Luleå University of Technology, following
the course instructions at [eislab-cps/m7011e](https://github.com/eislab-cps/m7011e).

## What it does
- Create lists with items, amounts and a link to the recipe, and tick items off while shopping.
- Import a recipe from another website: the ingredients become items, and the amounts follow the number of servings.
- Share a list with others as **editor** or **viewer**. The interface adapts to what each person may do.
- See other people's changes within a few seconds, without reloading the page.
- Delete the account, which also removes the user's data from every service.

![An imported recipe with its number of servings and instructions](docs/images/recipe.png)

Recipes can be imported from websites that describe them in the [schema.org](https://schema.org/Recipe) format, for
example ICA.se and Köket.se.

## Architecture

```mermaid
flowchart LR
    browser["React frontend"] --> ingress["Ingress<br/>(HTTPS)"]
    ingress --> keycloak["Keycloak<br/>login"]
    ingress --> users["user-service"]
    ingress --> lists["list-service"]
    ingress --> items["item-service"]
    ingress --> notifications["notification-service"]
    ingress --> recipes["recipe-service"]
    users & lists & items & notifications & recipes <-.->|events| rabbit["RabbitMQ"]
```

Each service has its own PostgreSQL database and can be updated and restarted on its own. Services tell each other what has
happened through events. An event is saved in the same transaction as the change it describes (the outbox pattern), so
nothing is lost if RabbitMQ or another service is down for a while.

The first version (v1) was a single Flask application. It is kept in `backend/` for comparison.

## Technology

| Area | Used |
| --- | --- |
| Frontend | React, Vite, TanStack Query |
| Backend | Python, Flask, Gunicorn |
| Data and messages | PostgreSQL, RabbitMQ |
| Login | Keycloak (OpenID Connect, JWT) |
| Deployment | Docker, Kubernetes (K3s), Helm, Traefik, cert-manager with Let's Encrypt |
| CI/CD | GitHub Actions, GitHub Container Registry, Argo CD |
| Testing | pytest, Locust |
| API documentation | OpenAPI, Swagger UI |

## Results
- **Load test:** 100 simultaneous users and 87 requests per second without a single failure, on one PC. The analysis found
  that PostgreSQL is likely to be the first bottleneck.
- **Tests:** run on every push. The build stops if less than 50 % of the backend code is covered.
- **Deployment:** a push to `main` is tested, built and rolled out to the cluster without manual steps.

## Documentation

| Document | About |
| --- | --- |
| [Architecture](docs/architecture.md) | C4 diagrams, how the parts work together, and why |
| [Database design](docs/database.md) | Schema, choice of database and design decisions |
| [Security](docs/security.md) | Login, permissions, SQL injection, XSS, SSRF and certificates |
| [Privacy and ethics](docs/privacy-and-ethics.md) | GDPR, what data is stored, and an ethical analysis |
| [Performance](docs/performance.md) | Load tests and bottlenecks |
| [Connection pool experiment](docs/connection-pool-experiment.md) | Does reusing database connections help? A comparison with 20 runs |
| [Testing](docs/testing.md) | How the backend is tested |

## Run it locally
You need Docker with Docker Compose, and Bash (on Windows, use WSL).

**1. Create a file called `.env`** in the project folder. Choose your own passwords, with only letters and numbers:
```bash
POSTGRES_USER=grocery
POSTGRES_PASSWORD=changeme
POSTGRES_DB=grocery
KEYCLOAK_DB_PASSWORD=changeme
KEYCLOAK_ADMIN_PASSWORD=changeme
KEYCLOAK_ADMIN_CLIENT_SECRET=changeme
RABBITMQ_USER=grocery
RABBITMQ_PASSWORD=changeme
```

**2. Start everything:**
```bash
docker compose up -d --build
```

**3. Set up the login**, only the first time. Open Keycloak at http://localhost:8081 and log in as `admin` with
`KEYCLOAK_ADMIN_PASSWORD`.
1. Create a realm called `grocery`.
2. In that realm, create a client with the ID `grocery-frontend`. Leave **Client authentication** off. Set
   **Valid redirect URIs** to `http://localhost:8080/*` and **Web origins** to `http://localhost:8080`.
3. Under **Realm settings > Login**, turn on **User registration**.

Then let user-service delete accounts, with the same secret as in `.env`:
```bash
docker compose exec -T -e CLIENT_SECRET="your KEYCLOAK_ADMIN_CLIENT_SECRET" keycloak bash -s < deploy/keycloak-setup.sh
```

**4. Open the application** at http://localhost:8080 and register a user.

| Address | What |
| --- | --- |
| http://localhost:8080 | The application |
| http://localhost:8000/api-docs | API documentation |
| http://localhost:8081 | Keycloak |
| http://localhost:15672 | RabbitMQ management |

## Run the tests
```bash
docker compose -p grocery-ms-tests -f compose.microservices.test.yml up --abort-on-container-exit --exit-code-from tests
```
[docs/testing.md](docs/testing.md) covers the tests of v1, and [loadtest/README.md](loadtest/README.md) the load tests.

## Project structure
```
frontend/     React application
services/     The five microservices, and the code they share in common/
backend/      v1, the original single application
gateway/      nginx configuration that replaces the Ingress locally
deploy/       Helm chart, Argo CD application and Keycloak script
tests/        Tests of the microservices
loadtest/     Load tests and their results
docs/         Documentation
```

## Authors
[KasiisaK](https://github.com/KasiisaK) and [Ahmad Allahham](https://github.com/1Ahm1)
