# Architecture

Grocery List is a web application where people create grocery lists and share them with others. It consists of a
React frontend and five Python microservices that communicate through RabbitMQ. It runs on Kubernetes.

The architecture is described with the **C4 model**, which zooms in one step at a time:

| Level | Question it answers | Here |
| --- | --- | --- |
| 1. System context | Who uses the system, and what is outside it? | Section 1 |
| 2. Containers | Which running parts does it consist of? | Section 2 |
| 3. Components | What is inside one of those parts? | Section 3, for list-service |
| 4. Code | How is one component written? | Not drawn. The source code shows this better |

A *container* in C4 is any part that runs on its own, such as a web app or a database. It is not the same as a
Docker container, although here they are mostly the same things. Sections 4 and 5 add C4's supporting diagrams,
which show what happens over time (dynamic) and where everything runs (deployment).

**Colours in all diagrams:** dark blue = person, blue = our system or a part we wrote, light blue = a part inside
the one we zoom in on, green = ready-made software that we run ourselves, grey = outside the system.
Solid arrows are direct calls, dashed arrows are events through RabbitMQ.

## 1. System context (level 1)

```mermaid
flowchart TB
    user["<b>User</b><br/>[Person]<br/>Creates lists, shares them<br/>and ticks off items"]
    system["<b>Grocery List</b><br/>[Software system]<br/>Shared grocery lists with<br/>owner, editor and viewer roles"]
    letsencrypt["<b>Let's Encrypt</b><br/>[External system]<br/>Issues the TLS certificate"]
    websites["<b>Recipe websites</b><br/>[External system]<br/>For example ICA.se"]

    user -->|"Uses [HTTPS]"| system
    system -->|"Requests and renews<br/>the certificate [ACME]"| letsencrypt
    system -->|"Downloads recipes that<br/>users ask for [HTTPS]"| websites

    classDef person fill:#08427b,color:#fff,stroke:#052e56
    classDef own fill:#1168bd,color:#fff,stroke:#0b4884
    classDef external fill:#6b6b6b,color:#fff,stroke:#4a4a4a
    class user person
    class system own
    class letsencrypt,websites external
```

There is one type of user. What a person may do is decided per list: the same person can own one list and only
view another. Login is handled by Keycloak, which we run ourselves, so it is part of the system.

## 2. Containers (level 2)

```mermaid
flowchart TB
    user["<b>User</b><br/>[Person]"]

    subgraph system["Grocery List"]
        spa["<b>Frontend</b><br/>[React, runs in the browser]<br/>The user interface"]
        ingress["<b>Ingress</b><br/>[Traefik]<br/>One address, routes by path"]

        users["<b>user-service</b><br/>[Python, Flask]<br/>Profiles, search,<br/>account deletion"]
        lists["<b>list-service</b><br/>[Python, Flask]<br/>Lists, members<br/>and roles"]
        items["<b>item-service</b><br/>[Python, Flask]<br/>Items on the lists"]
        notifications["<b>notification-service</b><br/>[Python, Flask]<br/>Notifications about<br/>invitations"]
        recipes["<b>recipe-service</b><br/>[Python, Flask]<br/>Imports recipes,<br/>number of servings"]

        keycloak["<b>Keycloak</b><br/>[Identity server]<br/>Login and tokens"]
        rabbit["<b>RabbitMQ</b><br/>[Message broker]<br/>Delivers events"]

        usersdb[("<b>users_db</b><br/>[PostgreSQL]")]
        listsdb[("<b>lists_db</b><br/>[PostgreSQL]")]
        itemsdb[("<b>items_db</b><br/>[PostgreSQL]")]
        notificationsdb[("<b>notifications_db</b><br/>[PostgreSQL]")]
        recipesdb[("<b>recipes_db</b><br/>[PostgreSQL]")]
        keycloakdb[("<b>keycloak</b><br/>[PostgreSQL]")]
    end
    websites["<b>Recipe websites</b><br/>[External system]"]

    user -->|Uses| spa
    spa -->|"Login and API calls<br/>[HTTPS, JSON]"| ingress
    ingress -->|/auth| keycloak
    ingress -->|/api/v2/users| users
    ingress -->|/api/v2/lists| lists
    ingress -->|/api/v2/items| items
    ingress -->|/api/v2/notifications| notifications
    ingress -->|/api/v2/recipes| recipes

    lists -->|"Does this user exist?<br/>[HTTP]"| users
    users -->|"Deletes the login<br/>[HTTP]"| keycloak
    recipes -->|"Who may use this list?<br/>[HTTP]"| lists
    recipes -->|"Downloads the page<br/>[HTTPS]"| websites

    users --> usersdb
    lists --> listsdb
    items --> itemsdb
    notifications --> notificationsdb
    recipes --> recipesdb
    keycloak --> keycloakdb

    users -.->|publishes| rabbit
    lists <-.->|"publishes and<br/>consumes"| rabbit
    rabbit -.->|consumes| items
    rabbit -.->|consumes| notifications
    recipes <-.->|"publishes and<br/>consumes"| rabbit

    classDef person fill:#08427b,color:#fff,stroke:#052e56
    classDef own fill:#1168bd,color:#fff,stroke:#0b4884
    classDef ready fill:#2e7d32,color:#fff,stroke:#1b5e20
    class user person
    classDef external fill:#6b6b6b,color:#fff,stroke:#4a4a4a
    class spa,users,lists,items,notifications,recipes own
    class ingress,keycloak,rabbit,usersdb,listsdb,itemsdb,notificationsdb,recipesdb,keycloakdb ready
    class websites external
```

Left out to keep the diagram readable:
- All five services also fetch Keycloak's public keys, to check that login tokens are genuine.
- The frontend's files are served by an nginx container behind the Ingress.
- A Swagger UI container shows the API documentation at `/api-docs`.

| Container | Responsibility | Publishes | Consumes |
| --- | --- | --- | --- |
| user-service | User profiles, search, account deletion | `user.deleted` | |
| list-service | Lists and members. Decides who may use a list | `list.created`, `list.deleted`, `member.added`, `member.updated`, `member.removed` | `user.deleted` |
| item-service | Items. Keeps its own copy of who may use each list | | `list.*`, `member.*`, `recipe.*`, `user.deleted` |
| notification-service | Stores a notification when someone is invited | | `member.added`, `user.deleted` |
| recipe-service | Imports recipes, keeps their instructions and number of servings | `recipe.imported`, `recipe.scaled`, `recipe.deleted` | `list.deleted` |

When running locally with Docker Compose, an nginx gateway takes the place of the Ingress. The rest is the same.

## 3. Components of list-service (level 3)
We zoom in on list-service because it uses every pattern in the system. The other services are built from
the same shared parts in `services/common/`.

```mermaid
flowchart TB
    spa["<b>Frontend</b><br/>[React]"]
    keycloak["<b>Keycloak</b>"]
    users["<b>user-service</b>"]
    rabbit["<b>RabbitMQ</b>"]
    db[("<b>lists_db</b><br/>[PostgreSQL]")]

    subgraph service["list-service"]
        auth["<b>Token check</b><br/>[common/auth.py]<br/>Rejects requests without<br/>a valid login token"]
        api["<b>Lists and members API</b><br/>[app.py]<br/>The REST endpoints"]
        validation["<b>Input validation</b><br/>[common/validation.py]"]
        access["<b>Permission check</b><br/>[app.py]<br/>Owner, editor, viewer or none?"]
        outbox["<b>Outbox publisher</b><br/>[common/events.py]<br/>Background thread that<br/>sends saved events"]
        consumer["<b>Event consumer</b><br/>[common/events.py]<br/>Background thread, retries<br/>and dead-letter queue"]
        handler["<b>Event handler</b><br/>[app.py]<br/>Cleans up after<br/>deleted users"]
    end

    spa -->|"[HTTPS, JSON]"| auth
    auth -->|"Fetches public keys"| keycloak
    auth --> api
    api --> validation
    api --> access
    api -->|"Looks up invited users"| users
    access -->|Reads roles| db
    api -->|"Saves changes and events<br/>in one transaction"| db
    outbox -->|Reads unsent events| db
    outbox -.->|Publishes| rabbit
    rabbit -.->|user.deleted| consumer
    consumer --> handler
    handler -->|"Deletes data and<br/>saves new events"| db

    classDef own fill:#1168bd,color:#fff,stroke:#0b4884
    classDef part fill:#85bbf0,color:#000,stroke:#5d82a8
    classDef ready fill:#2e7d32,color:#fff,stroke:#1b5e20
    class spa,users own
    class auth,api,validation,access,outbox,consumer,handler part
    class keycloak,rabbit,db ready
```

The API never sends an event itself. It saves the event in the `outbox` table together with the change, and the
publisher sends it afterwards. `database.md` explains this pattern and the tables.

## 4. How the parts work together (dynamic)

### Inviting someone to a list
This flow uses both ways of communicating. The owner needs an immediate answer to "does this user exist?", so
that is a direct call. Nobody has to wait for the rest, so it happens through an event.

```mermaid
sequenceDiagram
    actor owner as Owner
    participant lists as list-service
    participant users as user-service
    participant rabbit as RabbitMQ
    participant items as item-service
    participant notifications as notification-service

    owner->>lists: POST /lists/{id}/members
    lists->>lists: Check token, input and that the caller is the owner
    lists->>users: GET /users/{id}
    users-->>lists: 200, username
    lists->>lists: Save member and event in one transaction
    lists-->>owner: 201 Created
    Note over lists,notifications: Afterwards, usually within a second
    lists-)rabbit: member.added
    rabbit-)items: member.added
    items->>items: Save who may use the list
    rabbit-)notifications: member.added
    notifications->>notifications: Save a notification
```

### Importing a recipe
The user waits while the page is downloaded, because they need to know if it worked. The ingredients become items
through an event, because item-service owns the items.

```mermaid
sequenceDiagram
    actor user as Owner or editor
    participant recipes as recipe-service
    participant lists as list-service
    participant website as Recipe website
    participant rabbit as RabbitMQ
    participant items as item-service

    user->>recipes: POST /recipes (list, link)
    recipes->>lists: GET /lists/{id}
    lists-->>recipes: 200, the user's role
    recipes->>recipes: Check that the address is public
    recipes->>website: GET the page
    website-->>recipes: HTML
    recipes->>recipes: Read the recipe
    recipes->>lists: GET /lists/{id}, the list may have been deleted meanwhile
    lists-->>recipes: 200
    recipes->>recipes: Save recipe and event in one transaction
    recipes-->>user: 201 Created
    recipes-)rabbit: recipe.imported
    rabbit-)items: recipe.imported
    items->>items: Add the ingredients as items
    Note over user,items: Later, the user changes 4 servings to 6
    user->>recipes: PATCH /recipes/{id}
    recipes->>recipes: Check the role again, save servings and event
    recipes-->>user: 200
    recipes-)rabbit: recipe.scaled
    rabbit-)items: recipe.scaled
    items->>items: Amount in the recipe x 6 / 4
```

**Reading the recipe.** Many recipe websites include a hidden block of JSON in the
[schema.org](https://schema.org/Recipe) format, so that search engines can read them. recipe-service only uses that
block. Reading the visible text would need special code for each website, which breaks when the website changes.

**Understanding the ingredients.** "2 dl mjölk" is split into amount, unit and name. A line that is not clearly
understood, such as "1–2 klyftor vitlök", is added as plain text and does not change with the servings. A missing
amount is easy to notice, but a wrong one is not.

### Deleting an account
```mermaid
sequenceDiagram
    actor user as User
    participant users as user-service
    participant keycloak as Keycloak
    participant rabbit as RabbitMQ
    participant others as The other services

    user->>users: DELETE /users/me
    users->>users: Delete profile and save event (not committed yet)
    users->>keycloak: Delete the login
    alt Keycloak fails
        users->>users: Roll back, nothing is deleted
        users-->>user: 502, try again
    else Login deleted
        users->>users: Commit
        users-->>user: 204 No Content
        users-)rabbit: user.deleted
        rabbit-)others: user.deleted
        others->>others: Each deletes its own data about the user
    end
```

recipe-service does not store who imported a recipe, so it does not listen to `user.deleted`. When list-service deletes the
user's lists it sends `list.deleted` for each of them, and recipe-service then deletes their recipes.

## 5. Deployment

```mermaid
flowchart TB
    dev["<b>Developer</b><br/>[Person]"]
    browser["<b>User's browser</b>"]

    subgraph github["GitHub"]
        repo["<b>Repository</b><br/>Code and Helm chart"]
        actions["<b>GitHub Actions</b><br/>Tests and builds"]
        ghcr["<b>Container registry</b><br/>[ghcr.io]"]
    end

    subgraph cluster["Kubernetes cluster on the VM"]
        argocd["<b>Argo CD</b><br/>Keeps the cluster<br/>identical to Git"]
        certmanager["<b>cert-manager</b><br/>Renews the certificate"]
        ingress["<b>Traefik Ingress</b><br/>Ends HTTPS here"]
        subgraph namespace["Namespace grocery-list"]
            stateless["<b>Deployments</b><br/>frontend, swagger-ui,<br/>keycloak, user-service,<br/>list-service, item-service,<br/>notification-service,<br/>recipe-service"]
            stateful[("<b>StatefulSets with storage</b><br/>postgres, keycloak-db, rabbitmq")]
        end
    end

    letsencrypt["<b>Let's Encrypt</b>"]
    websites["<b>Recipe websites</b>"]

    dev -->|"1. Pushes to main"| repo
    repo -->|"2. Starts"| actions
    actions -->|"3. Pushes images"| ghcr
    actions -->|"4. Commits new image tags"| repo
    argocd -->|"5. Reads the Helm chart"| repo
    argocd -->|"6. Updates"| namespace
    namespace -->|"7. Pulls our images"| ghcr

    browser -->|HTTPS| ingress
    ingress -->|HTTP| stateless
    stateless --> stateful
    stateless -->|"recipe-service downloads<br/>recipes"| websites
    certmanager --> letsencrypt
    certmanager -->|Certificate| ingress

    classDef person fill:#08427b,color:#fff,stroke:#052e56
    classDef own fill:#1168bd,color:#fff,stroke:#0b4884
    classDef ready fill:#2e7d32,color:#fff,stroke:#1b5e20
    classDef external fill:#6b6b6b,color:#fff,stroke:#4a4a4a
    class dev person
    class stateless own
    class argocd,certmanager,ingress,stateful ready
    class browser,repo,actions,ghcr,letsencrypt,websites external
```

- **Everything is one Helm chart** in `deploy/grocery`. Passwords are not in Git. They are in a Kubernetes Secret
  that is created by hand.
- **New versions are deployed automatically.** If a test fails, no images are built and the cluster keeps the old version.
- **Only the Ingress can be reached from the internet.** The databases and RabbitMQ have internal addresses only.
- `keycloak` is ready-made software, although it is drawn together with our own Deployments.

## 6. Why it is built this way

**Microservices split by data.** Each service owns one kind of data and its own database, so it can be changed,
deployed and restarted on its own. The cost is more moving parts than our first version (v1), which was a single
program.

**Events instead of direct calls.** Services tell each other what has happened and do not wait for an answer. If a
receiver is stopped, its events wait in RabbitMQ and are handled when it is back. The services only
call something directly when they need the answer at once: looking up an invited user, deleting a login, asking for
the user's role before a recipe is shown or changed, and fetching Keycloak's public keys.

**item-service keeps a copy of the permissions.** It can check access without asking list-service. The cost is that
the copy can be out of date for a moment (eventual consistency).

**recipe-service asks list-service instead.** Recipes are used much less often than items, so a direct call is
cheap enough, and the answer is never out of date. It also works for lists that were created before recipe-service
existed, whose events it never received. The cost is that recipes cannot be used when list-service is down, but then
the frontend cannot open a list anyway.

**Recipes are a separate service.** Downloading pages from other websites is slow and is the riskiest thing the system
does. If it goes wrong, lists and items keep working.

**Every service checks the token itself.** Tokens are signed by Keycloak and can be checked with its public key, so
no service has to trust that another one already did it, and Keycloak is not called for every request.

**What happens if one part stops.** We stopped notification-service, item-service, user-service, list-service and
RabbitMQ in a local Docker Compose copy and called the API. The rows for Keycloak and PostgreSQL follow from
how the code is written and were not tested.

| Stopped | Effect |
| --- | --- |
| notification-service | Everything else works. Notifications are created when it is back |
| recipe-service | Lists and items work. Recipes cannot be seen, imported or changed |
| item-service | The list API still works, but the frontend cannot open a list, because it needs the items too |
| user-service | Existing lists and items work. Nobody can be invited, and accounts cannot be deleted |
| list-service | The item API still works, but the frontend cannot open a list, and recipe-service answers 503 |
| RabbitMQ | Changes are saved and their events wait in the outbox. Items cannot be added to new lists until it is back |
| Keycloak | Nobody can log in. Those already logged in can continue for a few minutes at most |
| PostgreSQL (`postgres`) | All five services stop working |

In the test we created a list and invited a member while notification-service and item-service were stopped. Both
requests succeeded, and RabbitMQ held 2 waiting messages for item-service and 1 for notification-service. After a
restart the member had the notification and could add items to the list, without anyone repeating anything.

We also stopped both RabbitMQ and item-service, created a list, imported a recipe to it and changed it from 4 to 8 servings. About
11 seconds after they were started again, all ingredients were on the list with the right amounts.

## 7. Known limitations
- **One copy of each service.** The event threads run inside the service, and several copies could handle events in
  the wrong order. To scale out, the event handling would have to be moved to a separate process.
- **Everything runs on one VM**, so the system is down if the VM is.
- **The frontend does not show notifications yet.** The service stores them and the API works.
- **The frontend asks for updates** every 5 seconds for an open list and every 15 seconds for the overview. WebSockets
  would be faster and cause less traffic, but are more complex.
- **Not every recipe website works.** Some do not use the schema.org format, and some block automatic requests. The user
  then gets a message that explains it.
- **Amounts in a recipe's instructions are not recalculated**, only the items. The frontend says so.
- **Amounts cannot be edited in the frontend yet**, only through the API.
- **HTTPS ends at the Ingress.** Traffic between the pods inside the cluster is not encrypted.

## Related documents
- [Database design](database.md)
- [Performance analysis](performance.md)
- [Connection pool experiment](connection-pool-experiment.md)
- [Security](security.md)
- [Privacy and ethics](privacy-and-ethics.md)
- [Testing](testing.md)
- API documentation: https://group-13-m7011e-ltu.se/api-docs
