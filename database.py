"""Робота з базою даних SQLite: клас Database.

День 6: модуль підготовлено до використання. Database створює таблиці
(SQL з docs/data-model.md, розділ 9), виконує параметризовані запити
і перетворює рядки таблиць на об'єкти з models.py і назад.

День 7: таблиці створюються програмно (CREATE TABLE IF NOT EXISTS),
тому вже існуючий rental.db відкривається повторно без помилок і без
втрати даних. Додано перегляд прокатів з JOIN (назва гри та ПІБ клієнта
замість номерів) і підрахунок записів у таблицях. Та сама схема лежить
у файлі schema.sql.

День 8: редагування і видалення (UPDATE, DELETE) для ігор, клієнтів,
прокатів і штрафів. Усі запити параметризовані (знак ?). Методи
update_* і delete_* повертають кількість змінених рядків (0 = ID не
знайдено). Якщо видалення порушує зв'язок між таблицями (FOREIGN KEY),
база його не виконує, а метод кидає ValueError з поясненням.

День 9: take_game_copy() зменшує available_copies одним UPDATE з умовою
(гра активна, примірник є). Використовується у видачі гри разом з
INSERT INTO rentals в одній транзакції.

День 10: статус CANCELLED у rentals і нова таблиця operations (історія
операцій з прокатом). Стара база rental.db оновлюється автоматично
(migrate_rentals_status). Для завершення прокату додано «захищені»
UPDATE з умовою на поточний статус: finish_rental, return_game_copy,
mark_fine_paid. Якщо умова не виконалась (прокат уже закрито, штраф уже
сплачено), змінюється 0 рядків, і сервіс скасовує транзакцію.

День 11: стан прокату зберігається в rentals.status, а правила переходів
у новій таблиці status_transitions (заповнюється з models.TRANSITIONS).
Тригери SQLite перевіряють кожну зміну: новий прокат лише «Видано»,
UPDATE status лише за дозволеним переходом, інакше RAISE(ABORT). Тобто
заборонений перехід не пройде навіть повз Python-код (захист у базі).

День 12: обробка помилок SQLite і валідація в самій базі (docs/validation.md).
  * Будь-яка помилка sqlite3 (і OverflowError для завеликого числа)
    перетворюється на DataError (підклас ValueError) з поясненням
    українською і типом помилки kind: unique, check, foreign_key,
    not_null, rule (тригер), locked, readonly, disk, schema, corrupt,
    overflow. Тому програма показує повідомлення і не падає.
  * Тригери перевірки даних (VALIDATION_RULES): довжина ПІБ, назви,
    жанру, формат телефону й email, цілі числа, ціна до 10000, формат
    дат і порядок дат прокату, вартість > 0. Разом з CHECK, NOT NULL,
    UNIQUE і FOREIGN KEY вони не дають записати некоректні дані навіть
    прямим SQL. Тригери додаються і в стару базу (IF NOT EXISTS).
  * transaction() скасовує зміни при будь-якому перериванні (і Ctrl+C),
    timeout=5 с на заблоковану базу, check_integrity() перевіряє файл
    (PRAGMA quick_check, foreign_key_check) під час запуску.

Тут немає бізнес-правил: «чи можна видати гру» вирішує services.py,
а «чи правильні дані» перевіряють самі класи (validate).
"""

import sqlite3
from contextlib import contextmanager
from datetime import date

from models import (EMAIL_MAX_LEN, GENRE_MAX_LEN, INITIAL_STATUS, MAX_PLAYERS_LIMIT,
                    NAME_MAX_LEN, NAME_MIN_LEN, PRICE_MAX, TRANSITIONS, Client,
                    Fine, Game, Operation, OperationType, Rental, RentalStatus)

DEFAULT_PATH = "rental.db"
TABLES = ("clients", "games", "rentals", "fines", "operations")  # дані
RULE_TABLES = ("status_transitions",)  # День 11: правила переходів станів
STATE_ERROR = "Недопустимий перехід стану прокату"
DATA_ERROR = "Некоректні дані"  # День 12: префікс повідомлень тригерів перевірки
BUSY_TIMEOUT = 5  # секунд чекати, якщо базу заблокувала інша програма


class DataError(ValueError):
    """День 12: помилка бази даних, перекладена для користувача.

    kind: тип помилки (unique, check, foreign_key, not_null, rule, locked,
    readonly, disk, schema, corrupt, overflow, other). Підклас ValueError,
    тому всі місця, що вже ловлять ValueError, показують її як звичайну
    відмову, а дані не змінюються (транзакція відкочується).
    """

    def __init__(self, message, kind="other"):
        super().__init__(message)
        self.kind = kind


def explain_sqlite_error(error):
    """sqlite3.Error / OverflowError -> DataError з поясненням українською."""
    text = str(error)
    if isinstance(error, OverflowError):
        return DataError("Число завелике для бази даних (SQLite INTEGER "
                         "до 9 223 372 036 854 775 807)", "overflow")
    if isinstance(error, sqlite3.IntegrityError):
        detail = text.split(": ", 1)[-1]
        if STATE_ERROR in text or DATA_ERROR in text:
            return DataError(f"База даних відхилила зміну: {text}", "rule")
        if text.startswith("UNIQUE"):
            return DataError(f"База даних відхилила зміну: значення {detail} "
                             f"уже є в іншому записі (UNIQUE)", "unique")
        if text.startswith("CHECK"):
            return DataError(f"База даних відхилила зміну: значення не пройшло "
                             f"перевірку CHECK ({detail})", "check")
        if text.startswith("FOREIGN KEY"):
            return DataError("База даних відхилила зміну: посилання на "
                             "неіснуючий запис або на запис є посилання "
                             "(FOREIGN KEY)", "foreign_key")
        if text.startswith("NOT NULL"):
            return DataError(f"База даних відхилила зміну: не заповнено "
                             f"обов'язкове поле {detail} (NOT NULL)", "not_null")
        return DataError(f"База даних відхилила зміну: {text}", "rule")
    lower = text.lower()
    if isinstance(error, sqlite3.OperationalError):
        if "locked" in lower or "busy" in lower:
            return DataError("Базу даних заблоковано іншою програмою. Закрийте її "
                             "і повторіть дію", "locked")
        if "readonly" in lower or "read-only" in lower:
            return DataError("Файл бази даних доступний лише для читання", "readonly")
        if "disk" in lower or "full" in lower or "unable to open" in lower:
            return DataError(f"Не вдалося записати або відкрити файл бази ({text})",
                             "disk")
        if "no such" in lower:
            return DataError(f"Структура бази даних пошкоджена ({text})", "schema")
    if isinstance(error, sqlite3.DatabaseError) and (
            "not a database" in lower or "malformed" in lower):
        return DataError("Файл бази даних пошкоджений або не є базою SQLite",
                         "corrupt")
    return DataError(f"Помилка бази даних: {text}", "other")

SCHEMA = """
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
"""

# День 11: тригери перевіряють стан прокату в самій базі.
# Створюються після migrate_rentals_status (перебудова rentals видаляє тригери).
STATE_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS rentals_initial_status
BEFORE INSERT ON rentals
WHEN NEW.status <> '{INITIAL_STATUS.name}'
BEGIN
    SELECT RAISE(ABORT, '{STATE_ERROR}: новий прокат має бути ISSUED');
END;

CREATE TRIGGER IF NOT EXISTS rentals_status_transition
BEFORE UPDATE OF status ON rentals
WHEN NEW.status <> OLD.status AND NOT EXISTS (
    SELECT 1 FROM status_transitions
    WHERE from_status = OLD.status AND to_status = NEW.status)
BEGIN
    SELECT RAISE(ABORT, '{STATE_ERROR}: перехід заборонено');
END;
"""

# День 12: тригери перевірки даних (валідація в самій базі, docs/validation.md).
# Кожне правило: (назва, таблиця, умова ПОМИЛКИ, повідомлення). З кожного
# правила створюються 2 тригери: BEFORE INSERT і BEFORE UPDATE.
_ISO_DATE = "date({0}) IS NOT {0}"  # дата не у форматі РРРР-ММ-ДД або неіснуюча
VALIDATION_RULES = [
    ("name", "clients",
     f"length(trim(NEW.full_name)) NOT BETWEEN {NAME_MIN_LEN} AND {NAME_MAX_LEN}",
     f"ПІБ має містити від {NAME_MIN_LEN} до {NAME_MAX_LEN} символів"),
    ("phone", "clients",
     "NEW.phone NOT GLOB '+380" + "[0-9]" * 9 + "'",
     "телефон має бути у форматі +380XXXXXXXXX"),
    ("email", "clients",
     f"NEW.email IS NOT NULL AND (NEW.email NOT LIKE '%_@_%._%'"
     f" OR instr(NEW.email, ' ') > 0 OR length(NEW.email) > {EMAIL_MAX_LEN})",
     "email має містити @ і крапку в домені, без пробілів"),
    ("title", "games",
     f"length(trim(NEW.title)) NOT BETWEEN {NAME_MIN_LEN} AND {NAME_MAX_LEN}"
     f" OR length(trim(NEW.genre)) NOT BETWEEN {NAME_MIN_LEN} AND {GENRE_MAX_LEN}",
     f"назва має містити від {NAME_MIN_LEN} до {NAME_MAX_LEN}, жанр від "
     f"{NAME_MIN_LEN} до {GENRE_MAX_LEN} символів"),
    ("integers", "games",
     "typeof(NEW.min_players) <> 'integer' OR typeof(NEW.max_players) <> 'integer'"
     " OR typeof(NEW.age_limit) <> 'integer' OR typeof(NEW.total_copies) <> 'integer'"
     " OR typeof(NEW.available_copies) <> 'integer'"
     f" OR NEW.max_players > {MAX_PLAYERS_LIMIT}",
     f"кількості мають бути цілими числами, гравців не більше {MAX_PLAYERS_LIMIT}"),
    ("price", "games",
     f"typeof(NEW.price_per_day) NOT IN ('integer', 'real')"
     f" OR NEW.price_per_day > {PRICE_MAX}",
     f"ціна має бути числом від 0 до {PRICE_MAX:.0f} грн"),
    ("dates", "rentals",
     _ISO_DATE.format("NEW.issue_date") + " OR " + _ISO_DATE.format("NEW.due_date")
     + " OR (NEW.return_date IS NOT NULL AND "
     + _ISO_DATE.format("NEW.return_date") + ")",
     "дати прокату мають бути у форматі РРРР-ММ-ДД"),
    ("period", "rentals",
     "NEW.due_date <= NEW.issue_date OR NEW.return_date < NEW.issue_date"
     " OR typeof(NEW.cost) NOT IN ('integer', 'real') OR NEW.cost <= 0",
     "строк і повернення не можуть бути раніше видачі, вартість більше 0"),
]


def _validation_triggers():
    parts = []
    for name, table, bad, message in VALIDATION_RULES:
        for event in ("INSERT", "UPDATE"):
            parts.append(
                f"CREATE TRIGGER IF NOT EXISTS {table}_check_{name}_{event.lower()}\n"
                f"BEFORE {event} ON {table}\n"
                f"WHEN {bad}\n"
                f"BEGIN\n"
                f"    SELECT RAISE(ABORT, '{DATA_ERROR}: {message}');\n"
                f"END;\n")
    return "\n".join(parts)


VALIDATION_TRIGGERS = _validation_triggers()

# Таблиця rentals без імені: для оновлення старої бази (див. migrate_rentals_status)
_RENTALS_COLUMNS = SCHEMA.split("CREATE TABLE IF NOT EXISTS rentals")[1].split(";")[0]


def _to_date(text):
    return date.fromisoformat(text) if text else None


def _from_date(value):
    return value.isoformat() if value else None


class Database:
    """Доступ до SQLite: з'єднання, таблиці, CRUD для 4 класів."""

    def __init__(self, path=DEFAULT_PATH):
        """Відкриває (або створює) базу. Файл не відкривається: DataError."""
        self.path = path
        self.connection = None
        self._in_transaction = False
        try:
            self.connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.create_tables()
        except sqlite3.Error as error:
            if self.connection is not None:
                self.connection.close()
            raise explain_sqlite_error(error) from error

    # ---------- службові методи ----------

    def create_tables(self):
        self.connection.executescript(SCHEMA)
        self.connection.commit()
        self.migrate_rentals_status()
        self.create_state_rules()
        self.create_validation_rules()

    def create_validation_rules(self):
        """День 12: тригери перевірки даних (VALIDATION_RULES), IF NOT EXISTS."""
        self.connection.executescript(VALIDATION_TRIGGERS)
        self.connection.commit()

    def trigger_names(self):
        """Назви тригерів у файлі бази (для перевірки схеми)."""
        rows = self._query("SELECT name FROM sqlite_master WHERE type = 'trigger'"
                           " ORDER BY name")
        return [r["name"] for r in rows]

    def check_integrity(self):
        """День 12: перевірка файлу бази. Повертає список проблем ([] = усе гаразд).

        PRAGMA quick_check: структура файлу; PRAGMA foreign_key_check:
        записи, що посилаються на неіснуючі рядки інших таблиць.
        """
        problems = []
        result = self._query("PRAGMA quick_check")[0][0]
        if result != "ok":
            problems.append(f"файл бази: {result}")
        for row in self._query("PRAGMA foreign_key_check"):
            problems.append(f"таблиця {row[0]}, запис {row[1]}: посилання на "
                            f"неіснуючий запис у таблиці {row[2]}")
        return problems

    def create_state_rules(self):
        """День 11: таблиця дозволених переходів і тригери перевірки стану.

        Таблиця заповнюється з models.TRANSITIONS (одне джерело правил),
        INSERT OR IGNORE: повторний запуск нічого не дублює.
        """
        self.connection.executemany(
            "INSERT OR IGNORE INTO status_transitions"
            " (from_status, to_status, event) VALUES (?, ?, ?)",
            [(old.name, new.name, event.name)
             for (old, event), new in TRANSITIONS.items()])
        self.connection.executescript(STATE_TRIGGERS)
        self.connection.commit()

    def allowed_transitions(self, from_status=None):
        """Дозволені переходи з таблиці status_transitions: [(з, у, подія)]."""
        sql = "SELECT from_status, to_status, event FROM status_transitions"
        params = ()
        if from_status is not None:
            sql += " WHERE from_status = ?"
            params = (from_status.name,)
        return [(RentalStatus[r[0]], RentalStatus[r[1]], r[2])
                for r in self._query(sql + " ORDER BY rowid", params)]

    def migrate_rentals_status(self):
        """День 10: додати статус CANCELLED у CHECK таблиці rentals старої бази.

        SQLite не вміє змінювати CHECK, тому таблицю перебудовуємо:
        нова таблиця -> копія всіх рядків -> стара видаляється -> нова
        перейменовується. Дані й ID прокатів зберігаються.
        Повертає True, якщо базу оновлено.
        """
        sql = self._query("SELECT sql FROM sqlite_master WHERE name = 'rentals'")[0][0]
        if "CANCELLED" in sql:
            return False
        self.connection.executescript(f"""
            PRAGMA foreign_keys = OFF;
            BEGIN;
            CREATE TABLE rentals_new {_RENTALS_COLUMNS};
            INSERT INTO rentals_new SELECT * FROM rentals;
            DROP TABLE rentals;
            ALTER TABLE rentals_new RENAME TO rentals;
            COMMIT;
            PRAGMA foreign_keys = ON;
        """)
        return True

    def table_names(self):
        """Назви таблиць, які є у файлі бази (для перевірки схеми)."""
        rows = self._query(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name")
        return [r["name"] for r in rows]

    def counts(self):
        """Скільки записів у кожній таблиці: {"games": 3, ...}."""
        return {t: self._query(f"SELECT COUNT(*) FROM {t}")[0][0]  # t з TABLES
                for t in TABLES}

    def close(self):
        if self.connection is not None:
            self.connection.close()

    @contextmanager
    def transaction(self):
        """Кілька змін як одна: або зберігаються всі, або жодна."""
        self._in_transaction = True
        try:
            yield
            self.connection.commit()
        except BaseException:  # День 12: і Ctrl+C посеред транзакції
            self.connection.rollback()
            raise
        finally:
            self._in_transaction = False

    def _execute(self, sql, params=()):
        """Зміна даних. Будь-яка помилка SQLite -> DataError (День 12)."""
        try:
            cursor = self.connection.execute(sql, params)
            if not self._in_transaction:
                self.connection.commit()
        except (sqlite3.Error, OverflowError) as error:
            if not self._in_transaction:
                self.connection.rollback()
            raise explain_sqlite_error(error) from error
        return cursor

    def _query(self, sql, params=()):
        """Читання даних. Помилка SQLite або завелике число -> DataError."""
        try:
            return self.connection.execute(sql, params).fetchall()
        except (sqlite3.Error, OverflowError) as error:
            raise explain_sqlite_error(error) from error

    # ---------- рядок таблиці -> об'єкт ----------

    @staticmethod
    def _row_to_game(row):
        return Game(
            id=row["id"], title=row["title"], genre=row["genre"],
            min_players=row["min_players"], max_players=row["max_players"],
            age_limit=row["age_limit"], price_per_day=row["price_per_day"],
            total_copies=row["total_copies"],
            available_copies=row["available_copies"],
            is_active=bool(row["is_active"]),
        )

    @staticmethod
    def _row_to_client(row):
        return Client(
            id=row["id"], full_name=row["full_name"], phone=row["phone"],
            email=row["email"], registered_at=_to_date(row["registered_at"]),
        )

    @staticmethod
    def _row_to_rental(row):
        return Rental(
            id=row["id"], game_id=row["game_id"], client_id=row["client_id"],
            issue_date=_to_date(row["issue_date"]),
            due_date=_to_date(row["due_date"]),
            return_date=_to_date(row["return_date"]),
            cost=row["cost"], status=RentalStatus[row["status"]],
        )

    @staticmethod
    def _row_to_operation(row):
        return Operation(
            id=row["id"], rental_id=row["rental_id"],
            op_type=OperationType[row["op_type"]],
            op_date=_to_date(row["op_date"]),
            status_from=(RentalStatus[row["status_from"]]
                         if row["status_from"] else None),
            status_to=RentalStatus[row["status_to"]],
            amount=row["amount"], note=row["note"],
        )

    @staticmethod
    def _row_to_fine(row):
        return Fine(
            id=row["id"], rental_id=row["rental_id"],
            days_overdue=row["days_overdue"], amount=row["amount"],
            is_paid=bool(row["is_paid"]),
        )

    # ---------- ігри ----------

    def add_game(self, game):
        cursor = self._execute(
            "INSERT INTO games (title, genre, min_players, max_players, age_limit,"
            " price_per_day, total_copies, available_copies, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (game.title, game.genre, game.min_players, game.max_players,
             game.age_limit, game.price_per_day, game.total_copies,
             game.available_copies, int(game.is_active)),
        )
        game.id = cursor.lastrowid
        return game

    def get_game(self, game_id):
        rows = self._query("SELECT * FROM games WHERE id = ?", (game_id,))
        return self._row_to_game(rows[0]) if rows else None

    def update_game(self, game):
        """UPDATE games: усі поля гри з ID game.id. Повертає кількість рядків."""
        return self._execute(
            "UPDATE games SET title = ?, genre = ?, min_players = ?, max_players = ?,"
            " age_limit = ?, price_per_day = ?, total_copies = ?,"
            " available_copies = ?, is_active = ? WHERE id = ?",
            (game.title, game.genre, game.min_players, game.max_players,
             game.age_limit, game.price_per_day, game.total_copies,
             game.available_copies, int(game.is_active), game.id),
        ).rowcount

    def take_game_copy(self, game_id):
        """Видати один примірник прямо в базі (День 9).

        Умова в WHERE: гра активна і вільний примірник ще є. Якщо умова
        не виконалась, рядок не змінюється і метод повертає 0, тоді
        сервіс скасовує всю транзакцію видачі.
        """
        return self._execute(
            "UPDATE games SET available_copies = available_copies - 1"
            " WHERE id = ? AND is_active = 1 AND available_copies > 0",
            (game_id,),
        ).rowcount

    def return_game_copy(self, game_id):
        """Повернути один примірник на полицю прямо в базі (День 10).

        Умова в WHERE: вільних примірників менше, ніж усього. Повертає 0,
        якщо всі примірники вже на місці (повернення зайвого примірника).
        """
        return self._execute(
            "UPDATE games SET available_copies = available_copies + 1"
            " WHERE id = ? AND available_copies < total_copies",
            (game_id,),
        ).rowcount

    def delete_game(self, game_id):
        """DELETE FROM games. Гру, на яку посилаються прокати, база не видалить."""
        try:
            return self._execute("DELETE FROM games WHERE id = ?", (game_id,)).rowcount
        except DataError as error:
            if error.kind == "foreign_key":
                raise ValueError("Неможливо видалити: у гри є прокати") from None
            raise

    def count_rentals(self, client_id=None, game_id=None):
        """Скільки прокатів (усіх статусів) у клієнта або гри: SELECT COUNT(*)."""
        sql = "SELECT COUNT(*) FROM rentals WHERE 1 = 1"
        params = []
        if client_id is not None:
            sql += " AND client_id = ?"
            params.append(client_id)
        if game_id is not None:
            sql += " AND game_id = ?"
            params.append(game_id)
        return self._query(sql, params)[0][0]

    def list_games(self, only_active=False, order_by="title"):
        if order_by not in ("title", "id"):
            raise ValueError("Сортування можливе за: id, title")
        sql = "SELECT * FROM games"
        if only_active:
            sql += " WHERE is_active = 1"
        rows = self._query(sql + f" ORDER BY {order_by}")  # order_by перевірено вище
        return [self._row_to_game(r) for r in rows]

    def search_games(self, text="", genre=None, players=None, only_available=False,
                     order_by="title"):
        """Пошук за частиною назви, фільтр за жанром / кількістю гравців / наявністю."""
        allowed_order = {"title", "price_per_day", "genre", "age_limit"}
        if order_by not in allowed_order:
            raise ValueError(f"Сортування можливе за: {', '.join(sorted(allowed_order))}")
        sql = "SELECT * FROM games WHERE 1 = 1"
        params = []
        if genre:
            sql += " AND genre = ?"
            params.append(genre)
        if players is not None:
            sql += " AND min_players <= ? AND max_players >= ?"
            params += [players, players]
        if only_available:
            sql += " AND is_active = 1 AND available_copies > 0"
        sql += f" ORDER BY {order_by}"  # order_by перевірено списком вище
        games = [self._row_to_game(r) for r in self._query(sql, params)]
        # LIKE у SQLite не розрізняє регістр тільки для латиниці,
        # тому пошук за назвою (кирилиця) робимо в Python
        text = text.strip().casefold()
        return [g for g in games if text in g.title.casefold()]

    # ---------- клієнти ----------

    def add_client(self, client):
        try:
            cursor = self._execute(
                "INSERT INTO clients (full_name, phone, email, registered_at)"
                " VALUES (?, ?, ?, ?)",
                (client.full_name, client.phone, client.email,
                 _from_date(client.registered_at)),
            )
        except DataError as error:
            if error.kind == "unique":
                raise ValueError("Клієнт з таким телефоном уже існує") from None
            raise
        client.id = cursor.lastrowid
        return client

    def get_client(self, client_id):
        rows = self._query("SELECT * FROM clients WHERE id = ?", (client_id,))
        return self._row_to_client(rows[0]) if rows else None

    def get_client_by_phone(self, phone):
        """Клієнт з таким телефоном або None (День 12: перевірка до збереження)."""
        rows = self._query("SELECT * FROM clients WHERE phone = ?", (phone,))
        return self._row_to_client(rows[0]) if rows else None

    def update_client(self, client):
        """UPDATE clients: ПІБ, телефон, email. Повертає кількість рядків."""
        try:
            return self._execute(
                "UPDATE clients SET full_name = ?, phone = ?, email = ? WHERE id = ?",
                (client.full_name, client.phone, client.email, client.id),
            ).rowcount
        except DataError as error:
            if error.kind == "unique":
                raise ValueError("Клієнт з таким телефоном уже існує") from None
            raise

    def delete_client(self, client_id):
        """DELETE FROM clients. Клієнта, на якого посилаються прокати, база не видалить."""
        try:
            return self._execute("DELETE FROM clients WHERE id = ?",
                                 (client_id,)).rowcount
        except DataError as error:
            if error.kind == "foreign_key":
                raise ValueError("Неможливо видалити: у клієнта є прокати") from None
            raise

    def list_clients(self, order_by="full_name"):
        if order_by not in ("full_name", "id"):
            raise ValueError("Сортування можливе за: id, full_name")
        rows = self._query(f"SELECT * FROM clients ORDER BY {order_by}")
        return [self._row_to_client(r) for r in rows]

    # ---------- прокати ----------

    def add_rental(self, rental):
        cursor = self._execute(
            "INSERT INTO rentals (game_id, client_id, issue_date, due_date,"
            " return_date, cost, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (rental.game_id, rental.client_id, _from_date(rental.issue_date),
             _from_date(rental.due_date), _from_date(rental.return_date),
             rental.cost, rental.status.name),
        )
        rental.id = cursor.lastrowid
        return rental

    def get_rental(self, rental_id):
        rows = self._query("SELECT * FROM rentals WHERE id = ?", (rental_id,))
        return self._row_to_rental(rows[0]) if rows else None

    def update_rental(self, rental):
        """UPDATE rentals: строк, вартість, дата повернення, статус.

        Гру і клієнта в прокаті не змінюємо: для цього прокат анулюють
        і оформлюють новий.
        """
        return self._execute(
            "UPDATE rentals SET due_date = ?, cost = ?, return_date = ?, status = ?"
            " WHERE id = ?",
            (_from_date(rental.due_date), rental.cost,
             _from_date(rental.return_date), rental.status.name, rental.id),
        ).rowcount

    def finish_rental(self, rental, allowed_from):
        """Завершити прокат (повернення або скасування), День 10.

        UPDATE зі статусом і датою повернення з rental, але тільки якщо
        в базі прокат ще має один зі статусів allowed_from. Повертає 0,
        якщо прокат уже завершено (захист від повторного завершення).
        """
        marks = ", ".join("?" * len(allowed_from))
        return self._execute(
            "UPDATE rentals SET return_date = ?, status = ?"
            f" WHERE id = ? AND status IN ({marks})",
            (_from_date(rental.return_date), rental.status.name, rental.id,
             *[s.name for s in allowed_from]),
        ).rowcount

    def delete_rental(self, rental_id):
        """DELETE FROM rentals (з історією операцій). Прокат зі штрафом база не видалить."""
        try:
            self._execute("DELETE FROM operations WHERE rental_id = ?", (rental_id,))
            return self._execute("DELETE FROM rentals WHERE id = ?",
                                 (rental_id,)).rowcount
        except DataError as error:
            if error.kind == "foreign_key":
                raise ValueError("Неможливо видалити: до прокату нараховано штраф") from None
            raise

    def delete_client_history(self, client_id):
        """DELETE штрафів і прокатів клієнта (спочатку fines, потім rentals).

        Повертає (скільки прокатів, скільки штрафів видалено).
        Викликати всередині transaction() разом із delete_client.
        """
        self._execute(
            "DELETE FROM operations WHERE rental_id IN"
            " (SELECT id FROM rentals WHERE client_id = ?)", (client_id,))
        fines = self._execute(
            "DELETE FROM fines WHERE rental_id IN"
            " (SELECT id FROM rentals WHERE client_id = ?)", (client_id,)).rowcount
        rentals = self._execute("DELETE FROM rentals WHERE client_id = ?",
                                (client_id,)).rowcount
        return rentals, fines

    def list_rentals(self, client_id=None, game_id=None, statuses=None):
        """Прокати з фільтром за клієнтом, грою і списком статусів."""
        sql = "SELECT * FROM rentals WHERE 1 = 1"
        params = []
        if client_id is not None:
            sql += " AND client_id = ?"
            params.append(client_id)
        if game_id is not None:
            sql += " AND game_id = ?"
            params.append(game_id)
        if statuses:
            sql += f" AND status IN ({', '.join('?' * len(statuses))})"
            params += [s.name for s in statuses]
        rows = self._query(sql + " ORDER BY issue_date, id", params)
        return [self._row_to_rental(r) for r in rows]

    def rental_details(self, rental_id=None, client_id=None):
        """Прокати разом з назвою гри і ПІБ клієнта (SELECT з JOIN трьох таблиць).

        Повертає список пар (Rental, назва гри, ПІБ клієнта).
        """
        sql = ("SELECT r.*, g.title AS game_title, c.full_name AS client_name"
               " FROM rentals r"
               " JOIN games g ON g.id = r.game_id"
               " JOIN clients c ON c.id = r.client_id"
               " WHERE 1 = 1")
        params = []
        if rental_id is not None:
            sql += " AND r.id = ?"
            params.append(rental_id)
        if client_id is not None:
            sql += " AND r.client_id = ?"
            params.append(client_id)
        rows = self._query(sql + " ORDER BY r.id", params)
        return [(self._row_to_rental(r), r["game_title"], r["client_name"])
                for r in rows]

    # ---------- штрафи ----------

    def add_fine(self, fine):
        cursor = self._execute(
            "INSERT INTO fines (rental_id, days_overdue, amount, is_paid)"
            " VALUES (?, ?, ?, ?)",
            (fine.rental_id, fine.days_overdue, fine.amount, int(fine.is_paid)),
        )
        fine.id = cursor.lastrowid
        return fine

    def get_fine(self, fine_id):
        rows = self._query("SELECT * FROM fines WHERE id = ?", (fine_id,))
        return self._row_to_fine(rows[0]) if rows else None

    def update_fine(self, fine):
        return self._execute("UPDATE fines SET is_paid = ? WHERE id = ?",
                             (int(fine.is_paid), fine.id)).rowcount

    def mark_fine_paid(self, fine_id):
        """Сплатити штраф, тільки якщо він ще не сплачений (0 = уже сплачено)."""
        return self._execute("UPDATE fines SET is_paid = 1 WHERE id = ? AND is_paid = 0",
                             (fine_id,)).rowcount

    def get_fine_by_rental(self, rental_id):
        rows = self._query("SELECT * FROM fines WHERE rental_id = ?", (rental_id,))
        return self._row_to_fine(rows[0]) if rows else None

    def list_fines(self, client_id=None, only_unpaid=False):
        sql = "SELECT f.* FROM fines f JOIN rentals r ON r.id = f.rental_id WHERE 1 = 1"
        params = []
        if client_id is not None:
            sql += " AND r.client_id = ?"
            params.append(client_id)
        if only_unpaid:
            sql += " AND f.is_paid = 0"
        rows = self._query(sql + " ORDER BY f.id", params)
        return [self._row_to_fine(r) for r in rows]

    # ---------- історія операцій (День 10) ----------

    def add_operation(self, operation):
        cursor = self._execute(
            "INSERT INTO operations (rental_id, op_type, op_date, status_from,"
            " status_to, amount, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (operation.rental_id, operation.op_type.name,
             _from_date(operation.op_date),
             operation.status_from.name if operation.status_from else None,
             operation.status_to.name, operation.amount, operation.note),
        )
        operation.id = cursor.lastrowid
        return operation

    def list_operations(self, rental_id=None):
        sql = "SELECT * FROM operations WHERE 1 = 1"
        params = []
        if rental_id is not None:
            sql += " AND rental_id = ?"
            params.append(rental_id)
        rows = self._query(sql + " ORDER BY id", params)
        return [self._row_to_operation(r) for r in rows]

    def operation_details(self, rental_id=None, client_id=None):
        """Історія операцій з назвою гри і ПІБ клієнта (JOIN чотирьох таблиць).

        Повертає список трійок (Operation, назва гри, ПІБ клієнта).
        """
        sql = ("SELECT o.*, g.title AS game_title, c.full_name AS client_name"
               " FROM operations o"
               " JOIN rentals r ON r.id = o.rental_id"
               " JOIN games g ON g.id = r.game_id"
               " JOIN clients c ON c.id = r.client_id"
               " WHERE 1 = 1")
        params = []
        if rental_id is not None:
            sql += " AND o.rental_id = ?"
            params.append(rental_id)
        if client_id is not None:
            sql += " AND r.client_id = ?"
            params.append(client_id)
        rows = self._query(sql + " ORDER BY o.id", params)
        return [(self._row_to_operation(r), r["game_title"], r["client_name"])
                for r in rows]


if __name__ == "__main__":
    # python database.py: створити (або відкрити наявний) rental.db і показати таблиці
    db = Database()
    print(f"База: {db.path}")
    for name, count in db.counts().items():
        print(f"  {name}: {count} записів")
    db.close()
