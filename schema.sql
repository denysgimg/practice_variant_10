-- Схема бази даних rental.db (варіант 10, прокат настільних ігор).
-- Таблиці створюються програмно в database.py (Database.create_tables),
-- тут той самий SQL для перегляду.
-- День 10: статус CANCELLED у rentals і таблиця operations (історія операцій).
CREATE TABLE IF NOT EXISTS clients (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    phone         TEXT NOT NULL UNIQUE,
    email         TEXT,
    registered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL,
    genre            TEXT NOT NULL,
    min_players      INTEGER NOT NULL CHECK (min_players >= 1),
    max_players      INTEGER NOT NULL CHECK (max_players >= min_players),
    age_limit        INTEGER NOT NULL CHECK (age_limit BETWEEN 0 AND 18),
    price_per_day    REAL    NOT NULL CHECK (price_per_day > 0),
    total_copies     INTEGER NOT NULL CHECK (total_copies BETWEEN 1 AND 50),
    available_copies INTEGER NOT NULL CHECK (available_copies BETWEEN 0 AND total_copies),
    is_active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS rentals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id     INTEGER NOT NULL REFERENCES games(id),
    client_id   INTEGER NOT NULL REFERENCES clients(id),
    issue_date  TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    return_date TEXT,
    cost        REAL NOT NULL,
    status      TEXT NOT NULL
                CHECK (status IN ('ISSUED', 'OVERDUE', 'RETURNED', 'CANCELLED'))
);

CREATE TABLE IF NOT EXISTS fines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    rental_id    INTEGER NOT NULL UNIQUE REFERENCES rentals(id),
    days_overdue INTEGER NOT NULL CHECK (days_overdue > 0),
    amount       REAL    NOT NULL CHECK (amount > 0),
    is_paid      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS operations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    rental_id   INTEGER NOT NULL REFERENCES rentals(id),
    op_type     TEXT NOT NULL CHECK (op_type IN
                ('ISSUE', 'OVERDUE', 'RETURN', 'CANCEL', 'EXTEND', 'FINE_PAID')),
    op_date     TEXT NOT NULL,
    status_from TEXT,
    status_to   TEXT NOT NULL,
    amount      REAL NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);
