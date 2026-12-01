"""Точка входу: консольне меню системи прокату настільних ігор.

День 7: працюють додавання і перегляд об'єктів.
  1. Каталог ігор: перегляд списку, додавання гри, гра за ID.
  2. Клієнти: перегляд списку, реєстрація клієнта, клієнт за ID.
  3. Видати гру: новий прокат (INSERT у rentals, зміна games).
  8. Прокати: усі прокати, прокат за ID, історія клієнта (SELECT з JOIN).
Дані зберігаються в SQLite (rental.db) і залишаються після перезапуску.
Пункти 4–7 і 9 ще заглушки, їх буде зроблено на наступних днях.
Будь-яке введення можна скасувати: «-» і Enter (або Ctrl+C).
"""

from database import Database
from models import Client, Game
from services import MAX_DAYS, MIN_DAYS, RentalService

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


def ask_text(prompt, required=True):
    """Рядок без пробілів по краях. Обов'язкове поле питає, поки не введуть."""
    while True:
        value = read(prompt)
        if value or not required:
            return value
        print("  Помилка: поле не може бути порожнім.")


def ask_int(prompt, low=None, high=None):
    """Ціле число в межах [low, high]. При помилці питає ще раз."""
    while True:
        text = read(prompt)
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


def ask_price(prompt):
    """Додатне число (кома або крапка: 50,5 або 50.5)."""
    while True:
        text = read(prompt).replace(",", ".")
        try:
            value = float(text)
        except ValueError:
            print(f"  Помилка: «{text}» не є числом.")
            continue
        if value <= 0:
            print("  Помилка: ціна має бути більшою за 0.")
            continue
        return round(value, 2)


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


def games_menu(service):
    return run_submenu("Каталог ігор", {
        "1": ("Переглянути всі ігри", lambda: list_games(service)),
        "2": ("Додати гру", lambda: add_game(service)),
        "3": ("Знайти гру за ID", lambda: show_game(service)),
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


def clients_menu(service):
    return run_submenu("Клієнти", {
        "1": ("Переглянути всіх клієнтів", lambda: list_clients(service)),
        "2": ("Зареєструвати клієнта", lambda: add_client(service)),
        "3": ("Знайти клієнта за ID", lambda: show_client(service)),
    })


# ---------- прокати ----------

def format_rental(rental, game_title, client_name):
    """Рядок прокату з назвою гри і ПІБ клієнта замість їхніх ID."""
    returned = rental.return_date.isoformat() if rental.return_date else "—"
    return (f"[{rental.id}] «{game_title}» → {client_name}: "
            f"{rental.issue_date.isoformat()} … {rental.due_date.isoformat()}, "
            f"повернено: {returned}, {rental.cost:.2f} грн, {rental.status}")


def issue_game(service):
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
    client_id = ask_int("ID клієнта: ", 1)
    game_id = ask_int("ID гри: ", 1)
    days = ask_int(f"На скільки днів ({MIN_DAYS}–{MAX_DAYS}): ", MIN_DAYS, MAX_DAYS)
    try:
        rental = service.issue_game(client_id, game_id, days)  # INSERT INTO rentals
    except ValueError as error:
        return f"Помилка: {error}."
    _, game_title, client_name = db.rental_details(rental_id=rental.id)[0]
    return (f"Гру видано, ID прокату = {rental.id}:\n  "
            + format_rental(rental, game_title, client_name))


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


def rentals_menu(service):
    return run_submenu("Прокати та історія клієнта", {
        "1": ("Переглянути всі прокати", lambda: list_rentals(service)),
        "2": ("Знайти прокат за ID", lambda: show_rental(service)),
        "3": ("Історія клієнта", lambda: client_history(service)),
    })


# ---------- головне меню ----------

def build_menu(service):
    """Пункти меню: номер -> (назва, функція-обробник без аргументів)."""
    return {
        "1": ("Каталог ігор", lambda: games_menu(service)),
        "2": ("Клієнти", lambda: clients_menu(service)),
        "3": ("Видати гру", lambda: issue_game(service)),
        "4": ("Повернути гру", not_ready),
        "5": ("Прострочені прокати", not_ready),
        "6": ("Сплатити штраф", not_ready),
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
