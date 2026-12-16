-- выполняется один раз, при первом создании тома с данными
CREATE TABLE parcels (
    id          SERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    weight      NUMERIC(5,2) NOT NULL,
    size        TEXT NOT NULL,
    face        TEXT NOT NULL,
    action      TEXT NOT NULL,
    qr          TEXT,
    city        TEXT,
    confidence  NUMERIC(3,2) NOT NULL
);
