# Перевірка відповідності UML-діаграм реалізованому коду (День 19)

**Навчальна практика, варіант 10.** Дата перевірки: 14.12.2026. Код: стан після виправлення BUG-01.

**Як перевіряли.** Кожну діаграму порівняно з кодом двома способами:

1. **Автоматично (Class Diagram і Strategy).** Текст SVG-діаграм розібрано, кожен клас, атрибут, метод, перелічення і dataclass, показаний на діаграмі, перевірено в коді (`hasattr`, `inspect`): чи він існує в потрібному модулі й класі. Зворотно перевірено, які публічні методи є в коді, але не показані на діаграмі.
2. **Вручну (Use Case, State Machine, ER).** Пункти меню, переходи станів (`models.TRANSITIONS`) і таблиці бази (`schema.sql`, `database.py`) порівняно з діаграмами рядок за рядком.

## 1. Підсумок

| Діаграма | Файл | Результат перевірки | Що зроблено |
|---|---|---|---|
| Class Diagram | [class-diagram.png](class-diagram.png) | **відповідає**: 197 з 197 елементів знайдено в коді, розбіжностей 0 | уточнено підпис `Cancelled`: «-», Ctrl+C **або Ctrl+D** (після виправлення BUG-01) |
| Strategy (патерн) | [strategy-diagram.png](strategy-diagram.png) | **відповідає**: `FineStrategy` + 4 стратегії, `FINE_STRATEGIES`, `make_fine_strategy`, методи контексту `RentalService` | без змін |
| State Machine | [state-diagram.png](state-diagram.png) | **відповідає**: 4 стани, 4 дозволені переходи = `models.TRANSITIONS` = таблиця `status_transitions` | без змін |
| ER-діаграма | [er-diagram.png](er-diagram.png) | **не відповідала**: показувала 4 таблиці з 7 (День 4), у `rentals.status` не було `CANCELLED` | **перемальовано**: 7 таблиць, усі `CHECK`, зв'язки FK і логічний зв'язок через тригер |
| Use Case | [use-case.png](use-case.png) | **майже відповідала**: не було варіанту використання для пункту меню 10 «Тарифи штрафів» (додано в День 14) | **додано UC-14** «Налаштувати тариф штрафу» на діаграму і в [scenarios.md](scenarios.md) |

## 2. Class Diagram

Перевірено класи й елементи:

| Модуль | Класи / елементи на діаграмі | Знайдено |
|---|---|---|
| `models.py` | `Game` (10 атрибутів, 6 методів), `Client` (5 + 2), `Rental` (8 + 7), `Fine` (5 + 1), `Operation` (8), `RentalStatus` (4 значення + 2 методи), `RentalEvent` (3), `OperationType` (6), `InvalidTransition` | усі |
| `services.py` | `RentalService`: 3 атрибути, 33 методи; 13 dataclass результатів (`IssuePlan`, `ReturnPlan`, `RentalState`, `FinePreview`, `ClientSummary`, `OverdueItem`, `Statistics` тощо) | усі |
| `database.py` | `Database`: `path`, `connection`, `create_tables`, `transaction`, `add_*` / `get_*` / `list_*`, `take_game_copy`, `return_game_copy`, `finish_rental`, `mark_fine_paid`, `find_*`, `get_setting` / `set_setting`, `statistics`, `top_games`; `DataError.kind` | усі |
| `fine_strategies.py` | `FineStrategy` (`CODE`, `NAME`, `RULE`, `calculate`, `_check`), 4 стратегії, `FINE_STRATEGIES`, `BASE_TARIFFS`, `DEFAULT_TARIFF`, `make_fine_strategy` | усі |
| `main.py` | `main`, `build_menu`, `run_action`, `ask_game`, `ask_client`, `ask_rental_row`, `overdue_rentals`, `show_statistics`, `issue_game`, `return_game`, `pay_fine`, меню пошуку, тарифів, прокатів; винятки `Cancelled`, `ActionStopped` | усі |

**Разом: 197 елементів, 197 знайдено, 0 розбіжностей.**

Зворотна перевірка: у `RentalService` є ще 27 допоміжних публічних методів (перевірки `check_*`, `update_*`, `delete_*`, `client_history`, `quick_search` тощо), у `Rental` метод `allowed_events`, у `Game` властивість `rented_copies`. На діаграмі вони не показані навмисно, щоб вона читалася; діаграма показує основні операції кожного процесу. Це спрощення, а не розбіжність: нічого з показаного на діаграмі не відсутнє в коді, і зв'язки (main → RentalService → Database, RentalService → FineStrategy) збігаються з імпортами модулів (`main.py` не звертається до `Database` напряму, перевірено тестом `test_integration`).

## 3. State Machine Diagram

| Перехід на діаграмі | `models.TRANSITIONS` | `status_transitions` (SQLite) |
|---|---|---|
| Видано → Прострочено (строк минув) | `(ISSUED, MARK_OVERDUE) → OVERDUE` | `ISSUED, OVERDUE, MARK_OVERDUE` |
| Видано → Повернено (повернення гри) | `(ISSUED, RETURN) → RETURNED` | `ISSUED, RETURNED, RETURN` |
| Видано → Скасовано (скасування, BR-20) | `(ISSUED, CANCEL) → CANCELLED` | `ISSUED, CANCELLED, CANCEL` |
| Прострочено → Повернено (повернення + штраф) | `(OVERDUE, RETURN) → RETURNED` | `OVERDUE, RETURNED, RETURN` |

Заборонені переходи з діаграми (з кінцевих станів, Прострочено → Видано / Скасовано, повторне повернення) відхиляються в `Rental.change_status()` (`InvalidTransition`), у сервісі і тригером `rentals_status_transition`. Перевірено тестами `tests/test_states.py` (34 тести).

## 4. ER-діаграма (виправлено)

Стара діаграма (День 4) показувала лише `clients`, `games`, `rentals`, `fines`, а `rentals.status` мав `CHECK (ISSUED | OVERDUE | RETURNED)`. У коді з Днів 10–14 є ще 3 таблиці і стан `CANCELLED`. Нова діаграма побудована за `schema.sql`:

| Таблиця | Було на діаграмі | Тепер |
|---|---|---|
| `clients`, `games`, `fines` | так | так, з `CHECK` як у `schema.sql` |
| `rentals` | так, без `CANCELLED` | так, `CHECK (ISSUED, OVERDUE, RETURNED, CANCELLED)` |
| `operations` (День 10) | ні | так, FK `rental_id`, 1 : N |
| `status_transitions` (День 11) | ні | так, пунктиром до `rentals.status` (перевірка тригером, без FK) |
| `settings` (День 14) | ні | так (`fine_tariff`) |

Вихідний файл: [diagrams/er-diagram.svg](diagrams/er-diagram.svg). Описи таблиць у [data-model.md](data-model.md) (розділ 7) уже відповідали коду, змінено лише зображення.

## 5. Use Case Diagram (доповнено)

Пункти головного меню → варіанти використання: 1 → UC-01, 2 → UC-02, 3 → UC-03 (+ UC-10, UC-11), 4 → UC-04 (+ UC-12), 5 → UC-05 (+ UC-13), 6 → UC-06, 7 → UC-07, 8 → UC-08, 9 → UC-09, **10 → UC-14 (новий)**. Тепер кожен пункт меню має варіант використання на діаграмі.

Примітка: UC-07 на діаграмі названо «Шукати, фільтрувати, сортувати ігри», а в програмі пошук з Дня 13 працює також для клієнтів і прокатів (FR-18 – FR-22). Це розширення того самого варіанту використання, окремий UC не потрібен.
