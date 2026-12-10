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
Дані зберігаються в SQLite (rental.db) і залишаються після перезапуску.
Пункти 5, 7 і 9 ще заглушки, їх буде зроблено на наступних днях.
Будь-яке введення можна скасувати: «-» і Enter (або Ctrl+C).
"""

from datetime import date

from database import Database
from models import Client, Game, RentalStatus
from services import (ACTIVE, CANCEL_PERIOD_DAYS, MAX_ACTIVE_RENTALS, MAX_DAYS,
                      MIN_DAYS, RentalService)

APP_NAME = "Система управління прокатом настільних ігор"
VARIANT = 10
EXIT_CHOICE = "0"
NOT_IMPLEMENTED = "Функція буде реалізована пізніше."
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


class Cancelled(Exception):
    """Користувач скасував введення (ввів «-» або натиснув Ctrl+C)."""


def not_ready():
    """Заглушка пункту меню: функцію буде зроблено на наступних днях."""
    return NOT_IMPLEMENTED


# ---------- введення з клавіатури ----------

def read(prompt):
    """input() з можливістю скасування: «-» або Ctrl+C -> Cancelled."""
    try:
        text = input(prompt).strip()
    except KeyboardInterrupt:
        print()
        raise Cancelled from None
    if text == CANCEL:
        raise Cancelled
    return text


def ask_text(prompt, required=True, default=None):
    """Рядок без пробілів по краях. Обов'язкове поле питає, поки не введуть.

    default: значення, яке повертається на порожній Enter (для редагування).
    """
    while True:
        value = read(prompt)
        if not value and default is not None:
            return default
        if value or not required:
            return value
        print("  Помилка: поле не може бути порожнім.")


def ask_int(prompt, low=None, high=None, default=None):
    """Ціле число в межах [low, high]. При помилці питає ще раз.

    default: значення на порожній Enter (якщо воно в межах).
    """
    while True:
        text = read(prompt)
        if not text and default is not None:
            text = str(default)
        try:
            value = int(text)
        except ValueError:
            print(f"  Помилка: «{text}» не є цілим числом.")
            continue
        if low is not None and value < low:
            print(f"  Помилка: число має бути не менше {low}.")
            continue
        if high is not None and value > high:
            print(f"  Помилка: число має бути не більше {high}.")
            continue
        return value


def ask_price(prompt, default=None):
    """Додатне число (кома або крапка: 50,5 або 50.5). default: на порожній Enter."""
    while True:
        text = read(prompt).replace(",", ".")
        if not text and default is not None:
            return default
        try:
            value = float(text)
        except ValueError:
            print(f"  Помилка: «{text}» не є числом.")
            continue
        if value <= 0:
            print("  Помилка: ціна має бути більшою за 0.")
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


def ask_date(prompt, low=None, high=None, default=None):
    """Дата РРРР-ММ-ДД у межах [low, high] (BR-19). Enter: default."""
    while True:
        text = read(prompt)
        if not text and default is not None:
            return default
        try:
            value = date.fromisoformat(text)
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


def run_submenu(title, items):
    """Підменю: номер -> (назва, функція). Повертається в головне меню по «0»."""
    first = True
    while True:
        if not first:  # перший раз заголовок уже надрукувало головне меню
            print(f"\n--- {title} ---")
        first = False
        for key, (name, _) in items.items():
            print(f"  {key}. {name}")
        print(f"  {EXIT_CHOICE}. Назад")
        choice = input("Оберіть дію: ").strip()
        if choice == EXIT_CHOICE:
            return None
        if choice in items:
            try:
                print(items[choice][1]())
            except Cancelled:
                print(CANCELLED)
        else:
            print(f"Помилка: дії «{choice}» немає. Введіть число від 0 до {len(items)}.")


# ---------- ігри ----------

def list_games(service):
    return print_list("Каталог ігор", service.db.list_games(order_by="id"), EMPTY_GAMES)


def add_game(service):
    print(f"Нова гра (поля з * обов'язкові) {CANCEL_HINT}:")
    title = ask_text("  * Назва: ")
    genre = ask_text("  * Жанр: ")
    min_players = ask_int("  * Мінімум гравців (1–20): ", 1, 20)
    max_players = ask_int(f"  * Максимум гравців ({min_players}–20): ", min_players, 20)
    age_limit = ask_int("  * Вік від (0–18): ", 0, 18)
    price = ask_price("  * Ціна за день, грн: ")
    copies = ask_int("  * Кількість примірників (1–50): ", 1, 50)
    game = Game(title, genre, min_players, max_players, age_limit, price, copies)
    try:
        service.add_game(game)  # validate() + INSERT INTO games
    except ValueError as error:
        return f"Помилка: {error}. Гру не збережено."
    return f"Гру додано, ID = {game.id}:\n  {game}"


def show_game(service):
    game_id = ask_int("ID гри: ", 1)
    game = service.db.get_game(game_id)
    if game is None:
        return f"Гру з ID {game_id} не знайдено."
    return f"Гра:\n  {game}"


def edit_game(service):
    game_id = ask_int("ID гри для редагування: ", 1)
    game = service.db.get_game(game_id)  # спочатку знаходимо об'єкт
    if game is None:
        return f"Гру з ID {game_id} не знайдено."
    rented = game.rented_copies()
    print(f"Гра:\n  {game}")
    print(f"Нові значення {KEEP_HINT}:")
    title = ask_text(f"  Назва [{game.title}]: ", default=game.title)
    genre = ask_text(f"  Жанр [{game.genre}]: ", default=game.genre)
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
        return f"Помилка: {error}. Зміни не збережено."
    return f"Зміни збережено.\n  Було:  {game}\n  Стало: {updated}"


def delete_game(service):
    game_id = ask_int("ID гри для видалення: ", 1)
    game = service.db.get_game(game_id)
    if game is None:
        return f"Гру з ID {game_id} не знайдено."
    print(f"Гра:\n  {game}")
    try:
        action = service.game_delete_check(game_id)  # BR-12
    except ValueError as error:
        return f"Помилка: {error} (видано {game.rented_copies()} прим.)."
    if action == "delete":
        if not ask_yes_no(f"Видалити гру «{game.title}» назавжди?"):
            return NOT_CONFIRMED
        service.delete_game(game_id)  # DELETE FROM games
        return f"Гру «{game.title}» (ID {game_id}) видалено."
    if not game.is_active:
        return (f"Гру «{game.title}» уже списано. Видалити не можна: "
                f"у неї є історія прокатів.")
    count = service.db.count_rentals(game_id=game_id)
    print(f"Гру видавали {count} раз(и), тому повністю видалити її не можна "
          f"(історія прокатів має зберегтися, BR-12).")
    if not ask_yes_no(f"Списати гру «{game.title}» (більше не видаватиметься)?"):
        return NOT_CONFIRMED
    service.deactivate_game(game_id)  # UPDATE games SET is_active = 0
    return f"Гру списано:\n  {service.db.get_game(game_id)}"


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
    return print_list("Клієнти", service.db.list_clients(order_by="id"), EMPTY_CLIENTS)


def add_client(service):
    print(f"Новий клієнт (поля з * обов'язкові) {CANCEL_HINT}:")
    full_name = ask_text("  * ПІБ: ")
    phone = ask_text("  * Телефон (+380XXXXXXXXX): ")
    email = ask_text("    Email (Enter, щоб пропустити): ", required=False)
    client = Client(full_name, phone, email or None)
    try:
        service.register_client(client)  # validate() + INSERT INTO clients
    except ValueError as error:
        return f"Помилка: {error}. Клієнта не збережено."
    return f"Клієнта зареєстровано, ID = {client.id}:\n  {client}"


def show_client(service):
    client_id = ask_int("ID клієнта: ", 1)
    client = service.db.get_client(client_id)
    if client is None:
        return f"Клієнта з ID {client_id} не знайдено."
    rentals = service.db.list_rentals(client_id=client_id)
    active = sum(1 for r in rentals if r.is_active())
    return (f"Клієнт:\n  {client}\n"
            f"  прокатів усього: {len(rentals)}, зараз на руках: {active}")


def edit_client(service):
    client_id = ask_int("ID клієнта для редагування: ", 1)
    client = service.db.get_client(client_id)
    if client is None:
        return f"Клієнта з ID {client_id} не знайдено."
    print(f"Клієнт:\n  {client}")
    print(f"Нові значення {KEEP_HINT}:")
    full_name = ask_text(f"  ПІБ [{client.full_name}]: ", default=client.full_name)
    phone = ask_text(f"  Телефон [{client.phone}]: ", default=client.phone)
    email = ask_text(f"  Email [{client.email or '—'}] (0: прибрати email): ",
                     required=False, default=client.email or "")
    email = None if email in ("", "0") else email
    if (full_name, phone, email) == (client.full_name, client.phone, client.email):
        return NOTHING_CHANGED
    try:
        updated = service.update_client(client_id, full_name, phone, email)
    except ValueError as error:
        return f"Помилка: {error}. Зміни не збережено."
    return f"Зміни збережено.\n  Було:  {client}\n  Стало: {updated}"


def delete_client(service):
    client_id = ask_int("ID клієнта для видалення: ", 1)
    client = service.db.get_client(client_id)
    if client is None:
        return f"Клієнта з ID {client_id} не знайдено."
    print(f"Клієнт:\n  {client}")
    try:
        history = service.client_delete_check(client_id)  # BR-11
    except ValueError as error:
        return f"Помилка: {error}."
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

    Повертає (Client, активних прокатів) або рядок-відмову (3б, 3в).
    """
    while True:
        client_id = ask_int("ID клієнта: ", 1)
        if service.db.get_client(client_id) is None:
            print(f"  Помилка: клієнта з ID {client_id} не знайдено. Спробуйте ще раз.")
            continue
        try:
            return service.check_client_for_issue(client_id)  # BR-04, BR-05
        except ValueError as error:
            return f"{error}. Прокат не оформлено."


def ask_game_for_issue(service, client_id):
    """Крок 2 видачі: ID гри. Гру не можна видати: причина і питає ще раз (5а, 5б)."""
    while True:
        game_id = ask_int("ID гри: ", 1)
        try:
            return service.check_game_for_issue(client_id, game_id)  # BR-01, BR-06
        except ValueError as error:
            print(f"  Помилка: {error}. Оберіть іншу гру або «-» для скасування.")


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


def issue_game(service):
    """UC-03 «Видати гру»: основний бізнес-процес (docs/business-process.md)."""
    db = service.db
    clients = db.list_clients(order_by="id")
    games = [g for g in db.list_games(order_by="id") if g.is_available()]
    if not clients:
        return EMPTY_CLIENTS
    if not games:
        return "Немає ігор, доступних для видачі. Додайте гру (Каталог ігор → 2)."
    print(print_list("Доступні ігри", games, EMPTY_GAMES))
    print(print_list("Клієнти", clients, EMPTY_CLIENTS))
    print(CANCEL_HINT)

    checked = ask_client_for_issue(service)
    if isinstance(checked, str):  # відмова: прострочення, штраф, ліміт
        return checked
    client, active_count = checked
    print(f"  Клієнт: {client.full_name}, активних прокатів: "
          f"{active_count} з {MAX_ACTIVE_RENTALS}. Можна видавати.")
    game = ask_game_for_issue(service, client.id)
    days = ask_int(f"На скільки днів ({MIN_DAYS}–{MAX_DAYS}): ", MIN_DAYS, MAX_DAYS)
    try:
        plan = service.prepare_issue(client.id, game.id, days)  # база не змінюється
    except ValueError as error:
        return f"Помилка: {error}. Прокат не оформлено."
    print(format_issue_plan(plan))
    if not ask_yes_no("Підтвердити видачу?"):
        return ISSUE_NOT_CONFIRMED
    try:
        rental = service.issue_game(client.id, game.id, days)  # UPDATE games + INSERT rentals
    except ValueError as error:
        return f"Помилка: {error}. Прокат не оформлено, дані не змінено."
    return format_issue_result(service.issue_summary(rental.id))


def list_rentals(service):
    lines = [format_rental(*row) for row in service.db.rental_details()]
    return print_list("Прокати", lines, EMPTY_RENTALS)


def show_rental(service):
    rental_id = ask_int("ID прокату: ", 1)
    rows = service.db.rental_details(rental_id=rental_id)
    if not rows:
        return f"Прокат з ID {rental_id} не знайдено."
    return "Прокат:\n  " + format_rental(*rows[0])


def client_history(service):
    client_id = ask_int("ID клієнта: ", 1)
    client = service.db.get_client(client_id)
    if client is None:
        return f"Клієнта з ID {client_id} не знайдено."
    lines = [format_rental(*row)
             for row in service.db.rental_details(client_id=client_id)]
    return print_list(f"Історія клієнта «{client.full_name}»", lines,
                      f"У клієнта «{client.full_name}» ще немає прокатів.")


def find_rental(service, prompt):
    """Пошук прокату за ID перед зміною. Повертає (рядок прокату або None, ID)."""
    rental_id = ask_int(prompt, 1)
    rows = service.db.rental_details(rental_id=rental_id)
    if not rows:
        return None, rental_id
    print("Прокат:\n  " + format_rental(*rows[0]))
    return rows[0], rental_id


def change_rental_days(service):
    row, rental_id = find_rental(service, "ID прокату для зміни строку: ")
    if row is None:
        return f"Прокат з ID {rental_id} не знайдено."
    rental = row[0]
    days = (rental.due_date - rental.issue_date).days
    new_days = ask_int(f"Новий строк від дати видачі, днів ({MIN_DAYS}–{MAX_DAYS}) "
                       f"[{days}]: ", MIN_DAYS, MAX_DAYS, default=days)
    if new_days == days:
        return NOTHING_CHANGED
    try:
        service.change_rental_days(rental_id, new_days)  # UPDATE rentals
    except ValueError as error:
        return f"Помилка: {error}. Зміни не збережено."
    return "Строк змінено:\n  " + format_rental(
        *service.db.rental_details(rental_id=rental_id)[0])


def cancel_rental(service):
    """Скасування помилкової видачі за правилом BR-20 (День 10)."""
    print(f"Скасувати можна тільки прокат «{RentalStatus.ISSUED}» у день видачі "
          f"або протягом {CANCEL_PERIOD_DAYS} дня після неї.")
    row, rental_id = find_rental(service, "ID прокату для скасування: ")
    if row is None:
        return f"Прокат з ID {rental_id} не знайдено."
    rental, game_title, _ = row
    try:
        service.check_rental_for_cancel(rental_id)  # BR-20, BR-10
    except ValueError as error:
        return f"Помилка: {error}. Дані не змінено."
    if not ask_yes_no(f"Скасувати прокат (помилкова видача), повернути гру на "
                      f"полицю і {rental.cost:.2f} грн клієнту?"):
        return "Скасування не підтверджено, дані не змінено."
    try:
        game = service.cancel_rental(rental_id)  # UPDATE rentals, games + INSERT operations
    except ValueError as error:
        return f"Помилка: {error}. Дані не змінено."
    return (f"Прокат {rental_id} скасовано, «{game_title}»: "
            f"вільно {game.available_copies}/{game.total_copies}. "
            f"Повернути клієнту {rental.cost:.2f} грн.\n"
            f"  Запис прокату збережено зі статусом «{RentalStatus.CANCELLED}» "
            f"(Прокати → 6: історія операцій).")


# ---------- повернення гри: завершення бізнес-процесу (День 10) ----------

def ask_rental_for_return(service):
    """Крок 1 повернення: ID прокату. Немає такого ID: питає ще раз.

    Повертає ID або рядок-відмову, якщо прокат уже завершено (BR-10).
    """
    while True:
        rental_id = ask_int("ID прокату: ", 1)
        if service.db.get_rental(rental_id) is None:
            print(f"  Помилка: прокат з ID {rental_id} не знайдено. Спробуйте ще раз.")
            continue
        try:
            service.check_rental_for_return(rental_id)
        except ValueError as error:
            return f"Помилка: {error}. {RETURN_NOT_CONFIRMED}"
        return rental_id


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
        lines.append(f"  Штраф: {plan.days_overdue} дн. = {plan.fine_amount:.2f} грн")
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


def return_game(service):
    """UC-04 «Повернути гру»: завершення бізнес-процесу."""
    today = date.today()
    service.check_overdue(today)  # BR-08: свіжі статуси в списку
    rows = [row for row in service.db.rental_details() if row[0].status in ACTIVE]
    if not rows:
        return NO_ACTIVE_RENTALS
    print(print_list("Видані ігри", [format_rental(*row) for row in rows],
                     NO_ACTIVE_RENTALS))
    print(CANCEL_HINT)

    checked = ask_rental_for_return(service)
    if isinstance(checked, str):  # прокат уже завершено
        return checked
    rental = service.db.get_rental(checked)
    return_date = ask_date(
        f"Дата повернення РРРР-ММ-ДД (Enter: сьогодні, {today.isoformat()}): ",
        low=rental.issue_date, high=today, default=today)
    try:
        plan = service.prepare_return(rental.id, return_date)  # база не змінюється
    except ValueError as error:
        return f"Помилка: {error}. {RETURN_NOT_CONFIRMED}"
    print(format_return_plan(plan))
    if not ask_yes_no("Підтвердити повернення?"):
        return RETURN_NOT_CONFIRMED
    try:
        service.return_game(rental.id, return_date)  # rentals + games + fines + operations
    except ValueError as error:
        return f"Помилка: {error}. {RETURN_NOT_CONFIRMED}"
    return format_return_result(service.return_summary(rental.id))


# ---------- сплата штрафу (День 10) ----------

def pay_fine(service):
    """UC-06 «Сплатити штраф». Повторна оплата відхиляється."""
    unpaid = service.db.list_fines(only_unpaid=True)
    if not unpaid:
        return NO_UNPAID_FINES
    print(print_list("Несплачені штрафи", unpaid, NO_UNPAID_FINES))
    print(CANCEL_HINT)
    fine_id = ask_int("ID штрафу: ", 1)
    fine = service.db.get_fine(fine_id)
    if fine is None:
        return f"Штраф з ID {fine_id} не знайдено."
    if fine.is_paid:
        return "Помилка: Штраф уже сплачено. Повторна оплата неможлива."
    if not ask_yes_no(f"Прийняти оплату {fine.amount:.2f} грн?"):
        return "Оплату не підтверджено, дані не змінено."
    try:
        service.pay_fine(fine_id)  # UPDATE fines + INSERT operations
    except ValueError as error:
        return f"Помилка: {error}. Дані не змінено."
    paid = service.db.get_fine(fine_id)
    client_id = service.db.get_rental(paid.rental_id).client_id
    left = sum(f.amount for f in service.db.list_fines(client_id=client_id,
                                                        only_unpaid=True))
    tail = (f"Ще несплачено: {left:.2f} грн." if left
            else "Боргів немає, клієнту знову можна видавати ігри.")
    return f"Штраф сплачено:\n  {paid}\n  {tail}"


# ---------- історія операцій (День 10) ----------

def format_operation(operation, game_title, client_name):
    return f"{operation} | «{game_title}» → {client_name}"


def operations_history(service):
    """Історія операцій з таблиці operations: усі або одного прокату."""
    text = read("ID прокату (Enter: уся історія): ")
    rental_id = None
    if text:
        try:
            rental_id = int(text)
        except ValueError:
            return f"Помилка: «{text}» не є цілим числом."
    try:
        rows = service.operation_history(rental_id=rental_id)
    except ValueError as error:
        return f"{error}."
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
    rental_id = ask_int("ID прокату: ", 1)
    try:
        state = service.rental_state(rental_id, today)
    except ValueError as error:
        return f"{error}."
    print(format_rental_state(state))
    print(CANCEL_HINT)
    target = ask_state("Перевести в стан (номер, Enter: нічого не змінювати): ")
    if target is None:
        return STATE_NOT_CHANGED
    try:
        service.check_state_change(rental_id, target, today)  # таблиця + правила
    except ValueError as error:
        return f"Помилка: {error}. {STATE_NOT_CHANGED}"

    if target == RentalStatus.RETURNED:
        print(format_return_plan(service.prepare_return(rental_id, today)))
        if not ask_yes_no("Підтвердити повернення?"):
            return RETURN_NOT_CONFIRMED
    elif not ask_yes_no(f"Скасувати прокат (помилкова видача), повернути гру на "
                        f"полицю і {state.rental.cost:.2f} грн клієнту?"):
        return "Скасування не підтверджено, дані не змінено."
    old = state.rental.status
    try:
        rental = service.change_state(rental_id, target, today)
    except ValueError as error:
        return f"Помилка: {error}. {STATE_NOT_CHANGED}"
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


# ---------- головне меню ----------

def build_menu(service):
    """Пункти меню: номер -> (назва, функція-обробник без аргументів)."""
    return {
        "1": ("Каталог ігор", lambda: games_menu(service)),
        "2": ("Клієнти", lambda: clients_menu(service)),
        "3": ("Видати гру", lambda: issue_game(service)),
        "4": ("Повернути гру", lambda: return_game(service)),
        "5": ("Прострочені прокати", not_ready),
        "6": ("Сплатити штраф", lambda: pay_fine(service)),
        "7": ("Пошук і фільтрація ігор", not_ready),
        "8": ("Прокати та історія клієнта", lambda: rentals_menu(service)),
        "9": ("Статистика", not_ready),
    }


def print_header(db):
    print("=" * 50)
    print(APP_NAME)
    print(f"Навчальна практика, варіант {VARIANT}")
    print("=" * 50)
    counts = db.counts()
    print(f"База даних: {db.path} (ігор: {counts['games']}, "
          f"клієнтів: {counts['clients']}, прокатів: {counts['rentals']})")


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
        try:
            result = action()
        except Cancelled:
            result = CANCELLED
        if result:  # підменю нічого не повертає
            print(result)
    elif not choice:
        print(f"Помилка: нічого не введено. Введіть число від 0 до {len(menu)}.")
    else:
        print(f"Помилка: пункту «{choice}» немає в меню. Введіть число від 0 до {len(menu)}.")
    return True


def main(db_path="rental.db"):
    db = Database(db_path)  # файл є: відкриваємо; файлу немає: створюємо таблиці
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
    main()
