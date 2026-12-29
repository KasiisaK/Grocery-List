-- item-service database (items_db). Owns the items on lists.
-- list_access is a LOCAL COPY of "who may use which list", kept up to date from
-- events sent by list-service. It lets this service check permissions without
-- calling list-service on every request.
CREATE TABLE IF NOT EXISTS list_access (
    list_id INTEGER     NOT NULL,
    user_id UUID        NOT NULL,
    role    VARCHAR(10) NOT NULL,               -- owner / editor / viewer
    PRIMARY KEY (list_id, user_id)
);
CREATE INDEX IF NOT EXISTS list_access_user_idx ON list_access (user_id);

-- No foreign keys: lists and users live in other services' databases.
CREATE TABLE IF NOT EXISTS list_items (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    list_id    INTEGER       NOT NULL,
    added_by   UUID,                            -- set to NULL when that user is deleted
    name       VARCHAR(100)  NOT NULL CHECK (length(btrim(name)) > 0),
    quantity   NUMERIC(10,2) CHECK (quantity > 0),
    unit       VARCHAR(10),
    is_checked BOOLEAN       NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS list_items_list_idx ON list_items (list_id);

-- Items that came from an imported recipe. Separate statements, because CREATE TABLE IF NOT EXISTS
-- does not change a table that already exists.
-- Both are set to NULL when someone changes the amount by hand: it is then an ordinary item.
ALTER TABLE list_items ADD COLUMN IF NOT EXISTS recipe_id INTEGER;               -- lives in recipe-service
ALTER TABLE list_items ADD COLUMN IF NOT EXISTS recipe_quantity NUMERIC(12,4);   -- amount in the recipe, before scaling
CREATE INDEX IF NOT EXISTS list_items_recipe_idx ON list_items (recipe_id) WHERE recipe_id IS NOT NULL;

-- Which recipes have been added. Stops a recipe from being added twice if RabbitMQ delivers the event
-- twice, and shows if an event about a recipe arrived before the recipe itself.
CREATE TABLE IF NOT EXISTS imported_recipes (
    recipe_id INTEGER PRIMARY KEY,
    list_id   INTEGER NOT NULL
);
