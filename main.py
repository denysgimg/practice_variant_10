"""Точка входу: консольне меню системи прокату настільних ігор.

День 7: працюють додавання і перегляд об'єктів.
  1. Каталог ігор: перегляд списку, додавання гри, гра за ID.
  2. Клієнти: перегляд списку, реєстрація клієнта, клієнт за ID.
  3. Видати гру: новий прокат (INSERT у rentals, зміна games).
  8. Прокати: усі прокати, прокат за ID, історія клієнта (SELECT з JOIN).
День 8: редагування і видалення (повний CRUD).
  1. Каталог ігор: 4 редагувати гру, 5 видалити / списати гру.
  2. Клієнти: 4 редагувати клієнта, 5 видалити клієнта.
  8. Прокати: 4 змінити строк прокату, 5 анулювати помилкову видачу.
  Спочатку пошук за ID, при редагуванні Enter залишає старе значення,
  видалення лише після підтвердження «так».
День 9: основний бізнес-процес «Видати гру» (пункт 3) за сценарієм UC-03:
  клієнт (перевірка права на прокат) -> гра (наявність, BR-06) -> строк ->
  розрахунок і підтвердження «так/ні» -> збереження в одній транзакції ->
  результат, перечитаний з бази (залишок примірників, ліміт клієнта).
День 10: завершення бізнес-процесу і контроль результатів.
  4. Повернути гру: прокат -> дата -> план (прострочення, штраф) ->
     підтвердження -> транзакція -> результат з бази. Повторне повернення
     відхиляється з поясненням.
  6. Сплатити штраф: список несплачених -> ID -> підтвердження.
  8. Прокати: 5 скасувати прокат (BR-20, статус «Скасовано» замість
     видалення), 6 історія операцій (таблиця operations).
День 11: стани прокату (скінченний автомат, docs/states.md).
  8. Прокати: 7 стан прокату: поточний стан, дозволені й заборонені
     переходи з причиною, історія змін стану. Можна спробувати перевести
     прокат в інший стан: заборонений перехід відхиляється, дозволений
     виконується звичайною операцією (повернення або скасування).
День 12: валідація введених даних і обробка помилок (docs/validation.md).
  Кожне поле перевіряється одразу після введення (тип, порожнє значення,
  діапазон, формат), при помилці програма пояснює її і питає це поле
  ще раз, решта форми не втрачається. ID від 1 до 999 999 999, числа
  тільки цифрами (без «1e3», «nan», «1_000»), ціна до 10000 грн з
  2 знаками після коми, дата лише РРРР-ММ-ДД, телефон приводиться до
  +380XXXXXXXXX і перевіряється на унікальність ще до збереження.
  run_action: будь-яка помилка в пункті меню (ValueError, помилка
  SQLite, непередбачена помилка) показується повідомленням, дія
  переривається без змін у базі, програма продовжує роботу.
  Непередбачені помилки записуються у файл errors.log.
Дані зберігаються в SQLite (rental.db) і залишаються після перезапуску.
День 13: пошук, фільтрація і сортування (docs/search-check.md).
  7. Пошук, фільтрація і сортування: ігри (назва або жанр, жанр, гравці,
     ціна, вік, стан), клієнти (ПІБ, телефон, email, активні, боржники),
     прокати (гра або клієнт, стан, дати видачі) і швидкий пошук по всіх
     даних. Enter пропускає умову. Регістр не враховується (і для
     кирилиці), сортування за вибраним полем за зростанням або спаданням.
     Усе виконується SQL-запитами (database.find_*). Якщо збігів немає,
     програма так і пише і підказує змінити умови.
  Запуск з іншою базою: python main.py demo.db (демо-дані: demo_data.py).
День 14: патерн Strategy, тарифи штрафу (docs/design-pattern.md).
  10. Тарифи штрафів: перелік тарифів (стратегій) з формулою і прикладом,
      зміна основного тарифу (зберігається в базі, діє для наступних
      повернень), калькулятор «скільки за кожним тарифом» і штраф за
      конкретним прокатом на сьогодні з тарифом, який вибере програма.
  4. Повернути гру: у плані видно тариф, за яким рахується штраф.
День 15: рефакторинг та інтеграційна перевірка (docs/integration-check.md).
  * Меню працює тільки через RentalService: жодного service.db (було 32
    звернення напряму до бази в обхід бізнес-логіки).
  * Повтор «ID -> пошук -> "не знайдено"» (9 разів) замінено функціями
    ask_game, ask_client, ask_rental_row; відмову посеред дії тепер
    передає виняток ActionStopped замість «повернути рядок і перевірити
    isinstance(..., str)».
  * Розрахунки боргу й активних прокатів перенесено в сервіс.
  * Пункти 5 «Прострочені прокати» і 9 «Статистика», які були
    заглушками, реалізовано (усі 10 пунктів меню працюють).
Будь-яке введення можна скасувати: «-» і Enter (або Ctrl+C).
"""

import functools
import re
import sys
import traceback
from datetime import date, datetime

from database import (CLIENT_SORTS, CLIENT_STATES, GAME_SORTS, GAME_STATES,
                      RENTAL_SORTS, Database, DataError)
from models import (GENRE_MAX_LEN, MAX_PLAYERS_LIMIT, PRICE_MAX, Client, Game,
                    RentalStatus,
                    check_email, check_phone, check_price, check_text,
                    normalize_phone)
from fine_strategies import EXAMPLE_DAYS, EXAMPLE_PRICE
from services import (ACTIVE, CANCEL_PERIOD_DAYS, MAX_ACTIVE_RENTALS, MAX_DAYS,
                      MAX_PLAYER_AGE, MIN_DAYS, RentalService)


APP_NAME = "Система управління прокатом настільних ігор"
VARIANT = 10
EXIT_CHOICE = "0"
EMPTY_GAMES = "Список ігор порожній. Додайте гру (Каталог ігор → 2)."
EMPTY_CLIENTS = "Список клієнтів порожній. Зареєструйте клієнта (Клієнти → 2)."
EMPTY_RENTALS = "Список прокатів порожній. Видайте гру (головне меню → 3)."
CANCEL = "-"
CANCEL_HINT = f"(щоб скасувати, введіть {CANCEL} і Enter)"
CANCELLED = "Скасовано, нічого не збережено."
KEEP_HINT = "(Enter: залишити як є, «-»: скасувати)"
YES = ("так", "т", "yes", "y")
NO = ("ні", "н", "no", "n")
NOT_CONFIRMED = "Видалення не підтверджено, дані не змінено."
NOTHING_CHANGED = "Нічого не змінено."
ISSUE_NOT_CONFIRMED = "Видачу не підтверджено, прокат не оформлено."
RETURN_NOT_CONFIRMED = "Повернення не підтверджено, дані не змінено."
NO_ACTIVE_RENTALS = "Немає виданих ігор, повертати нічого."
NO_UNPAID_FINES = "Несплачених штрафів немає."
EMPTY_OPERATIONS = "Історія операцій порожня."
STATE_NOT_CHANGED = "Стан не змінено."
STATES = list(RentalStatus)  # номер у меню вибору стану: 1..4
MAX_ID = 999_999_999  # День 12: ID більші за це не шукаємо (SQLite INTEGER)
ERROR_LOG = "errors.log"
INT_PATTERN = re.compile(r"-?[0-9]+")  # лише цифри ASCII (без «1_000», «٣»)
PRICE_PATTERN = re.compile(r"-?[0-9]+(\.[0-9]{1,2})?")  # 50, 50.5, 50.55
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # РРРР-ММ-ДД
DB_ERROR_TAIL = "Дію скасовано, дані не змінено."


class Cancelled(Exception):
    """Користувач скасував введення (ввів «-» або натиснув Ctrl+C)."""


class ActionStopped(Exception):
    """День 15: дію зупинено з поясненням (немає такого ID, відмова за правилом).

    Текст винятку показується користувачеві як результат дії. Замінює
    старий прийом «функція повертає або об'єкт, або рядок-відмову».
    """


def stops_with_message(action):
    """Декоратор дії меню: ActionStopped -> текст результату (дані не змінено)."""
    @functools.wraps(action)
    def wrapper(*args, **kwargs):
        try:
            return action(*args, **kwargs)
        except ActionStopped as stop:
            return str(stop)
    return wrapper


# ---------- введення з клавіатури ----------

def read(prompt):
    """input() з можливістю скасування: «-», Ctrl+C або Ctrl+D -> Cancelled.

    День 19, BUG-01: Ctrl+D (Windows: Ctrl+Z, Enter) дає EOFError; раніше його
    ловив загальний обробник як «Непередбачену помилку». Тепер це таке саме
    скасування, як «-» і Ctrl+C (вимога V-16).
    """
    try:
        text = input(prompt).strip()
    except (KeyboardInterrupt, EOFError):
        print()
        raise Cancelled from None
    if text == CANCEL:
        raise Cancelled
    return text


def ask_text(prompt, required=True, default=None, check=None, normalize=None):
    """Рядок без зайвих пробілів. Обов'язкове поле питає, поки не введуть.

    default: значення, яке повертається на порожній Enter (для редагування).
    normalize: перетворення введеного (наприклад, телефону) перед перевіркою.
    check: функція перевірки, яка кидає ValueError; тоді поле питається
    ще раз з поясненням помилки (День 12).
    """
    while True:
        value = " ".join(read(prompt).split())  # кілька пробілів -> один
        if not value and default is not None:
            return default
        if not value:
            if not required:
                return value
            print("  Помилка: поле не може бути порожнім.")
            continue
        if normalize is not None:
            value = normalize(value)
        if check is not None:
            try:
                check(value)
            except ValueError as error:
                print(f"  Помилка: {reason(error)}. Спробуйте ще раз.")
                continue
        return value


def ask_int(prompt, low=None, high=None, default=None, optional=False):
    """Ціле число в межах [low, high]. При помилці питає ще раз.

    default: значення на порожній Enter (якщо воно в межах).
    optional: порожній Enter повертає None (умова пошуку не потрібна, День 13).
    Приймаються лише цифри (і мінус): «2.5», «1e3», «1_000», «два» відхиляються.
    """
    while True:
        text = read(prompt)
        if not text and default is not None:
            text = str(default)
        if not text and optional:
            return None
        if not text:
            print("  Помилка: нічого не введено, потрібне ціле число.")
            continue
        if not INT_PATTERN.fullmatch(text):
            print(f"  Помилка: «{text}» не є цілим числом.")
            continue
        if len(text) > 12:  # інакше OverflowError у SQLite
            print(f"  Помилка: число {text[:12]}… занадто велике.")
            continue
        value = int(text)
        if low is not None and value < low:
            print(f"  Помилка: число має бути не менше {low}.")
            continue
        if high is not None and value > high:
            print(f"  Помилка: число має бути не більше {high}.")
            continue
        return value


def ask_id(prompt):
    """ID запису: ціле число від 1 до MAX_ID (День 12)."""
    return ask_int(prompt, 1, MAX_ID)


def ask_price(prompt, default=None, optional=False):
    """Ціна: число > 0, до PRICE_MAX, до 2 знаків після коми (50,5 або 50.5).

    «nan», «inf», «1e3», від'ємні і дуже великі числа відхиляються.
    default: на порожній Enter.
    """
    while True:
        text = read(prompt).replace(",", ".")
        if not text and default is not None:
            return default
        if not text and optional:
            return None
        if not PRICE_PATTERN.fullmatch(text):
            print(f"  Помилка: «{text}» не є ціною. Приклад: 50 або 49.99.")
            continue
        value = float(text)
        if value <= 0:
            print("  Помилка: ціна має бути більшою за 0.")
            continue
        try:
            check_price(value)  # > 0 і не більше PRICE_MAX
        except ValueError as error:
            print(f"  Помилка: {reason(error)}.")
            continue
        return round(value, 2)


def ask_yes_no(question):
    """Підтвердження: «так» -> True, «ні» -> False, інше питає ще раз."""
    while True:
        answer = read(f"{question} (так/ні): ").casefold()
        if answer in YES:
            return True
        if answer in NO:
            return False
        print("  Помилка: введіть «так» або «ні».")


def ask_date(prompt, low=None, high=None, default=None, optional=False):
    """Дата РРРР-ММ-ДД у межах [low, high] (BR-19). Enter: default."""
    while True:
        text = read(prompt)
        if not text and default is not None:
            return default
        if not text and optional:
            return None
        try:
            if not DATE_PATTERN.fullmatch(text):  # «20261210», «10.12.2026»
                raise ValueError
            value = date.fromisoformat(text)  # «2026-02-30» теж ValueError
        except ValueError:
            print(f"  Помилка: «{text}» не є датою. Формат дати: РРРР-ММ-ДД.")
            continue
        if low is not None and value < low:
            print(f"  Помилка: дата не може бути раніше {low.isoformat()}.")
            continue
        if high is not None and value > high:
            print(f"  Помилка: дата не може бути пізніше {high.isoformat()}.")
            continue
        return value


def print_list(title, items, empty_message):
    """Текст списку об'єктів або повідомлення, що список порожній."""
    if not items:
        return empty_message
    lines = [f"{title} (усього: {len(items)}):"]
    lines += [f"  {item}" for item in items]
    return "\n".join(lines)


def reason(error):
    """Текст помилки без крапки в кінці (далі в повідомленні йде своя крапка)."""
    return str(error).rstrip(".")


def log_error(error):
    """Непередбачена помилка: повний traceback у файл errors.log (День 12)."""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as log:
            log.write(f"--- {datetime.now().isoformat(timespec='seconds')} ---\n")
            log.write("".join(traceback.format_exception(error)))
    except OSError:
        pass  # журнал не записався: не причина зупиняти програму


def run_action(action):
    """Виконує дію меню і повертає текст результату. Програма не падає (День 12).

    Cancelled: користувач скасував введення.
    DataError: помилка SQLite (заблоковано, пошкоджено, обмеження таблиці).
    ValueError: порушено правило, яке не перехопила сама дія.
    Інша помилка: повідомлення + запис у errors.log.
    У всіх випадках транзакція вже відкочена (Database.transaction),
    тому дані в базі не змінюються.
    """
    try:
        return action()
    except Cancelled:
        return CANCELLED
    except ActionStopped as stop:
        return str(stop)
    except DataError as error:
        return f"Помилка бази даних: {reason(error)}. {DB_ERROR_TAIL}"
    except ValueError as error:
        return f"Помилка: {reason(error)}. {DB_ERROR_TAIL}"
    except Exception as error:  # noqa: BLE001 - остання лінія захисту
        log_error(error)
        return (f"Непередбачена помилка ({type(error).__name__}): {reason(error)}. "
                f"{DB_ERROR_TAIL} Програма продовжує роботу, подробиці в {ERROR_LOG}.")


def run_submenu(title, items):
    """Підменю: номер -> (назва, функція). Назад у головне меню: «0» або Ctrl+D (День 19)."""
    first = True
    while True:
        if not first:  # перший раз заголовок уже надрукувало головне меню
            print(f"\n--- {title} ---")
        first = False
        for key, (name, _) in items.items():
            print(f"  {key}. {name}")
        print(f"  {EXIT_CHOICE}. Назад")
        try:
            choice = input("Оберіть дію: ").strip()
        except EOFError:  # День 19, BUG-01: Ctrl+D / Ctrl+Z -> назад у головне меню
            print()
            return None
        if choice == EXIT_CHOICE:
            return None
        if choice in items:
            print(run_action(items[choice][1]))
        elif not choice:
            print(f"Помилка: нічого не введено. Введіть число від 0 до {len(items)}.")
        else:
            print(f"Помилка: дії «{choice}» немає. Введіть число від 0 до {len(items)}.")


# ---------- перевірки полів (День 12, правила з models.py) ----------

def check_title(value):
    check_text(value, "Назва гри")


def check_genre(value):
    check_text(value, "Жанр", max_len=GENRE_MAX_LEN)


def check_full_name(value):
    check_text(value, "ПІБ")
    if any(ch.isdigit() for ch in value):
        raise ValueError("ПІБ: не може містити цифри")


def phone_checker(service, client_id=None):
    """Перевірка телефону: формат (BR-17) і унікальність ще до збереження."""
    def check(value):
        check_phone(value)
        other = service.find_client_by_phone(value)
        if other is not None and other.id != client_id:
            raise ValueError(f"телефон {value} уже має клієнт [{other.id}] "
                             f"{other.full_name}")
    return check


# ---------- пошук об'єкта за ID (День 15: один помічник замість 9 повторів) ----------

def ask_existing(prompt, find, not_found):
    """Питає ID і повертає об'єкт find(ID). Немає такого: ActionStopped."""
    object_id = ask_id(prompt)
    found = find(object_id)
    if not found:  # None або порожній список
        raise ActionStopped(not_found.format(id=object_id))
    return found


def ask_game(service, prompt="ID гри: "):
    return ask_existing(prompt, service.get_game, "Гру з ID {id} не знайдено.")


def ask_client(service, prompt="ID клієнта: "):
    return ask_existing(prompt, service.get_client, "Клієнта з ID {id} не знайдено.")


def ask_rental_row(service, prompt="ID прокату: ", show=True):
    """(Rental, назва гри, ПІБ клієнта). show: одразу надрукувати прокат."""
    rows = ask_existing(prompt, lambda rental_id: service.rental_rows(rental_id=rental_id),
                        "Прокат з ID {id} не знайдено.")
    if show:
        print("Прокат:\n  " + format_rental(*rows[0]))
    return rows[0]


def cancel_question(rental):
    """Одне питання підтвердження скасування (було двічі однаковим текстом)."""
    return (f"Скасувати прокат (помилкова видача), повернути гру на "
            f"полицю і {rental.cost:.2f} грн клієнту?")


def print_active_rentals(service, today):
    """Список виданих ігор перед вибором прокату (повернення, штраф на сьогодні)."""
    rows = service.active_rental_rows(today)
    if not rows:
        raise ActionStopped(NO_ACTIVE_RENTALS)
    print(print_list("Видані ігри", [format_rental(*row) for row in rows],
                     NO_ACTIVE_RENTALS))
    print(CANCEL_HINT)


# ---------- ігри ----------

def list_games(service):
    return print_list("Каталог ігор", service.list_games(), EMPTY_GAMES)


def add_game(service):
    print(f"Нова гра (поля з * обов'язкові) {CANCEL_HINT}:")
    title = ask_text("  * Назва (2–100 символів): ", check=check_title)
    genre = ask_text(f"  * Жанр (2–{GENRE_MAX_LEN} символів): ", check=check_genre)
    min_players = ask_int("  * Мінімум гравців (1–20): ", 1, 20)
    max_players = ask_int(f"  * Максимум гравців ({min_players}–20): ", min_players, 20)
    age_limit = ask_int("  * Вік від (0–18): ", 0, 18)
    price = ask_price(f"  * Ціна за день, грн (до {PRICE_MAX:.0f}): ")
    copies = ask_int("  * Кількість примірників (1–50): ", 1, 50)
    game = Game(title, genre, min_players, max_players, age_limit, price, copies)
    try:
        service.add_game(game)  # validate() + INSERT INTO games
    except ValueError as error:
        return f"Помилка: {reason(error)}. Гру не збережено."
    return f"Гру додано, ID = {game.id}:\n  {game}"


@stops_with_message
def show_game(service):
    return f"Гра:\n  {ask_game(service)}"


@stops_with_message
def edit_game(service):
    game = ask_game(service, "ID гри для редагування: ")  # спочатку знаходимо об'єкт
    game_id = game.id
    rented = game.rented_copies()
    print(f"Гра:\n  {game}")
    print(f"Нові значення {KEEP_HINT}:")
    title = ask_text(f"  Назва [{game.title}]: ", default=game.title,
                     check=check_title)
    genre = ask_text(f"  Жанр [{game.genre}]: ", default=game.genre,
                     check=check_genre)
    min_players = ask_int(f"  Мінімум гравців (1–20) [{game.min_players}]: ", 1, 20,
                          default=game.min_players)
    max_players = ask_int(f"  Максимум гравців ({min_players}–20) [{game.max_players}]: ",
                          min_players, 20, default=max(game.max_players, min_players))
    age_limit = ask_int(f"  Вік від (0–18) [{game.age_limit}]: ", 0, 18,
                        default=game.age_limit)
    price = ask_price(f"  Ціна за день, грн [{game.price_per_day:.2f}]: ",
                      default=game.price_per_day)
    low = max(1, rented)  # BR-13: не менше, ніж зараз видано
    copies = ask_int(f"  Кількість примірників ({low}–50, видано зараз {rented}) "
                     f"[{game.total_copies}]: ", low, 50, default=game.total_copies)
    new = (title, genre, min_players, max_players, age_limit, price, copies)
    old = (game.title, game.genre, game.min_players, game.max_players,
           game.age_limit, game.price_per_day, game.total_copies)
    if new == old:
        return NOTHING_CHANGED
    try:
        updated = service.update_game(game_id, *new)  # validate() + UPDATE games
    except ValueError as error:
        return f"Помилка: {reason(error)}. Зміни не збережено."
    return f"Зміни збережено.\n  Було:  {game}\n  Стало: {updated}"


@stops_with_message
def delete_game(service):
    game = ask_game(service, "ID гри для видалення: ")
    game_id = game.id
    print(f"Гра:\n  {game}")
    try:
        action = service.game_delete_check(game_id)  # BR-12
    except ValueError as error:
        return f"Помилка: {reason(error)} (видано {game.rented_copies()} прим.)."
    if action == "delete":
        if not ask_yes_no(f"Видалити гру «{game.title}» назавжди?"):
            return NOT_CONFIRMED
        service.delete_game(game_id)  # DELETE FROM games
        return f"Гру «{game.title}» (ID {game_id}) видалено."
    if not game.is_active:
        return (f"Гру «{game.title}» уже списано. Видалити не можна: "
                f"у неї є історія прокатів.")
    count = service.count_game_rentals(game_id)
    print(f"Гру видавали {count} раз(и), тому повністю видалити її не можна "
          f"(історія прокатів має зберегтися, BR-12).")
    if not ask_yes_no(f"Списати гру «{game.title}» (більше не видаватиметься)?"):
        return NOT_CONFIRMED
    service.deactivate_game(game_id)  # UPDATE games SET is_active = 0
    return f"Гру списано:\n  {service.get_game(game_id)}"


def games_menu(service):
    return run_submenu("Каталог ігор", {
        "1": ("Переглянути всі ігри", lambda: list_games(service)),
        "2": ("Додати гру", lambda: add_game(service)),
        "3": ("Знайти гру за ID", lambda: show_game(service)),
        "4": ("Редагувати гру", lambda: edit_game(service)),
        "5": ("Видалити або списати гру", lambda: delete_game(service)),
    })


# ---------- клієнти ----------

def list_clients(service):
    return print_list("Клієнти", service.list_clients(), EMPTY_CLIENTS)


def add_client(service):
    print(f"Новий клієнт (поля з * обов'язкові) {CANCEL_HINT}:")
    full_name = ask_text("  * ПІБ (2–100 символів): ", check=check_full_name)
    phone = ask_text("  * Телефон (+380XXXXXXXXX або 0XXXXXXXXX): ",
                     normalize=normalize_phone, check=phone_checker(service))
    email = ask_text("    Email (Enter, щоб пропустити): ", required=False,
                     check=check_email)
    client = Client(full_name, phone, email or None)
    try:
        service.register_client(client)  # validate() + INSERT INTO clients
    except ValueError as error:
        return f"Помилка: {reason(error)}. Клієнта не збережено."
    return f"Клієнта зареєстровано, ID = {client.id}:\n  {client}"


@stops_with_message
def show_client(service):
    summary = service.client_summary(ask_client(service).id)
    text = (f"Клієнт:\n  {summary.client}\n"
            f"  прокатів усього: {summary.rentals_count}, "
            f"зараз на руках: {summary.active_count}")
    if summary.unpaid_total:
        text += f", несплачені штрафи: {summary.unpaid_total:.2f} грн"
    return text


@stops_with_message
def edit_client(service):
    client = ask_client(service, "ID клієнта для редагування: ")
    client_id = client.id
    print(f"Клієнт:\n  {client}")
    print(f"Нові значення {KEEP_HINT}:")
    full_name = ask_text(f"  ПІБ [{client.full_name}]: ", default=client.full_name,
                         check=check_full_name)
    phone = ask_text(f"  Телефон [{client.phone}]: ", default=client.phone,
                     normalize=normalize_phone,
                     check=phone_checker(service, client_id))
    email = ask_text(f"  Email [{client.email or '—'}] (0: прибрати email): ",
                     required=False, default=client.email or "",
                     check=lambda v: v == "0" or check_email(v))
    email = None if email in ("", "0") else email
    if (full_name, phone, email) == (client.full_name, client.phone, client.email):
        return NOTHING_CHANGED
    try:
        updated = service.update_client(client_id, full_name, phone, email)
    except ValueError as error:
        return f"Помилка: {reason(error)}. Зміни не збережено."
    return f"Зміни збережено.\n  Було:  {client}\n  Стало: {updated}"


@stops_with_message
def delete_client(service):
    client = ask_client(service, "ID клієнта для видалення: ")
    client_id = client.id
    print(f"Клієнт:\n  {client}")
    try:
        history = service.client_delete_check(client_id)  # BR-11
    except ValueError as error:
        return f"Помилка: {reason(error)}."
    if history:
        print(f"Разом з клієнтом буде видалено його історію: "
              f"{history} завершен. прокат(и) і сплачені штрафи.")
    if not ask_yes_no(f"Видалити клієнта «{client.full_name}»?"):
        return NOT_CONFIRMED
    rentals, fines = service.delete_client(client_id)  # DELETE fines, rentals, clients
    return (f"Клієнта «{client.full_name}» (ID {client_id}) видалено "
            f"(прокатів: {rentals}, штрафів: {fines}).")


def clients_menu(service):
    return run_submenu("Клієнти", {
        "1": ("Переглянути всіх клієнтів", lambda: list_clients(service)),
        "2": ("Зареєструвати клієнта", lambda: add_client(service)),
        "3": ("Знайти клієнта за ID", lambda: show_client(service)),
        "4": ("Редагувати клієнта", lambda: edit_client(service)),
        "5": ("Видалити клієнта", lambda: delete_client(service)),
    })


# ---------- прокати ----------

def format_rental(rental, game_title, client_name):
    """Рядок прокату з назвою гри і ПІБ клієнта замість їхніх ID."""
    returned = rental.return_date.isoformat() if rental.return_date else "—"
    return (f"[{rental.id}] «{game_title}» → {client_name}: "
            f"{rental.issue_date.isoformat()} … {rental.due_date.isoformat()}, "
            f"повернено: {returned}, {rental.cost:.2f} грн, {rental.status}")


def ask_client_for_issue(service):
    """Крок 1 видачі: ID клієнта. Немає такого ID: питає ще раз (альт. потік 3а).

    Повертає (Client, активних прокатів). Відмова (3б, 3в): ActionStopped.
    """
    while True:
        client_id = ask_id("ID клієнта: ")
        if service.get_client(client_id) is None:
            print(f"  Помилка: клієнта з ID {client_id} не знайдено. Спробуйте ще раз.")
            continue
        try:
            return service.check_client_for_issue(client_id)  # BR-04, BR-05
        except ValueError as error:
            raise ActionStopped(f"{reason(error)}. Прокат не оформлено.") from None


def ask_game_for_issue(service, client_id):
    """Крок 2 видачі: ID гри. Гру не можна видати: причина і питає ще раз (5а, 5б)."""
    while True:
        game_id = ask_id("ID гри: ")
        try:
            return service.check_game_for_issue(client_id, game_id)  # BR-01, BR-06
        except ValueError as error:
            print(f"  Помилка: {reason(error)}. Оберіть іншу гру або «-» для скасування.")


def format_issue_plan(plan):
    """Що буде оформлено (показується перед підтвердженням)."""
    game = plan.game
    return "\n".join([
        "Перевірка пройдена, буде оформлено прокат:",
        f"  Клієнт:  {plan.client.full_name} "
        f"(активних прокатів зараз: {plan.active_count} з {MAX_ACTIVE_RENTALS})",
        f"  Гра:     «{game.title}», {game.price_per_day:.2f} грн/день, "
        f"вільно {game.available_copies}/{game.total_copies}",
        f"  Строк:   {plan.days} дн., з {plan.issue_date.isoformat()} "
        f"до {plan.due_date.isoformat()}",
        f"  До сплати: {game.price_per_day:.2f} × {plan.days} = {plan.cost:.2f} грн",
    ])


def format_issue_result(result):
    """Результат видачі: дані, перечитані з бази після збереження."""
    rental, game = result.rental, result.game
    return "\n".join([
        f"Гру видано, ID прокату = {rental.id}:",
        "  " + format_rental(rental, result.game_title, result.client_name),
        f"  Гра «{game.title}»: вільно {game.available_copies}/{game.total_copies}",
        f"  У клієнта активних прокатів: {result.active_count} з {MAX_ACTIVE_RENTALS}",
        f"  Повернути до {rental.due_date.isoformat()}, "
        f"до сплати {rental.cost:.2f} грн.",
    ])


@stops_with_message
def issue_game(service):
    """UC-03 «Видати гру»: основний бізнес-процес (docs/business-process.md)."""
    clients = service.list_clients()
    games = service.list_games(only_available=True)
    if not clients:
        return EMPTY_CLIENTS
    if not games:
        return "Немає ігор, доступних для видачі. Додайте гру (Каталог ігор → 2)."
    print(print_list("Доступні ігри", games, EMPTY_GAMES))
    print(print_list("Клієнти", clients, EMPTY_CLIENTS))
    print(CANCEL_HINT)

    client, active_count = ask_client_for_issue(service)  # відмова: ActionStopped
    print(f"  Клієнт: {client.full_name}, активних прокатів: "
          f"{active_count} з {MAX_ACTIVE_RENTALS}. Можна видавати.")
    game = ask_game_for_issue(service, client.id)
    days = ask_int(f"На скільки днів ({MIN_DAYS}–{MAX_DAYS}): ", MIN_DAYS, MAX_DAYS)
    try:
        plan = service.prepare_issue(client.id, game.id, days)  # база не змінюється
    except ValueError as error:
        return f"Помилка: {reason(error)}. Прокат не оформлено."
    print(format_issue_plan(plan))
    if not ask_yes_no("Підтвердити видачу?"):
        return ISSUE_NOT_CONFIRMED
    try:
        rental = service.issue_game(client.id, game.id, days)  # UPDATE games + INSERT rentals
    except ValueError as error:
        return f"Помилка: {reason(error)}. Прокат не оформлено, дані не змінено."
    return format_issue_result(service.issue_summary(rental.id))


def list_rentals(service):
    lines = [format_rental(*row) for row in service.rental_rows()]
    return print_list("Прокати", lines, EMPTY_RENTALS)


@stops_with_message
def show_rental(service):
    return "Прокат:\n  " + format_rental(*ask_rental_row(service, show=False))


@stops_with_message
def client_history(service):
    client = ask_client(service)
    lines = [format_rental(*row) for row in service.rental_rows(client_id=client.id)]
    return print_list(f"Історія клієнта «{client.full_name}»", lines,
                      f"У клієнта «{client.full_name}» ще немає прокатів.")


@stops_with_message
def change_rental_days(service):
    rental = ask_rental_row(service, "ID прокату для зміни строку: ")[0]
    rental_id = rental.id
    days = (rental.due_date - rental.issue_date).days
    new_days = ask_int(f"Новий строк від дати видачі, днів ({MIN_DAYS}–{MAX_DAYS}) "
                       f"[{days}]: ", MIN_DAYS, MAX_DAYS, default=days)
    if new_days == days:
        return NOTHING_CHANGED
    try:
        service.change_rental_days(rental_id, new_days)  # UPDATE rentals
    except ValueError as error:
        return f"Помилка: {reason(error)}. Зміни не збережено."
    return "Строк змінено:\n  " + format_rental(
        *service.rental_rows(rental_id=rental_id)[0])


@stops_with_message
def cancel_rental(service):
    """Скасування помилкової видачі за правилом BR-20 (День 10)."""
    print(f"Скасувати можна тільки прокат «{RentalStatus.ISSUED}» у день видачі "
          f"або протягом {CANCEL_PERIOD_DAYS} дня після неї.")
    rental, game_title, _ = ask_rental_row(service, "ID прокату для скасування: ")
    rental_id = rental.id
    try:
        service.check_rental_for_cancel(rental_id)  # BR-20, BR-10
    except ValueError as error:
        return f"Помилка: {reason(error)}. Дані не змінено."
    if not ask_yes_no(cancel_question(rental)):
        return "Скасування не підтверджено, дані не змінено."
    try:
        game = service.cancel_rental(rental_id)  # UPDATE rentals, games + INSERT operations
    except ValueError as error:
        return f"Помилка: {reason(error)}. Дані не змінено."
    return (f"Прокат {rental_id} скасовано, «{game_title}»: "
            f"вільно {game.available_copies}/{game.total_copies}. "
            f"Повернути клієнту {rental.cost:.2f} грн.\n"
            f"  Запис прокату збережено зі статусом «{RentalStatus.CANCELLED}» "
            f"(Прокати → 6: історія операцій).")


# ---------- повернення гри: завершення бізнес-процесу (День 10) ----------

def ask_rental_for_return(service):
    """Крок 1 повернення: ID прокату. Немає такого ID: питає ще раз.

    Повертає Rental. Прокат уже завершено (BR-10): ActionStopped.
    """
    while True:
        rental_id = ask_id("ID прокату: ")
        if service.get_rental(rental_id) is None:
            print(f"  Помилка: прокат з ID {rental_id} не знайдено. Спробуйте ще раз.")
            continue
        try:
            return service.check_rental_for_return(rental_id)
        except ValueError as error:
            raise ActionStopped(
                f"Помилка: {reason(error)}. {RETURN_NOT_CONFIRMED}") from None


def format_return_plan(plan):
    """Що буде оформлено при поверненні (показується перед підтвердженням)."""
    rental, game = plan.rental, plan.game
    lines = [
        "Перевірка пройдена, буде оформлено повернення:",
        f"  Прокат:  #{rental.id}, статус «{rental.status}»",
        f"  Клієнт:  {plan.client.full_name}",
        f"  Гра:     «{game.title}», вільно {game.available_copies}/{game.total_copies}",
        f"  Видано {rental.issue_date.isoformat()}, повернути до "
        f"{rental.due_date.isoformat()}, повертає {plan.return_date.isoformat()}",
    ]
    if plan.days_overdue:
        lines.append(f"  Прострочено {plan.days_overdue} дн. Тариф: {plan.tariff}.")
        if plan.fine_amount:
            lines.append(f"  Штраф: {plan.days_overdue} дн. = {plan.fine_amount:.2f} грн")
        else:
            lines.append("  За цим тарифом штраф не нараховується (0.00 грн).")
    else:
        lines.append("  Повернено вчасно, штрафу немає.")
    return "\n".join(lines)


def format_return_result(result):
    """Результат повернення: дані, перечитані з бази після збереження."""
    rental, game, fine = result.rental, result.game, result.fine
    lines = [
        f"Гру повернено, прокат {rental.id} закрито:",
        "  " + format_rental(rental, result.game_title, result.client_name),
        f"  Гра «{game.title}»: вільно {game.available_copies}/{game.total_copies}",
    ]
    if fine:
        lines.append(f"  Нараховано штраф {fine}. Сплатити: головне меню → 6.")
    else:
        lines.append("  Штрафу немає.")
    lines.append(f"  У клієнта активних прокатів: {result.active_count} з "
                 f"{MAX_ACTIVE_RENTALS}")
    if result.unpaid_total:
        lines.append(f"  Несплачені штрафи клієнта: {result.unpaid_total:.2f} грн. "
                     f"Поки їх не сплачено, нові ігри не видаються (BR-04).")
    return "\n".join(lines)


@stops_with_message
def return_game(service):
    """UC-04 «Повернути гру»: завершення бізнес-процесу."""
    today = date.today()
    print_active_rentals(service, today)  # BR-08: свіжі статуси в списку
    rental = ask_rental_for_return(service)  # уже завершено: ActionStopped
    return_date = ask_date(
        f"Дата повернення РРРР-ММ-ДД (Enter: сьогодні, {today.isoformat()}): ",
        low=rental.issue_date, high=today, default=today)
    try:
        plan = service.prepare_return(rental.id, return_date)  # база не змінюється
    except ValueError as error:
        return f"Помилка: {reason(error)}. {RETURN_NOT_CONFIRMED}"
    print(format_return_plan(plan))
    if not ask_yes_no("Підтвердити повернення?"):
        return RETURN_NOT_CONFIRMED
    try:
        service.return_game(rental.id, return_date)  # rentals + games + fines + operations
    except ValueError as error:
        return f"Помилка: {reason(error)}. {RETURN_NOT_CONFIRMED}"
    return format_return_result(service.return_summary(rental.id))


# ---------- сплата штрафу (День 10) ----------

def pay_fine(service):
    """UC-06 «Сплатити штраф». Повторна оплата відхиляється."""
    unpaid = service.unpaid_fines()
    if not unpaid:
        return NO_UNPAID_FINES
    print(print_list("Несплачені штрафи", unpaid, NO_UNPAID_FINES))
    print(CANCEL_HINT)
    fine_id = ask_id("ID штрафу: ")
    fine = service.get_fine(fine_id)
    if fine is None:
        return f"Штраф з ID {fine_id} не знайдено."
    if fine.is_paid:
        return "Помилка: Штраф уже сплачено. Повторна оплата неможлива."
    if not ask_yes_no(f"Прийняти оплату {fine.amount:.2f} грн?"):
        return "Оплату не підтверджено, дані не змінено."
    try:
        service.pay_fine(fine_id)  # UPDATE fines + INSERT operations
    except ValueError as error:
        return f"Помилка: {reason(error)}. Дані не змінено."
    result = service.payment_summary(fine_id)  # перечитано з бази
    tail = (f"Ще несплачено: {result.unpaid_left:.2f} грн." if result.unpaid_left
            else "Боргів немає, клієнту знову можна видавати ігри.")
    return f"Штраф сплачено:\n  {result.fine}\n  Клієнт: {result.client_name}. {tail}"


# ---------- історія операцій (День 10) ----------

def format_operation(operation, game_title, client_name):
    return f"{operation} | «{game_title}» → {client_name}"


def operations_history(service):
    """Історія операцій з таблиці operations: усі або одного прокату."""
    text = read("ID прокату (Enter: уся історія): ")
    rental_id = None
    if text:
        if not INT_PATTERN.fullmatch(text) or not 1 <= int(text) <= MAX_ID:
            return f"Помилка: «{text}» не є ID (ціле число від 1 до {MAX_ID})."
        rental_id = int(text)
    try:
        rows = service.operation_history(rental_id=rental_id)
    except ValueError as error:
        return f"{reason(error)}."
    title = (f"Історія прокату #{rental_id}" if rental_id else "Історія операцій")
    return print_list(title, [format_operation(*row) for row in rows],
                      EMPTY_OPERATIONS)


# ---------- стани прокату (День 11) ----------

def format_rental_state(state):
    """Картка стану: поточний стан, переходи з нього, історія змін стану."""
    rental = state.rental
    kind = "кінцевий" if rental.status.is_final() else "активний"
    lines = [
        f"Прокат #{rental.id}: «{state.game_title}» → {state.client_name}",
        f"  Поточний стан: «{rental.status}» (з {state.since.isoformat()}), {kind}",
        "  Переходи з цього стану:",
    ]
    if rental.status.is_final():
        lines.append("    немає: кінцевий стан, будь-яка зміна буде відхилена")
    for option in [] if rental.status.is_final() else state.options:
        if option.allowed:
            mark = "+ дозволено "
        elif option.in_table:
            mark = "~ не зараз  "  # перехід є, але умова ще не виконана
        else:
            mark = "- заборонено"
        lines.append(f"    {mark} → «{option.target}»: {option.reason}")
    lines.append("  Історія станів:")
    for op in state.history:
        before = f"«{op.status_from}»" if op.status_from else "початок"
        lines.append(f"    {op.op_date.isoformat()}  {before} → «{op.status_to}» "
                     f"({op.op_type})")
    return "\n".join(lines)


def ask_state(prompt):
    """Номер стану зі списку STATES. Enter: None (нічого не змінювати)."""
    choices = ", ".join(f"{i}. {s}" for i, s in enumerate(STATES, 1))
    print(f"Стани: {choices}")
    while True:
        text = read(prompt)
        if not text:
            return None
        if text.isdigit() and 1 <= int(text) <= len(STATES):
            return STATES[int(text) - 1]
        print(f"  Помилка: введіть номер стану від 1 до {len(STATES)} або Enter.")


def rental_state(service):
    """Стан прокату і перевірка переходу в інший стан (День 11)."""
    today = date.today()
    rental_id = ask_id("ID прокату: ")
    try:
        state = service.rental_state(rental_id, today)
    except ValueError as error:
        return f"{reason(error)}."
    print(format_rental_state(state))
    print(CANCEL_HINT)
    target = ask_state("Перевести в стан (номер, Enter: нічого не змінювати): ")
    if target is None:
        return STATE_NOT_CHANGED
    try:
        service.check_state_change(rental_id, target, today)  # таблиця + правила
    except ValueError as error:
        return f"Помилка: {reason(error)}. {STATE_NOT_CHANGED}"

    if target == RentalStatus.RETURNED:
        print(format_return_plan(service.prepare_return(rental_id, today)))
        if not ask_yes_no("Підтвердити повернення?"):
            return RETURN_NOT_CONFIRMED
    elif not ask_yes_no(cancel_question(state.rental)):
        return "Скасування не підтверджено, дані не змінено."
    old = state.rental.status
    try:
        rental = service.change_state(rental_id, target, today)
    except ValueError as error:
        return f"Помилка: {reason(error)}. {STATE_NOT_CHANGED}"
    text = f"Стан прокату {rental_id} змінено: «{old}» → «{rental.status}»."
    if target == RentalStatus.RETURNED:
        text = format_return_result(service.return_summary(rental_id)) + "\n" + text
    return text + " Збережено в базі (rentals.status, історія: Прокати → 6)."


def rentals_menu(service):
    return run_submenu("Прокати та історія клієнта", {
        "1": ("Переглянути всі прокати", lambda: list_rentals(service)),
        "2": ("Знайти прокат за ID", lambda: show_rental(service)),
        "3": ("Історія клієнта", lambda: client_history(service)),
        "4": ("Змінити строк прокату", lambda: change_rental_days(service)),
        "5": ("Скасувати прокат (помилкова видача)", lambda: cancel_rental(service)),
        "6": ("Історія операцій", lambda: operations_history(service)),
        "7": ("Стан прокату і переходи", lambda: rental_state(service)),
    })


# ---------- пошук, фільтрація, сортування (День 13) ----------

SEARCH_HINT = "Enter: умову не враховувати"
NOTHING_FOUND = ("Нічого не знайдено. Змініть текст пошуку або приберіть "
                 "частину умов.")
EMPTY_DATABASE = ("У базі ще немає таких записів. Демонстраційні дані: "
                  "python demo_data.py, потім python main.py demo.db.")
RENTAL_STATUS_CHOICES = [([s], str(s)) for s in RentalStatus] + [
    (list(ACTIVE), "Активні (Видано + Прострочено)")]
ORDER_CHOICES = [(False, "за зростанням"), (True, "за спаданням")]


def check_search_text(value):
    RentalService.clean_search_text(value)  # до 50 символів, без керівних


def ask_choice(label, options, empty="усі"):
    """Вибір номером зі списку options [(значення, назва)]. Enter: None."""
    print(f"  {label}: " + "  ".join(f"{i}. {name}"
                                     for i, (_, name) in enumerate(options, 1)))
    while True:
        text = read(f"  {label} (номер, Enter — {empty}): ")
        if not text:
            return None
        if INT_PATTERN.fullmatch(text) and 1 <= int(text) <= len(options):
            return options[int(text) - 1]
        print(f"  Помилка: введіть номер від 1 до {len(options)} або Enter.")


def ask_sort(sorts, default):
    """Поле і напрямок сортування. Повертає (ключ, за спаданням?, опис)."""
    options = [(key, label) for key, (label, _) in sorts.items() if key != "id"]
    chosen = ask_choice("Сортувати за", options, empty=sorts[default][0])
    key, label = chosen or (default, sorts[default][0])
    order = ask_choice("Порядок", ORDER_CHOICES, empty="за зростанням")
    descending, order_name = order or ORDER_CHOICES[0]
    return key, descending, f"{label}, {order_name}"


def format_found(title, lines, conditions, sort_text):
    """Результат пошуку: умови, сортування і знайдені записи або «нічого»."""
    text = "Умови: " + ("; ".join(conditions) if conditions else "немає (усі записи)")
    if not lines and not conditions:
        return f"{text}\n{EMPTY_DATABASE}"
    if not lines:
        return f"{text}\n{NOTHING_FOUND}"
    text += f"\nСортування: {sort_text}\n{title}: {len(lines)}"
    return text + "".join(f"\n  {line}" for line in lines)


def format_game_row(game, rentals_count):
    return f"{game} | прокатів: {rentals_count}"


def format_client_row(client, rentals_count, active_count, debt):
    return (f"{client} | прокатів: {rentals_count}, на руках: {active_count}, "
            f"борг: {debt:.2f} грн")


def search_games(service):
    """Ігри: текст (назва або жанр) + фільтри + сортування, SQL find_games."""
    print(f"Пошук ігор ({SEARCH_HINT}) {CANCEL_HINT}:")
    conditions = []
    text = ask_text("  Назва або жанр містить: ", required=False,
                    check=check_search_text)
    if text:
        conditions.append(f"назва або жанр містить «{text}»")
    genre = ask_choice("Жанр", [(g, g) for g in service.list_genres()])
    if genre:
        conditions.append(f"жанр «{genre[0]}»")
    players = ask_int(f"  Кількість гравців (1–{MAX_PLAYERS_LIMIT}): ", 1,
                      MAX_PLAYERS_LIMIT, optional=True)
    if players is not None:
        conditions.append(f"підходить для {players} гравців")
    max_price = ask_price("  Ціна за день не більше, грн: ", optional=True)
    if max_price is not None:
        conditions.append(f"ціна до {max_price:.2f} грн")
    age = ask_int(f"  Вік наймолодшого гравця (0–{MAX_PLAYER_AGE}): ", 0,
                  MAX_PLAYER_AGE, optional=True)
    if age is not None:
        conditions.append(f"дозволена з {age} років")
    state = ask_choice("Стан", [(key, label) for key, (label, _) in GAME_STATES.items()])
    if state:
        conditions.append(f"стан: {state[1]}")
    sort, descending, sort_text = ask_sort(GAME_SORTS, "title")
    rows = service.search_games(text, genre and genre[0], players, max_price, age,
                                state and state[0], sort, descending)
    return format_found("Знайдено ігор", [format_game_row(*row) for row in rows],
                        conditions, sort_text)


def search_clients(service):
    """Клієнти: ПІБ / телефон / email + стан клієнта + сортування."""
    print(f"Пошук клієнтів ({SEARCH_HINT}) {CANCEL_HINT}:")
    conditions = []
    text = ask_text("  ПІБ, телефон або email містить: ", required=False,
                    check=check_search_text)
    if text:
        conditions.append(f"ПІБ, телефон або email містить «{text}»")
    state = ask_choice("Стан", [(key, label)
                               for key, (label, _) in CLIENT_STATES.items()])
    if state:
        conditions.append(f"стан: {state[1]}")
    sort, descending, sort_text = ask_sort(CLIENT_SORTS, "name")
    rows = service.search_clients(text, state and state[0], sort, descending)
    return format_found("Знайдено клієнтів", [format_client_row(*row) for row in rows],
                        conditions, sort_text)


def search_rentals(service):
    """Прокати: гра / клієнт + стан прокату + дати видачі + сортування."""
    print(f"Пошук прокатів ({SEARCH_HINT}) {CANCEL_HINT}:")
    conditions = []
    text = ask_text("  Назва гри, ПІБ або телефон клієнта містить: ",
                    required=False, check=check_search_text)
    if text:
        conditions.append(f"гра або клієнт містить «{text}»")
    status = ask_choice("Стан", RENTAL_STATUS_CHOICES)
    if status:
        conditions.append(f"стан: {status[1]}")
    date_from = ask_date("  Видано з (РРРР-ММ-ДД): ", optional=True)
    date_to = ask_date("  Видано по (РРРР-ММ-ДД): ", low=date_from, optional=True)
    if date_from:
        conditions.append(f"видано з {date_from.isoformat()}")
    if date_to:
        conditions.append(f"видано по {date_to.isoformat()}")
    sort, descending, sort_text = ask_sort(RENTAL_SORTS, "issue_date")
    rows = service.search_rentals(text, status and status[0], date_from, date_to,
                                  sort, descending)
    return format_found("Знайдено прокатів", [format_rental(*row) for row in rows],
                        conditions, sort_text)


def quick_search(service):
    """Один текст одразу в іграх, клієнтах і прокатах."""
    text = ask_text(f"Що шукати (назва гри, жанр, ПІБ, телефон, email) "
                    f"{CANCEL_HINT}: ", check=check_search_text)
    games, clients, rentals = service.quick_search(text)
    if not (games or clients or rentals):
        return f"За запитом «{text}» нічого не знайдено ні в іграх, ні в клієнтах, ні в прокатах."
    parts = [f"Результати для «{text}»:"]
    for title, rows in (("Ігри", [format_game_row(*r) for r in games]),
                        ("Клієнти", [format_client_row(*r) for r in clients]),
                        ("Прокати", [format_rental(*r) for r in rentals])):
        parts.append(f"{title}: {len(rows) or 'немає'}")
        parts += [f"  {line}" for line in rows]
    return "\n".join(parts)


def search_menu(service):
    return run_submenu("Пошук, фільтрація і сортування", {
        "1": ("Ігри: пошук, фільтр, сортування", lambda: search_games(service)),
        "2": ("Клієнти: пошук, фільтр, сортування", lambda: search_clients(service)),
        "3": ("Прокати: пошук, фільтр, сортування", lambda: search_rentals(service)),
        "4": ("Швидкий пошук по всіх даних", lambda: quick_search(service)),
    })


# ---------- тарифи штрафу: патерн Strategy (День 14) ----------

TARIFF_NOT_CHANGED = "Тариф не змінено."
MAX_OVERDUE_DAYS = 365  # калькулятор: днів прострочення


def format_tariffs(service):
    """Список тарифів (стратегій): основний, формула, приклад розрахунку."""
    lines = [f"Тарифи штрафу за прострочення (приклад: гра {EXAMPLE_PRICE:.2f} "
             f"грн/день, прострочено {EXAMPLE_DAYS} дн.):"]
    for number, info in enumerate(service.fine_tariffs(), 1):
        strategy = info.strategy
        mark = "  <- ОСНОВНИЙ" if info.is_current else ""
        kind = "" if info.selectable else " (автоматично для постійних клієнтів)"
        example = strategy.calculate(EXAMPLE_PRICE, EXAMPLE_DAYS)
        lines.append(f"  {number}. {strategy.NAME}{kind}{mark}")
        lines.append(f"     формула: {strategy.RULE}; приклад: {example:.2f} грн"
                     f" ({type(strategy).__name__})")
    lines.append("Постійний клієнт (5+ повернень вчасно) платить за пільговим "
                 "тарифом, якщо він не дорожчий за основний.")
    return "\n".join(lines)


def change_tariff(service):
    """Вибрати основний тариф. Зберігається в базі (таблиця settings)."""
    options = [info for info in service.fine_tariffs() if info.selectable]
    print(f"Основний тариф зараз: {service.fine_strategy.NAME}.")
    for number, info in enumerate(options, 1):
        print(f"  {number}. {info.strategy.NAME}" + ("  (зараз)" if info.is_current else ""))
    print(CANCEL_HINT)
    number = ask_int(f"Номер тарифу (1–{len(options)}, Enter: не змінювати): ",
                     1, len(options), optional=True)
    if number is None:
        return TARIFF_NOT_CHANGED
    strategy = options[number - 1].strategy
    if strategy.CODE == service.fine_strategy.CODE:
        return f"Цей тариф уже основний. {TARIFF_NOT_CHANGED}"
    if not ask_yes_no(f"Зробити основним тариф «{strategy.NAME}»?"):
        return TARIFF_NOT_CHANGED
    service.set_fine_tariff(strategy.CODE)
    return (f"Основний тариф змінено: {service.fine_strategy.NAME}.\n"
            f"Діє для наступних повернень і після перезапуску програми. "
            f"Уже нараховані штрафи не змінюються.")


def format_fine_options(options):
    lines = []
    for option in options:
        marks = []
        if option.is_current:
            marks.append("основний")
        if option.is_applied:
            marks.append("буде застосовано")
        tail = f"  <- {', '.join(marks)}" if marks else ""
        lines.append(f"  {option.amount:>8.2f} грн  {option.strategy.NAME}{tail}")
    return lines


def compare_tariffs(service):
    """Калькулятор: штраф за кожним тарифом для ціни і днів прострочення."""
    print(CANCEL_HINT)
    price = ask_price("Ціна гри за день, грн: ")
    days = ask_int(f"Днів прострочення (0–{MAX_OVERDUE_DAYS}): ", 0, MAX_OVERDUE_DAYS)
    lines = [f"Штраф за {days} дн. прострочення гри за {price:.2f} грн/день:"]
    lines += format_fine_options(service.compare_fines(price, days))
    return "\n".join(lines)


@stops_with_message
def fine_for_rental(service):
    """Скільки заплатить клієнт, якщо поверне гру сьогодні (база не змінюється)."""
    today = date.today()
    print_active_rentals(service, today)
    rental_id = ask_id("ID прокату: ")
    preview = service.fine_preview(rental_id, today)
    rental, game = preview.rental, preview.game
    who = "постійний клієнт" if preview.is_regular else "звичайний клієнт"
    lines = [
        f"Прокат #{rental.id}: «{game.title}» ({game.price_per_day:.2f} грн/день), "
        f"{preview.client.full_name} ({who})",
        f"  Повернути до {rental.due_date.isoformat()}, якщо повернуть сьогодні "
        f"({today.isoformat()}): прострочено {preview.days_overdue} дн.",
    ]
    if not preview.days_overdue:
        lines.append("  Строк ще не минув, штрафу не буде.")
        return "\n".join(lines)
    lines.append(f"  Програма застосує тариф: {preview.strategy.NAME}, "
                 f"штраф {preview.amount:.2f} грн")
    lines.append("  Порівняння тарифів:")
    lines += format_fine_options(preview.options)
    return "\n".join(lines)


def tariffs_menu(service):
    return run_submenu("Тарифи штрафів", {
        "1": ("Переглянути тарифи", lambda: format_tariffs(service)),
        "2": ("Змінити основний тариф", lambda: change_tariff(service)),
        "3": ("Порівняти тарифи (калькулятор)", lambda: compare_tariffs(service)),
        "4": ("Штраф за прокатом на сьогодні", lambda: fine_for_rental(service)),
    })


# ---------- прострочені прокати і статистика (День 15, були заглушками) ----------

NO_OVERDUE = "Прострочених прокатів немає, усі ігри повертають вчасно."


def overdue_rentals(service):
    """Пункт 5: хто запізнюється, на скільки і який буде штраф сьогодні."""
    today = date.today()
    items = service.overdue_report(today)
    if not items:
        return NO_OVERDUE
    lines = [f"Прострочені прокати на {today.isoformat()} (усього: {len(items)}):"]
    for item in items:
        rental = item.rental
        lines.append(f"  [{rental.id}] «{item.game_title}» → {item.client.full_name}, "
                     f"{item.client.phone}: повернути до {rental.due_date.isoformat()}, "
                     f"прострочено {item.days_overdue} дн., "
                     f"штраф сьогодні {item.fine_amount:.2f} грн")
    total = sum(item.fine_amount for item in items)
    lines.append(f"Разом штрафів, якщо всі повернуть сьогодні: {total:.2f} грн")
    lines.append(f"  Тариф: {service.fine_strategy.NAME} (постійним клієнтам "
                 f"пільговий). Повернути гру: головне меню → 4.")
    return "\n".join(lines)


def show_statistics(service):
    """Пункт 9: зведені показники з бази (SQL COUNT, SUM, GROUP BY)."""
    stats = service.statistics()
    by_status = ", ".join(f"{status}: {count}"
                          for status, count in stats.rentals_by_status.items())
    lines = [
        f"Статистика на {stats.on_date.isoformat()}:",
        f"  Ігри: {stats.game_titles} назв ({stats.active_titles} активних, "
        f"{stats.game_titles - stats.active_titles} списано), примірників "
        f"{stats.copies}, зараз видано {stats.rented_copies}",
        f"  Клієнти: {stats.clients}",
        f"  Прокати: {stats.rentals_total} ({by_status})",
        f"  Виручка за прокат (без скасованих): {stats.revenue:.2f} грн",
        f"  Штрафи: {stats.fines_count} на {stats.fines_total:.2f} грн, сплачено "
        f"{stats.fines_paid:.2f}, борг {stats.fines_unpaid:.2f} грн",
        f"  Очікувані штрафи за поточні прострочення: "
        f"{stats.overdue_fines_expected:.2f} грн",
    ]
    if stats.top_games:
        lines.append("  Найпопулярніші ігри: " + ", ".join(
            f"«{title}» ({count})" for title, count in stats.top_games))
    return "\n".join(lines)


# ---------- головне меню ----------

def build_menu(service):
    """Пункти меню: номер -> (назва, функція-обробник без аргументів)."""
    return {
        "1": ("Каталог ігор", lambda: games_menu(service)),
        "2": ("Клієнти", lambda: clients_menu(service)),
        "3": ("Видати гру", lambda: issue_game(service)),
        "4": ("Повернути гру", lambda: return_game(service)),
        "5": ("Прострочені прокати", lambda: overdue_rentals(service)),
        "6": ("Сплатити штраф", lambda: pay_fine(service)),
        "7": ("Пошук, фільтрація і сортування", lambda: search_menu(service)),
        "8": ("Прокати та історія клієнта", lambda: rentals_menu(service)),
        "9": ("Статистика", lambda: show_statistics(service)),
        "10": ("Тарифи штрафів", lambda: tariffs_menu(service)),
    }


def print_header(db):
    print("=" * 50)
    print(APP_NAME)
    print(f"Навчальна практика, варіант {VARIANT}")
    print("=" * 50)
    counts = db.counts()
    print(f"База даних: {db.path} (ігор: {counts['games']}, "
          f"клієнтів: {counts['clients']}, прокатів: {counts['rentals']})")
    problems = db.check_integrity()  # День 12: PRAGMA quick_check, foreign_key_check
    if problems:
        print("Увага! Перевірка бази знайшла проблеми:")
        for problem in problems:
            print(f"  - {problem}")


def print_menu(menu):
    print()
    print("ГОЛОВНЕ МЕНЮ")
    for key, (title, _) in menu.items():
        print(f"  {key}. {title}")
    print(f"  {EXIT_CHOICE}. Вихід")


def handle_choice(choice, menu):
    """Виконує пункт меню. Повертає False, якщо треба вийти з програми."""
    choice = choice.strip()
    if choice == EXIT_CHOICE:
        return False
    if choice in menu:
        title, action = menu[choice]
        print(f"\n--- {title} ---")
        result = run_action(action)
        if result:  # підменю нічого не повертає
            print(result)
    elif not choice:
        print(f"Помилка: нічого не введено. Введіть число від 0 до {len(menu)}.")
    else:
        print(f"Помилка: пункту «{choice}» немає в меню. Введіть число від 0 до {len(menu)}.")
    return True


def open_database(db_path):
    """Відкриває базу. Помилка (файл пошкоджено, заблоковано): None і пояснення."""
    try:
        return Database(db_path)  # файл є: відкриваємо; файлу немає: створюємо
    except DataError as error:
        print(f"Помилка бази даних: {reason(error)}.")
        if error.kind == "locked":
            print("Закрийте іншу програму, яка відкрила базу, і запустіть знову.")
        else:
            print(f"Файл: {db_path}. Перевірте його або перейменуйте, тоді програма "
                  f"створить нову порожню базу.")
        return None


def main(db_path="rental.db"):
    db = open_database(db_path)
    if db is None:
        print("Роботу завершено. Дані у файлі не змінено.")
        return
    service = RentalService(db)
    menu = build_menu(service)
    print_header(db)

    running = True
    while running:
        print_menu(menu)
        try:
            choice = input("Оберіть пункт: ")
            running = handle_choice(choice, menu)
        except (EOFError, KeyboardInterrupt):  # Ctrl+D / Ctrl+Z / Ctrl+C
            print()
            break

    db.close()
    print("Роботу завершено. До побачення!")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "rental.db")  # python main.py demo.db
