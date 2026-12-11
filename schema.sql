-- Схема бази даних rental.db (варіант 10, прокат настільних ігор).
-- Таблиці створюються програмно в database.py (Database.create_tables),
-- тут той самий SQL для перегляду.
-- День 10: статус CANCELLED у rentals і таблиця operations (історія операцій).
-- День 11: таблиця status_transitions (дозволені переходи станів прокату)
-- і тригери, які не дають записати заборонений перехід.
-- День 12: тригери перевірки даних (*_check_*): довжина тексту, формат
-- телефону, email і дат, цілі числа, межі ціни, порядок дат прокату
-- (database.VALIDATION_RULES, docs/validation.md).
-- День 14: таблиця settings (поточний тариф штрафу, патерн Strategy,
-- docs/design-pattern.md).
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

CREATE TABLE IF NOT EXISTS status_transitions (
    from_status TEXT NOT NULL,
    to_status   TEXT NOT NULL,
    event       TEXT NOT NULL,
    PRIMARY KEY (from_status, to_status)
);

-- День 14: налаштування програми (ключ -> значення), напр. fine_tariff
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY CHECK (length(key) > 0),
    value TEXT NOT NULL
);
-- Поточний тариф штрафу: standard | grace | capped (fine_strategies.py)
INSERT OR IGNORE INTO settings (key, value) VALUES ('fine_tariff', 'standard');

-- Дозволені переходи (заповнюються з models.TRANSITIONS)
INSERT OR IGNORE INTO status_transitions (from_status, to_status, event) VALUES
    ('ISSUED',  'OVERDUE',   'MARK_OVERDUE'),
    ('ISSUED',  'RETURNED',  'RETURN'),
    ('ISSUED',  'CANCELLED', 'CANCEL'),
    ('OVERDUE', 'RETURNED',  'RETURN');

CREATE TRIGGER IF NOT EXISTS rentals_initial_status
BEFORE INSERT ON rentals
WHEN NEW.status <> 'ISSUED'
BEGIN
    SELECT RAISE(ABORT, 'Недопустимий перехід стану прокату: новий прокат має бути ISSUED');
END;

CREATE TRIGGER IF NOT EXISTS rentals_status_transition
BEFORE UPDATE OF status ON rentals
WHEN NEW.status <> OLD.status AND NOT EXISTS (
    SELECT 1 FROM status_transitions
    WHERE from_status = OLD.status AND to_status = NEW.status)
BEGIN
    SELECT RAISE(ABORT, 'Недопустимий перехід стану прокату: перехід заборонено');
END;

-- День 12: тригери перевірки даних (згенеровано з database.VALIDATION_RULES)
CREATE TRIGGER IF NOT EXISTS clients_check_name_insert
BEFORE INSERT ON clients
WHEN length(trim(NEW.full_name)) NOT BETWEEN 2 AND 100
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: ПІБ має містити від 2 до 100 символів');
END;

CREATE TRIGGER IF NOT EXISTS clients_check_name_update
BEFORE UPDATE ON clients
WHEN length(trim(NEW.full_name)) NOT BETWEEN 2 AND 100
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: ПІБ має містити від 2 до 100 символів');
END;

CREATE TRIGGER IF NOT EXISTS clients_check_phone_insert
BEFORE INSERT ON clients
WHEN NEW.phone NOT GLOB '+380[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: телефон має бути у форматі +380XXXXXXXXX');
END;

CREATE TRIGGER IF NOT EXISTS clients_check_phone_update
BEFORE UPDATE ON clients
WHEN NEW.phone NOT GLOB '+380[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: телефон має бути у форматі +380XXXXXXXXX');
END;

CREATE TRIGGER IF NOT EXISTS clients_check_email_insert
BEFORE INSERT ON clients
WHEN NEW.email IS NOT NULL AND (NEW.email NOT LIKE '%_@_%._%' OR instr(NEW.email, ' ') > 0 OR length(NEW.email) > 100)
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: email має містити @ і крапку в домені, без пробілів');
END;

CREATE TRIGGER IF NOT EXISTS clients_check_email_update
BEFORE UPDATE ON clients
WHEN NEW.email IS NOT NULL AND (NEW.email NOT LIKE '%_@_%._%' OR instr(NEW.email, ' ') > 0 OR length(NEW.email) > 100)
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: email має містити @ і крапку в домені, без пробілів');
END;

CREATE TRIGGER IF NOT EXISTS games_check_title_insert
BEFORE INSERT ON games
WHEN length(trim(NEW.title)) NOT BETWEEN 2 AND 100 OR length(trim(NEW.genre)) NOT BETWEEN 2 AND 50
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: назва має містити від 2 до 100, жанр від 2 до 50 символів');
END;

CREATE TRIGGER IF NOT EXISTS games_check_title_update
BEFORE UPDATE ON games
WHEN length(trim(NEW.title)) NOT BETWEEN 2 AND 100 OR length(trim(NEW.genre)) NOT BETWEEN 2 AND 50
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: назва має містити від 2 до 100, жанр від 2 до 50 символів');
END;

CREATE TRIGGER IF NOT EXISTS games_check_integers_insert
BEFORE INSERT ON games
WHEN typeof(NEW.min_players) <> 'integer' OR typeof(NEW.max_players) <> 'integer' OR typeof(NEW.age_limit) <> 'integer' OR typeof(NEW.total_copies) <> 'integer' OR typeof(NEW.available_copies) <> 'integer' OR NEW.max_players > 20
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: кількості мають бути цілими числами, гравців не більше 20');
END;

CREATE TRIGGER IF NOT EXISTS games_check_integers_update
BEFORE UPDATE ON games
WHEN typeof(NEW.min_players) <> 'integer' OR typeof(NEW.max_players) <> 'integer' OR typeof(NEW.age_limit) <> 'integer' OR typeof(NEW.total_copies) <> 'integer' OR typeof(NEW.available_copies) <> 'integer' OR NEW.max_players > 20
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: кількості мають бути цілими числами, гравців не більше 20');
END;

CREATE TRIGGER IF NOT EXISTS games_check_price_insert
BEFORE INSERT ON games
WHEN typeof(NEW.price_per_day) NOT IN ('integer', 'real') OR NEW.price_per_day > 10000.0
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: ціна має бути числом від 0 до 10000 грн');
END;

CREATE TRIGGER IF NOT EXISTS games_check_price_update
BEFORE UPDATE ON games
WHEN typeof(NEW.price_per_day) NOT IN ('integer', 'real') OR NEW.price_per_day > 10000.0
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: ціна має бути числом від 0 до 10000 грн');
END;

CREATE TRIGGER IF NOT EXISTS rentals_check_dates_insert
BEFORE INSERT ON rentals
WHEN date(NEW.issue_date) IS NOT NEW.issue_date OR date(NEW.due_date) IS NOT NEW.due_date OR (NEW.return_date IS NOT NULL AND date(NEW.return_date) IS NOT NEW.return_date)
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: дати прокату мають бути у форматі РРРР-ММ-ДД');
END;

CREATE TRIGGER IF NOT EXISTS rentals_check_dates_update
BEFORE UPDATE ON rentals
WHEN date(NEW.issue_date) IS NOT NEW.issue_date OR date(NEW.due_date) IS NOT NEW.due_date OR (NEW.return_date IS NOT NULL AND date(NEW.return_date) IS NOT NEW.return_date)
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: дати прокату мають бути у форматі РРРР-ММ-ДД');
END;

CREATE TRIGGER IF NOT EXISTS rentals_check_period_insert
BEFORE INSERT ON rentals
WHEN NEW.due_date <= NEW.issue_date OR NEW.return_date < NEW.issue_date OR typeof(NEW.cost) NOT IN ('integer', 'real') OR NEW.cost <= 0
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: строк і повернення не можуть бути раніше видачі, вартість більше 0');
END;

CREATE TRIGGER IF NOT EXISTS rentals_check_period_update
BEFORE UPDATE ON rentals
WHEN NEW.due_date <= NEW.issue_date OR NEW.return_date < NEW.issue_date OR typeof(NEW.cost) NOT IN ('integer', 'real') OR NEW.cost <= 0
BEGIN
    SELECT RAISE(ABORT, 'Некоректні дані: строк і повернення не можуть бути раніше видачі, вартість більше 0');
END;
