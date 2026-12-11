# Модель даних: класи та база даних

**Варіант 10.** Система управління прокатом настільних ігор
**Рівень складності:** високий (10–12 балів)

База даних спроєктована на День 4. На День 6 класи реалізовано в `models.py`, `services.py` і `database.py` (клас `Database` створює ці таблиці і виконує запити).

---

## 1. UML Class Diagram

![Class Diagram](class-diagram.png)

Діаграму оновлено в День 15 відповідно до фактичної реалізації (стани, історія операцій, 4 стратегії штрафу, меню, звіти сервісу). Що змінилось і чому: [integration-check.md, розділ 7](integration-check.md#7-оновлена-uml-class-diagram).

## 2. Класи предметної області

### 2.1. `Game`: настільна гра

| Атрибут | Тип | Опис |
|---|---|---|
| id | int | унікальний ідентифікатор (з БД) |
| title | str | назва гри |
| genre | str | жанр (стратегія, вечірка, кооператив …) |
| min_players | int | мінімальна кількість гравців |
| max_players | int | максимальна кількість гравців |
| age_limit | int | вікове обмеження (0–18) |
| price_per_day | float | ціна прокату за день, грн |
| total_copies | int | усього примірників |
| available_copies | int | вільних примірників зараз |
| is_active | bool | `False`, якщо гру списано |

| Метод | Що робить |
|---|---|
| `is_available() -> bool` | `True`, якщо гра активна і `available_copies > 0` (BR-01) |
| `suits_players(n) -> bool` | чи підходить гра для `n` гравців (для фільтра) |
| `take_copy()` | зменшує `available_copies` на 1; помилка, якщо примірників немає |
| `return_copy()` | збільшує `available_copies` на 1, але не більше `total_copies` |
| `deactivate()` | списує гру (`is_active = False`) |
| `validate()` | перевіряє дані за BR-14 – BR-16, у разі помилки кидає `ValueError` |

### 2.2. `Client`: клієнт

| Атрибут | Тип | Опис |
|---|---|---|
| id | int | унікальний ідентифікатор |
| full_name | str | ПІБ |
| phone | str | телефон `+380XXXXXXXXX`, унікальний |
| email | str \| None | email, необов'язковий |
| registered_at | date | дата реєстрації |

| Метод | Що робить |
|---|---|
| `validate()` | перевіряє ПІБ, формат телефону та email (BR-14, BR-17, BR-18) |
| `__str__()` | рядок для виведення в консоль |

### 2.3. `Rental`: прокат

| Атрибут | Тип | Опис |
|---|---|---|
| id | int | унікальний ідентифікатор |
| game_id | int | ID гри |
| client_id | int | ID клієнта |
| issue_date | date | дата видачі |
| due_date | date | планова дата повернення |
| return_date | date \| None | фактична дата повернення (`None`, поки гру не повернули) |
| cost | float | вартість прокату |
| status | RentalStatus | поточний статус |

| Метод | Що робить |
|---|---|
| `is_active() -> bool` | `True`, якщо статус «Видано» або «Прострочено» |
| `days_overdue(on_date) -> int` | кількість днів прострочення на дату (0, якщо не прострочено) |
| `change_status(new)` | змінює статус тільки якщо перехід дозволений, інакше `InvalidTransition` (підклас `ValueError`, BR-10) |
| `apply(event)` | (День 11) подія автомата станів `RentalEvent`: новий стан з таблиці `TRANSITIONS` або `InvalidTransition` |
| `allowed_events()` | (День 11) які події можливі в поточному стані |
| `mark_overdue(today) -> bool` | переводить у «Прострочено», якщо `today > due_date` (BR-08) |
| `close(return_date)` | ставить дату повернення і статус «Повернено» (BR-07) |
| `cancel()` | статус «Скасовано» (День 10, BR-20), запис не видаляється |

### 2.4. `Fine`: штраф

| Атрибут | Тип | Опис |
|---|---|---|
| id | int | унікальний ідентифікатор |
| rental_id | int | ID прокату, за який нараховано штраф |
| days_overdue | int | кількість днів прострочення |
| amount | float | сума штрафу, грн |
| is_paid | bool | чи сплачено |

| Метод | Що робить |
|---|---|
| `pay()` | позначає штраф сплаченим; помилка, якщо вже сплачено |

### 2.5. `RentalStatus`: перелік статусів (`Enum`)

| Значення | Текст | Можна перейти в |
|---|---|---|
| `ISSUED` | Видано | `OVERDUE`, `RETURNED`, `CANCELLED` |
| `OVERDUE` | Прострочено | `RETURNED` |
| `RETURNED` | Повернено | нікуди (кінцевий стан) |
| `CANCELLED` | Скасовано | нікуди (кінцевий стан, День 10) |

`ISSUED` переходить у `CANCELLED` за правилом BR-20. Метод `is_final()` повертає `True` для кінцевих статусів, `allowed_targets()` і `forbidden_targets()` (День 11) повертають списки станів.

**День 11: автомат станів.** Подія `RentalEvent` (`MARK_OVERDUE` «строк минув», `RETURN` «повернення гри», `CANCEL` «скасування»), словник `TRANSITIONS` (стан + подія → новий стан), виняток `InvalidTransition`. Повний опис, State Machine Diagram і заборонені переходи: [states.md](states.md).

### 2.6. `Operation`: запис історії операцій (День 10)

| Атрибут | Тип | Опис |
|---|---|---|
| id | int | унікальний ідентифікатор |
| rental_id | int | ID прокату |
| op_type | OperationType | `ISSUE`, `OVERDUE`, `RETURN`, `CANCEL`, `EXTEND`, `FINE_PAID` |
| op_date | date | дата операції |
| status_from / status_to | RentalStatus | статус прокату до і після (`None` до видачі) |
| amount | float | гроші операції, грн |
| note | str | пояснення |

Метод `can_change_to(new) -> bool` перевіряє перехід за цією таблицею.

## 3. Допоміжні класи

| Клас | Модуль | Призначення |
|---|---|---|
| `Database` | `database.py` | Відкриває з'єднання з `rental.db`, створює таблиці, виконує параметризовані SQL-запити (додати, отримати, оновити, видалити, пошук). Перетворює рядки БД на об'єкти `Game`, `Client`, `Rental`, `Fine`. |
| `RentalService` | `services.py` | Бізнес-логіка: видача, повернення, перевірка прострочень, сплата штрафу, перевірка права клієнта. Використовує `Database` для збереження і `FineStrategy` для розрахунку штрафу. |
| `FineStrategy` | `fine_strategies.py` | Інтерфейс (абстрактний клас) з методом `calculate(price_per_day, days_overdue)`. |
| `StandardFineStrategy` | `fine_strategies.py` | Стандартний тариф (BR-09): днів × 50% ціни за день. |
| `GraceDayFineStrategy` | `fine_strategies.py` | Акція: перший день прострочення без штрафу, далі 50% ціни за день (День 14). |
| `CappedFineStrategy` | `fine_strategies.py` | 50% ціни за день, але не більше вартості 5 днів прокату (День 14). |
| `RegularClientFineStrategy` | `fine_strategies.py` | Пільговий тариф для постійних клієнтів (5 і більше повернень без запізнень): днів × 25% ціни за день. |

Це патерн **Strategy**: `RentalService` (контекст) не знає, як саме рахується штраф, а викликає `strategy.calculate(...)` у вибраної стратегії. Основний тариф вибирає адміністратор у меню (10. Тарифи штрафів), вибір зберігається в таблиці `settings`. Щоб додати новий тариф, достатньо створити новий клас-стратегію, не змінюючи сервіс. Обґрунтування, учасники і UML-діаграма: [design-pattern.md](design-pattern.md).

## 4. Зв'язки між класами

| Зв'язок | Тип | Кратність | Пояснення |
|---|---|---|---|
| Client — Rental | асоціація | 1 — 0..* | Один клієнт може мати багато прокатів; кожен прокат належить одному клієнту. |
| Game — Rental | асоціація | 1 — 0..* | Одна гра може видаватись багато разів; кожен прокат стосується однієї гри. |
| Rental ◆— Fine | композиція | 1 — 0..1 | Штраф існує тільки разом з прокатом, за який його нараховано. Не більше одного штрафу на прокат. |
| Rental → RentalStatus | асоціація | 1 — 1 | Кожен прокат має рівно один поточний статус. |
| RentalService → Database | залежність «use» | | Сервіс зберігає і читає дані через `Database`. |
| RentalService → Rental | залежність «create» | | Сервіс створює нові прокати під час видачі. |
| RentalService → FineStrategy | залежність «use» | | Сервіс рахує штраф через обрану стратегію. |
| Standard/GraceDay/Capped/RegularClientFineStrategy ⇢ FineStrategy | реалізація | | Конкретні стратегії реалізують інтерфейс. |

## 5. Де і як зберігаються об'єкти

- Усі об'єкти зберігаються в **базі даних SQLite**, у файлі `rental.db` поруч із програмою. Списки Python для постійного зберігання не використовуються.
- Кожному класу предметної області відповідає одна таблиця: `Game` → `games`, `Client` → `clients`, `Rental` → `rentals`, `Fine` → `fines`.
- Унікальні ідентифікатори генерує сама база (`INTEGER PRIMARY KEY AUTOINCREMENT`).
- Об'єкти Python створюються з рядків БД тільки тоді, коли вони потрібні (наприклад, для показу списку або перевірки правила), і після зміни записуються назад SQL-запитом `UPDATE`.
- Видача і повернення змінюють дві таблиці одночасно (наприклад, `rentals` і `games`), тому виконуються в одній **транзакції**: або зберігаються обидві зміни, або жодна.
- Для автотестів використовується окрема база в пам'яті (`:memory:`).

---

## 6. ER-діаграма

![ER Diagram](er-diagram.png)

## 7. Таблиці бази даних

### `clients`

| Поле | Тип | Обмеження |
|---|---|---|
| id | INTEGER | **PK**, AUTOINCREMENT |
| full_name | TEXT | NOT NULL |
| phone | TEXT | NOT NULL, UNIQUE |
| email | TEXT | може бути NULL |
| registered_at | TEXT | NOT NULL, дата `РРРР-ММ-ДД` |

### `games`

| Поле | Тип | Обмеження |
|---|---|---|
| id | INTEGER | **PK**, AUTOINCREMENT |
| title | TEXT | NOT NULL |
| genre | TEXT | NOT NULL |
| min_players | INTEGER | NOT NULL, CHECK ≥ 1 |
| max_players | INTEGER | NOT NULL, CHECK ≥ min_players |
| age_limit | INTEGER | NOT NULL, CHECK 0–18 |
| price_per_day | REAL | NOT NULL, CHECK > 0 |
| total_copies | INTEGER | NOT NULL, CHECK 1–50 |
| available_copies | INTEGER | NOT NULL, CHECK 0 ≤ available ≤ total |
| is_active | INTEGER | NOT NULL, DEFAULT 1 (1 активна, 0 списана) |

### `rentals`

| Поле | Тип | Обмеження |
|---|---|---|
| id | INTEGER | **PK**, AUTOINCREMENT |
| game_id | INTEGER | NOT NULL, **FK → games(id)** |
| client_id | INTEGER | NOT NULL, **FK → clients(id)** |
| issue_date | TEXT | NOT NULL |
| due_date | TEXT | NOT NULL |
| return_date | TEXT | NULL, поки гру не повернули |
| cost | REAL | NOT NULL |
| status | TEXT | NOT NULL, CHECK IN ('ISSUED', 'OVERDUE', 'RETURNED', 'CANCELLED') |

### `fines`

| Поле | Тип | Обмеження |
|---|---|---|
| id | INTEGER | **PK**, AUTOINCREMENT |
| rental_id | INTEGER | NOT NULL, UNIQUE, **FK → rentals(id)** |
| days_overdue | INTEGER | NOT NULL, CHECK > 0 |
| amount | REAL | NOT NULL, CHECK > 0 |
| is_paid | INTEGER | NOT NULL, DEFAULT 0 |

### `operations` (День 10)

| Поле | Тип | Обмеження |
|---|---|---|
| id | INTEGER | **PK**, AUTOINCREMENT |
| rental_id | INTEGER | NOT NULL, **FK → rentals(id)** |
| op_type | TEXT | NOT NULL, CHECK IN ('ISSUE', 'OVERDUE', 'RETURN', 'CANCEL', 'EXTEND', 'FINE_PAID') |
| op_date | TEXT | NOT NULL |
| status_from | TEXT | NULL для видачі |
| status_to | TEXT | NOT NULL |
| amount | REAL | NOT NULL, DEFAULT 0 |
| note | TEXT | NOT NULL, DEFAULT '' |

### `status_transitions` (День 11)

Дозволені переходи станів прокату. Заповнюється з `models.TRANSITIONS` при кожному запуску (`INSERT OR IGNORE`).

| Поле | Тип | Обмеження |
|---|---|---|
| from_status | TEXT | NOT NULL, **PK** (разом з to_status) |
| to_status | TEXT | NOT NULL, **PK** (разом з from_status) |
| event | TEXT | NOT NULL (`MARK_OVERDUE`, `RETURN`, `CANCEL`) |

Вміст: `ISSUED → OVERDUE`, `ISSUED → RETURNED`, `ISSUED → CANCELLED`, `OVERDUE → RETURNED`.

**Тригери (День 11):** `rentals_initial_status` (новий прокат лише `ISSUED`) і `rentals_status_transition` (`UPDATE status` лише за рядком із `status_transitions`, інакше `RAISE(ABORT)`). SQL: `schema.sql`, опис: [states.md](states.md), розділ 5.

**Тригери перевірки даних (День 12):** 16 тригерів `<таблиця>_check_<правило>_insert/update` (по 2 на кожне з 8 правил `database.VALIDATION_RULES`): довжина ПІБ, назви і жанру, формат телефону і email (`clients`, `games`), цілі числа й межі гравців, ціна до 10000 грн (`games`), формат дат `РРРР-ММ-ДД` і порядок дат прокату, вартість > 0 (`rentals`). Разом з `CHECK`, `UNIQUE`, `FOREIGN KEY` і `NOT NULL` вони не пропускають некоректні дані навіть прямим SQL. Опис: [validation.md](validation.md), розділ 4.

## 8. Ключі та зв'язки таблиць

| Зовнішній ключ | Посилається на | Зв'язок | Що забезпечує |
|---|---|---|---|
| `rentals.client_id` | `clients.id` | 1 : N | Прокат не може існувати без клієнта. |
| `rentals.game_id` | `games.id` | 1 : N | Прокат не може існувати без гри. |
| `fines.rental_id` (UNIQUE) | `rentals.id` | 1 : 0..1 | Штраф прив'язаний до одного прокату; `UNIQUE` не дає створити два штрафи на один прокат. |
| `operations.rental_id` | `rentals.id` | 1 : N | Кожен запис історії належить прокату (День 10). |

- Зовнішні ключі в SQLite потрібно ввімкнути командою `PRAGMA foreign_keys = ON` при кожному підключенні.
- Видалення клієнта чи гри, на які посилаються прокати, база не дозволить (поведінка за замовчуванням `ON DELETE RESTRICT`). Це підтримує бізнес-правила BR-11 і BR-12: гру з історією прокатів можна тільки списати.

## 9. Попередній SQL для створення таблиць

```sql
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
    status      TEXT NOT NULL CHECK (status IN ('ISSUED', 'OVERDUE', 'RETURNED'))
);

CREATE TABLE IF NOT EXISTS fines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    rental_id    INTEGER NOT NULL UNIQUE REFERENCES rentals(id),
    days_overdue INTEGER NOT NULL CHECK (days_overdue > 0),
    amount       REAL    NOT NULL CHECK (amount > 0),
    is_paid      INTEGER NOT NULL DEFAULT 0
);
```
