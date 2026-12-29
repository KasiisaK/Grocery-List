# Database design

## 1. Overview
Every microservice has its own PostgreSQL database and only connects to that one. The five databases run
on one shared PostgreSQL 16 server.

| Service | Database | Tables | Owns |
| --- | --- | --- | --- |
| user-service | `users_db` | `users`, `outbox` | User profiles |
| list-service | `lists_db` | `grocery_lists`, `list_members`, `outbox` | Lists, and who may use them |
| item-service | `items_db` | `list_items`, `list_access`, `imported_recipes` | The items on the lists |
| notification-service | `notifications_db` | `notifications`, `processed_events` | Notifications |
| recipe-service | `recipes_db` | `recipes`, `outbox` | Imported recipes: servings, instructions and source |

Each service creates its database and tables at startup from its own `services/<service>/schema.sql`.
Keycloak stores logins and passwords in a separate PostgreSQL server that our services never connect to.

## 2. Schema

**Users and lists**

```mermaid
erDiagram
    lists_grocery_lists["lists_db.grocery_lists"] {
        integer id PK
        uuid owner_id
        varchar owner_username
        varchar title
        text recipe_link "can be NULL"
        timestamptz created_at
    }
    lists_list_members["lists_db.list_members"] {
        integer list_id PK, FK
        uuid user_id PK
        varchar username
        varchar role
        timestamptz joined_at
    }
    users_users["users_db.users"] {
        uuid id PK
        varchar username
        timestamptz created_at
    }
    lists_grocery_lists ||--o{ lists_list_members : "has"
```

**Items and recipes**

```mermaid
erDiagram
    items_list_items["items_db.list_items"] {
        integer id PK
        integer list_id
        uuid added_by "can be NULL"
        varchar name
        numeric quantity "can be NULL"
        varchar unit "can be NULL"
        boolean is_checked
        timestamptz created_at
        integer recipe_id "can be NULL"
        numeric recipe_quantity "can be NULL"
    }
    items_list_access["items_db.list_access"] {
        integer list_id PK
        uuid user_id PK
        varchar role
    }
    items_imported_recipes["items_db.imported_recipes"] {
        integer recipe_id PK
        integer list_id
    }
    recipes_recipes["recipes_db.recipes"] {
        integer id PK
        integer list_id UK
        text url UK
        varchar title
        integer original_servings "can be NULL"
        integer servings "can be NULL"
        jsonb instructions
        timestamptz created_at
    }
```

**Notifications and events**

```mermaid
erDiagram
    notifications_notifications["notifications_db.notifications"] {
        bigint id PK
        uuid user_id
        text message
        boolean is_read
        timestamptz created_at
    }
    notifications_processed_events["notifications_db.processed_events"] {
        uuid event_id PK
        timestamptz processed_at
    }
    outbox["outbox, in users_db, lists_db and recipes_db"] {
        bigint id PK
        uuid event_id
        text routing_key
        jsonb payload
        timestamptz created_at
        timestamptz published_at "can be NULL"
    }
```

*The first part of each table name is its database. The line is the only foreign key. In `recipes`, the combination of
`list_id` and `url` is unique.*

## 3. Why PostgreSQL
| What the project needs | What PostgreSQL gives |
| --- | --- |
| The data is relational: a list has members and items, and a user can be on many lists | Tables, joins, foreign keys and composite primary keys |
| A change and the event about it must be saved together, or not at all | ACID transactions, which the outbox pattern depends on (section 5) |
| Wrong data must be stopped even if the code has a bug | `NOT NULL`, `CHECK`, `UNIQUE` and foreign key constraints |
| Events have different contents | `JSONB` columns, so one `outbox` table fits every event type |
| Several databases on limited hardware | One server can hold many separate databases |

**Compared with the alternatives**
- **MongoDB** suits documents with a varying structure. Our data has a fixed structure and many relations, so we
  would have to handle more of the consistency rules in our own code.
- **MySQL** would also have worked, but it lacks a native `UUID` type, partial indexes and `RETURNING`, which
  our schema and code use.
- **SQLite** is a file inside one container, which does not fit several services on Kubernetes.

## 4. Relationships
**Inside a database** there is one foreign key: `list_members.list_id` references `grocery_lists.id` with
`ON DELETE CASCADE`. One list has many members, and deleting the list deletes its member rows. A user can be a
member of many lists, so `list_members` connects lists and users many-to-many.

**Between databases** PostgreSQL cannot have foreign keys. The columns below hold an id from another service,
and events through RabbitMQ keep them correct:

| Column | Refers to | When the original is deleted |
| --- | --- | --- |
| `grocery_lists.owner_id` | `users.id` | `user.deleted`: the user's lists are deleted |
| `list_members.user_id` | `users.id` | `user.deleted`: the membership is deleted |
| `list_items.list_id` | `grocery_lists.id` | `list.deleted`: the items are deleted |
| `list_items.added_by` | `users.id` | `user.deleted`: set to `NULL`, the item stays for the others on the list |
| `list_access.list_id` | `grocery_lists.id` | `list.deleted`: the access rows are deleted |
| `list_access.user_id` | `users.id` | `user.deleted`: the access rows are deleted |
| `list_items.recipe_id` | `recipes.id` | `recipe.deleted`: the items are deleted |
| `imported_recipes.recipe_id` | `recipes.id` | Stays until the list is deleted (section 5) |
| `imported_recipes.list_id` | `grocery_lists.id` | `list.deleted`: the rows are deleted |
| `recipes.list_id` | `grocery_lists.id` | `list.deleted`: the recipes are deleted |
| `notifications.user_id` | `users.id` | `user.deleted`: the user's notifications are deleted |

## 5. Design choices
**One database per service.** A service can change its tables, be updated and be restarted without breaking the
others. The cost is that we cannot join across services, and that data can be out of date for a short time
(eventual consistency).

**The user id comes from Keycloak.** `users.id` is the `sub` value in the login token. Every service can read it
from the token, so they all agree on who a user is without asking user-service. No passwords or email
addresses are stored in our databases.

**The owner is a column, not a member row.** `owner_id` is `NOT NULL`, so a list always has exactly one owner.
`list_members` only allows the roles `editor` and `viewer`.

**A composite primary key on `(list_id, user_id)`.** The database itself makes it impossible to add the same
person to a list twice. The API answers 409 if someone tries.

**`list_access` is a deliberate copy.** item-service must check permissions on every request. It keeps its own
copy of the roles, updated by events, so it works even when list-service is down. After a list is created it
can take about half a second before items can be added (see `performance.md`).

**Usernames are copied too.** `owner_username` and `list_members.username` let list-service show names without
calling user-service for every list. This is denormalised on purpose, to make reading fast and independent.

**The outbox.** When a service changes something, it writes the event to `outbox` in the same transaction. A
background thread sends it to RabbitMQ and then sets `published_at`. If RabbitMQ is down, the events wait in
the table instead of being lost.

**`processed_events` stops duplicates.** RabbitMQ can deliver an event twice. notification-service saves the id of
each invitation event it has handled, so nobody gets the same notification twice. item-service does the same for recipes with
`imported_recipes`, so the ingredients are not added twice. The other event handlers give the same result if they run
twice, so they do not need such a table.

**`imported_recipes` also keeps the order.** If `recipe.imported` fails and is tried again, a later `recipe.scaled` can
overtake it. item-service then sees that the recipe is unknown and tries that event again later too.

**The amount in the recipe is saved next to the current amount.** When the number of servings changes, `quantity` is
calculated from `recipe_quantity`, not from the last result, so rounding errors do not add up. If someone changes
an amount by hand, `recipe_id` and `recipe_quantity` are set to `NULL`. The item is then an ordinary item that is left
alone when the servings change or the recipe is removed.

**Data types**
- `TIMESTAMPTZ` stores exact points in time, independent of time zone.
- `NUMERIC(10,2)` stores amounts such as 0.5 exactly, without floating point errors.
- `CHECK` constraints repeat the most important API rules: a quantity must be above 0, an item name cannot be
  blank, and a member's role must be `editor` or `viewer`.

## 6. Indexes
Primary keys are indexed automatically. We added these for the queries the services run most:

| Index | Used for |
| --- | --- |
| `grocery_lists (owner_id)` | Lists I own |
| `list_members (user_id)` | Lists I am a member of |
| `list_items (list_id)` | The items on a list |
| `list_access (user_id)` | Removing a deleted user's access |
| `list_items (recipe_id) WHERE recipe_id IS NOT NULL` | The items from a recipe. Partial, because most items do not come from one |
| `recipes (list_id, url)` | The recipes on a list. Belongs to the `UNIQUE` constraint that stops the same recipe from being imported twice |
| `notifications (user_id, created_at DESC)` | My newest notifications first |
| `outbox (id) WHERE published_at IS NULL` | Finding unsent events. A partial index, so it stays small when the table grows |
| `users (lower(username))` | Meant for username search, but not used yet (see section 7) |

## 7. Known limitations
- **Username search does not use its index.** The query uses `ILIKE`, which cannot use an index on
  `lower(username)`, so PostgreSQL reads the whole table. This is not noticeable with few users.
- **Copied usernames are not updated** if someone changes their username in Keycloak.
- **`outbox` and `processed_events` are never cleaned up**, so they grow over time.
- **The services share one PostgreSQL user.** The separation between the databases is therefore a rule in our
  code and configuration, not something the server enforces.
- **One PostgreSQL server is a single point of failure** for all five services. Separate servers would be
  safer but need more memory.
