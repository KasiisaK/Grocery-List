-- list-service database (lists_db). Owns lists and who is a member of them.
-- Note: no foreign key to a users table. Users live in ANOTHER service's database.
CREATE TABLE IF NOT EXISTS grocery_lists (
    id             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id       UUID         NOT NULL,
    owner_username VARCHAR(100) NOT NULL,       -- copy taken from the token
    title          VARCHAR(100) NOT NULL,
    recipe_link    TEXT,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS grocery_lists_owner_idx ON grocery_lists (owner_id);

CREATE TABLE IF NOT EXISTS list_members (
    list_id   INTEGER      NOT NULL REFERENCES grocery_lists(id) ON DELETE CASCADE,
    user_id   UUID         NOT NULL,
    username  VARCHAR(100) NOT NULL,            -- copy, fetched from user-service at invite time
    role      VARCHAR(10)  NOT NULL DEFAULT 'editor' CHECK (role IN ('editor', 'viewer')),
    joined_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (list_id, user_id)
);
CREATE INDEX IF NOT EXISTS list_members_user_idx ON list_members (user_id);

CREATE TABLE IF NOT EXISTS outbox (
    id           BIGSERIAL PRIMARY KEY,
    event_id     UUID        NOT NULL DEFAULT gen_random_uuid(),
    routing_key  TEXT        NOT NULL,
    payload      JSONB       NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS outbox_unpublished_idx ON outbox (id) WHERE published_at IS NULL;
