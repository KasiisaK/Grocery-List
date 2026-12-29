-- recipe-service database (recipes_db). Owns the recipes that were imported to lists.
-- The ingredients are not stored here. They become items, which item-service owns.
CREATE TABLE IF NOT EXISTS recipes (
    id                INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    list_id           INTEGER      NOT NULL,    -- the list lives in list-service's database
    url               TEXT         NOT NULL,
    title             VARCHAR(200) NOT NULL,
    original_servings INTEGER      CHECK (original_servings > 0),  -- NULL: the page does not say
    servings          INTEGER      CHECK (servings > 0),           -- what the user has chosen
    instructions      JSONB        NOT NULL,    -- a list of steps
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (list_id, url)                       -- its index is also used to find a list's recipes
);

-- Events waiting to be published to RabbitMQ (see common/events.py)
CREATE TABLE IF NOT EXISTS outbox (
    id           BIGSERIAL PRIMARY KEY,
    event_id     UUID        NOT NULL DEFAULT gen_random_uuid(),
    routing_key  TEXT        NOT NULL,
    payload      JSONB       NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS outbox_unpublished_idx ON outbox (id) WHERE published_at IS NULL;
