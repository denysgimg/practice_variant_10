# Результати автоматизованого тестування (День 18)

Проєкт: система управління прокатом настільних ігор (варіант 10).
Інструмент: модуль `unittest` стандартної бібліотеки Python (встановлювати нічого не потрібно).
Рівень виконання: **10–12** (тести класів, бізнес-логіки, помилкових операцій і SQLite).

## 1. Підсумок

| Показник | Значення |
|---|---|
| Дата запуску | 14.12.2026 |
| Середовище | Python 3.13, SQLite 3 (модуль `sqlite3`) |
| Команда | `python -m unittest discover -s tests -v` |
| Тестових файлів | 14 (`tests/test_*.py`) |
| Виконано тестів | **334** |
| Успішно (`ok`) | **334** |
| Невдалі (`FAIL`) | 0 |
| Помилки виконання (`ERROR`) | 0 |
| Пропущені (`skipped`) | 0 |
| Час виконання | 3,3–4,3 с |
| Підсумковий статус | **OK** |

Останні рядки виведення:

```
----------------------------------------------------------------------
Ran 334 tests in 3.852s

OK
```

## 2. Структура тестів

Тестовий код лежить окремо від програми, у папці `tests/` (з порожнім `__init__.py`). Кожен тестовий клас успадковує `unittest.TestCase`, назви методів починаються з `test_`. Бізнес-логіка (`services.py`, `models.py`) відокремлена від меню й `input()`, тому тестується без ручного введення. Меню (`main.py`) перевіряється підстановкою введення.

| Файл | Що перевіряє | Тестів |
|---|---|---|
| `test_models.py` | класи `Game`, `Client`, `Rental`, `Fine`: створення, методи, валідація | 13 |
| `test_services.py` | `RentalService`: видача, повернення, штраф, оплата, ліміти, стратегії | 12 |
| **`test_database.py`** | **SQLite: CRUD, обмеження бази, транзакції, збереження після перезапуску (новий, День 18)** | **18** |
| `test_add_view.py` | додавання й перегляд через меню | 20 |
| `test_business_process.py` | бізнес-процес видачі гри і бізнес-правила BR-01…BR-06 | 18 |
| `test_complete_process.py` | повернення, штраф, оплата, історія операцій | 24 |
| `test_design_pattern.py` | патерн Strategy: тарифи штрафу | 32 |
| `test_edit_delete.py` | редагування і видалення (CRUD через сервіс) | 30 |
| `test_integration.py` | наскрізні сценарії (День 15) | 9 |
| `test_menu.py` | головне меню | 6 |
| `test_search.py` | пошук, фільтрація, сортування | 53 |
| `test_states.py` | стани прокату й дозволені переходи | 34 |
| `test_test_cases.py` | 30 тест-кейсів з `docs/test-cases.md` (День 16) | 30 |
| `test_validation.py` | валідація введення, обробка помилок SQLite | 35 |
| **Разом** | | **334** |

## 3. Відповідність вимогам рівня 10–12

Вимога: щонайменше 8 тестів, з них ≥ 2 для класів, ≥ 2 для бізнес-логіки, ≥ 2 для помилок, ≥ 2 для SQLite. Нижче по 3 приклади на кожну групу (кожен тест перевіряє конкретний результат, а не просто «не впало»).

| Група | Тест | Що робить (Arrange → Act → Assert) | Результат |
|---|---|---|---|
| Класи | `test_models.GameTest.test_new_game_has_all_copies_available` | створити `Game` з 2 примірниками → `available_copies == 2`, `is_available()` = True | ok |
| Класи | `test_models.RentalTest.test_mark_overdue` | прокат до 23.11 → `mark_overdue(23.11)` = False, `mark_overdue(24.11)` = True, статус `OVERDUE` | ok |
| Класи | `test_models.FineTest.test_pay_once` | штраф → `pay()` → `is_paid` = True | ok |
| Бізнес-логіка | `test_services.ServiceTest.test_issue_game` | видати «Діксіт» на 3 дні від 20.11 → строк 23.11 (BR-02), вартість 150 грн (BR-03), вільних примірників 1 | ok |
| Бізнес-логіка | `test_services.ServiceTest.test_overdue_fine_and_debtor` | повернення на 2 дні пізніше → штраф 50 грн (2 × 50% × 50 грн), до оплати нова видача заборонена (BR-04) | ok |
| Бізнес-логіка | `test_services.ServiceTest.test_regular_client_gets_discount` | після 5 прокатів клієнт постійний → штраф за пільговим тарифом 25 грн | ok |
| Помилки | `test_services.ServiceTest.test_return_twice` | повторне повернення того самого прокату → `ValueError` (BR-10) | ok |
| Помилки | `test_services.ServiceTest.test_max_three_active` | четвертий активний прокат → `ValueError` (BR-05) | ok |
| Помилки | `test_models.GameTest.test_take_and_return_copy` | взяти примірник, якого немає, або повернути зайвий → `ValueError` | ok |
| SQLite | `test_database.TestDatabaseCrud.test_update_game` | додати гру → змінити назву й ціну → `get_game()` повертає нові значення | ok |
| SQLite | `test_database.TestDatabaseConstraints.test_rental_for_missing_client_rejected` | прокат для неіснуючого клієнта → `DataError` типу `foreign_key`, у таблиці 0 прокатів | ok |
| SQLite | `test_database.TestDatabaseFile.test_data_persistence` | записати гру, клієнта, прокат у тимчасовий файл → закрити → відкрити знову → усі дані на місці | ok |

Перевірка помилок через `assertRaises` перевіряє саме очікуваний тип винятку (`ValueError` або його підклас `DataError`). Після кожної відмови тест додатково перевіряє, що дані **не змінились** (кількість записів, кількість примірників).

## 4. Новий файл `tests/test_database.py` (18 тестів)

Тести SQLite за методичкою (п. 9): `setUp()` створює нову базу `Database(":memory:")` перед кожним тестом, `tearDown()` закриває з'єднання. Для перевірки збереження після перезапуску використовується тимчасовий файл у `tempfile.TemporaryDirectory()`, який видаляється після тесту.

| Клас | Тести |
|---|---|
| `TestDatabaseCrud` (9) | нова база має всі таблиці і порожня; `add_game` повертає ID > 0; `get_game`; `update_game`; `delete_game`; неіснуючий ID → `None`; клієнт за телефоном; видача/повернення примірника прямо в базі (`UPDATE … WHERE available_copies > 0`) |
| `TestDatabaseConstraints` (5) | `UNIQUE` (повторний телефон); `CHECK` (від'ємна ціна); `FOREIGN KEY` (прокат для неіснуючого клієнта); не можна видалити гру з прокатами; транзакція відкочує всі зміни після збою |
| `TestDatabaseFile` (2) | збереження гри, клієнта і прокату після повторного відкриття; триразове відкриття тієї самої бази не дублює й не губить дані, `check_integrity()` = `[]` |
| `TestMainDatabaseUntouched` (2) | шлях основної бази — `rental.db`; жоден тестовий файл не викликає `Database()` без шляху і `main.main()` без шляху, тобто не може відкрити основну базу |

Виведення `python -m unittest tests.test_database -v`:

```
test_delete_game_with_rentals_rejected ... ok
test_duplicate_phone_rejected ... ok
test_negative_price_rejected ... ok
test_rental_for_missing_client_rejected ... ok
test_transaction_rolls_back_all_changes ... ok
test_add_and_find_client_by_phone ... ok
test_add_game_returns_id ... ok
test_delete_game ... ok
test_get_game ... ok
test_get_nonexistent_game ... ok
test_new_database_has_all_tables ... ok
test_new_database_is_empty ... ok
test_take_and_return_copy_in_database ... ok
test_update_game ... ok
test_data_persistence ... ok
test_reopen_does_not_duplicate_or_lose_data ... ok
test_default_path_is_main_database ... ok
test_tests_never_open_default_database ... ok
----------------------------------------------------------------------
Ran 18 tests in 0.153s

OK
```

(Назви класів у дужках після кожного тесту скорочено.)

## 5. Тести не змінюють основні дані

Усі тести працюють лише з тестовими базами: `:memory:` (в оперативній пам'яті) або тимчасовим файлом у системній тимчасовій папці. Перевірка: у папці проєкту створено `rental.db` з демонстраційними даними, потім запущено всі тести.

| | До запуску тестів | Після запуску |
|---|---|---|
| Записів у `rental.db` | ігор 15, клієнтів 10, прокатів 14, штрафів 3, операцій 29 | ті самі |
| SHA-256 файлу | `54218ad4…48b991` | `54218ad4…48b991` (не змінився) |
| Час зміни файлу | 17:28:43 | 17:28:43 (не змінився) |
| Нові файли в папці проєкту | — | немає (ні `*.db`, ні `errors.log`) |

Крім того, це перевіряє автоматичний тест `TestMainDatabaseUntouched.test_tests_never_open_default_database`.

## 6. Повторний запуск

Тести незалежні (кожен створює свої дані в `setUp()`), тому порядок і кількість запусків не впливають на результат. Три запуски поспіль:

| Запуск | Результат |
|---|---|
| 1 | `Ran 334 tests in 4.286s` — `OK` |
| 2 | `Ran 334 tests in 3.608s` — `OK` |
| 3 | `Ran 334 tests in 3.349s` — `OK` |

## 7. Тести виявляють помилку в коді

Щоб переконатися, що тести перевіряють реальну поведінку, а не завжди «зелені», у копії проєкту навмисно внесено помилку (методичка, п. 11): у стандартному тарифі штрафу (`fine_strategies.py`, `StandardFineStrategy.calculate`) множення замінено на додавання.

```python
return round(days_overdue * price_per_day * self.RATE, 2)      # правильно
return round((days_overdue + price_per_day) * self.RATE, 2)    # навмисна помилка
```

Результат запуску всіх тестів:

```
FAIL: test_strategies (test_services.ServiceTest.test_strategies)
AssertionError: 31.0 != 60.0
FAIL: test_overdue_fine_and_debtor (test_services.ServiceTest.test_overdue_fine_and_debtor)
AssertionError: 26.0 != 50.0
FAIL: test_compare_fines (test_design_pattern.ContextTest.test_compare_fines)
FAIL: test_tc09_refuse_client_with_unpaid_fine (test_test_cases.NegativeTest...)
...
Ran 334 tests
FAILED (failures=17)
```

17 тестів у 7 файлах (сервіс, Strategy, бізнес-процес, повернення, інтеграція, пошук боржників, тест-кейси) показали `FAIL` з конкретною розбіжністю (наприклад, штраф за 2 дні гри за 60 грн мав бути 60.00, а вийшло 31.00). Після повернення правильного коду знову `Ran 334 tests … OK`. Основний код проєкту при цьому не змінювався: помилку вносили лише в тимчасову копію.

## 8. Висновки

- Автоматизовано перевірку класів, бізнес-правил, помилкових операцій, роботи з SQLite та меню: **334 тести, усі успішні**.
- Новий `tests/test_database.py` закриває вимоги рівня 10–12 щодо SQLite: CRUD, обмеження бази (`UNIQUE`, `CHECK`, `FOREIGN KEY`), відкат транзакції і збереження даних після повторного відкриття файла.
- Тести запускаються повторно з тим самим результатом і не змінюють основну базу `rental.db`.
- Навмисна помилка в розрахунку штрафу одразу дала 17 `FAIL`, тобто тести перевіряють реальні результати.
- Відомий дефект **BUG-01** (Ctrl+D / Ctrl+Z у полі введення, `docs/bug-reports.md`) залишається відкритим: він стосується консольного введення, а не бізнес-логіки, і в межах Дня 18 код програми не змінювався. **Оновлення День 19:** дефект виправлено, див. розділ 9. Успішні тести підтверджують перевірені сценарії, але не гарантують відсутності всіх дефектів.

## 9. Повторний запуск після виправлення дефектів (День 19)

| Показник | День 18 | День 19 |
|---|---|---|
| Тестових файлів | 14 | **15** (+ `tests/test_bugfixes.py`) |
| Тестів | 334 | **339** |
| `ok` / `FAIL` / `ERROR` / `skipped` | 334 / 0 / 0 / 0 | **339 / 0 / 0 / 0** |
| Час | 3,3–4,3 с | 2,5–2,7 с (той самий набір + 5 тестів; час залежить від комп'ютера) |
| Відкриті дефекти | BUG-01 | **немає** |

```
$ python -m unittest discover -s tests -v
...
test_ctrl_c_still_cancels (tests.test_bugfixes.Bug01CtrlDTest...) ... ok
test_ctrl_d_in_add_game_form_cancels (tests.test_bugfixes.Bug01CtrlDTest...) ... ok
test_ctrl_d_in_issue_field_cancels (tests.test_bugfixes.Bug01CtrlDTest...) ... ok
test_ctrl_d_in_submenu_returns_to_main_menu (tests.test_bugfixes.Bug01CtrlDTest...) ... ok
test_end_of_piped_input_finishes_cleanly (tests.test_bugfixes.Bug01CtrlDTest...) ... ok
...
----------------------------------------------------------------------
Ran 339 tests in 2.635s

OK
```

**Нові тести `tests/test_bugfixes.py` (регресійні тести BUG-01).** Ctrl+D імітується так, як його бачить Python: `input()` кидає `EOFError`. База — тимчасовий файл у `tempfile.TemporaryDirectory()`, `errors.log` теж перенаправлено в тимчасову папку.

| Тест | Що перевіряє |
|---|---|
| `test_ctrl_d_in_issue_field_cancels` | Ctrl+D у полі «ID гри:» → «Скасовано, нічого не збережено.», прокатів у базі 0, `errors.log` немає |
| `test_ctrl_d_in_add_game_form_cancels` | Ctrl+D у формі додавання гри → скасовано, гру не додано |
| `test_ctrl_d_in_submenu_returns_to_main_menu` | Ctrl+D у «Оберіть дію:» → повернення в головне меню без помилки |
| `test_end_of_piped_input_finishes_cleanly` | кінець введення з конвеєра (`printf "3\n1\n" \| python main.py`) → скасування і `Роботу завершено` |
| `test_ctrl_c_still_cancels` | контроль: Ctrl+C працює як раніше |

**Тест ловить дефект:** ті самі тести на старому `main.py` (День 18) → `Ran 5 tests … FAILED (failures=4)`; на виправленому → `OK`.

Раніше невдалих автотестів не було (у День 18 усі 334 `ok`), тому повторно виконано весь набір: усі тести, зокрема 30 тест-кейсів (`test_test_cases.py`) та інтеграційні сценарії, пройдено після виправлення.
