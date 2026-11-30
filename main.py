"""Точка входу: консольне меню системи прокату настільних ігор."""

from database import Database
from services import RentalService

APP_NAME = "Система управління прокатом настільних ігор"
VARIANT = 10
EXIT_CHOICE = "0"
NOT_IMPLEMENTED = "Функція буде реалізована пізніше."


def not_ready():
    """Заглушка пункту меню: введення даних з клавіатури буде на наступних днях.

    Логіка вже є в RentalService (services.py), її можна перевірити в demo.py.
    """
    return NOT_IMPLEMENTED


def build_menu(service):
    """Пункти меню: номер -> (назва, функція-обробник).

    service (RentalService) передається, щоб на наступних днях підключити
    до пунктів меню його методи: issue_game, return_game, pay_fine ...
    """
    return {
        "1": ("Каталог ігор", not_ready),
        "2": ("Клієнти", not_ready),
        "3": ("Видати гру", not_ready),
        "4": ("Повернути гру", not_ready),
        "5": ("Прострочені прокати", not_ready),
        "6": ("Сплатити штраф", not_ready),
        "7": ("Пошук і фільтрація ігор", not_ready),
        "8": ("Історія клієнта", not_ready),
        "9": ("Статистика", not_ready),
    }


def print_header():
    print("=" * 50)
    print(APP_NAME)
    print(f"Навчальна практика, варіант {VARIANT}")
    print("=" * 50)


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
        print(action())
    elif not choice:
        print(f"Помилка: нічого не введено. Введіть число від 0 до {len(menu)}.")
    else:
        print(f"Помилка: пункту «{choice}» немає в меню. Введіть число від 0 до {len(menu)}.")
    return True


def main(db_path="rental.db"):
    db = Database(db_path)
    service = RentalService(db)
    menu = build_menu(service)
    print_header()

    running = True
    while running:
        print_menu(menu)
        try:
            choice = input("Оберіть пункт: ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        running = handle_choice(choice, menu)

    db.close()
    print("Роботу завершено. До побачення!")


if __name__ == "__main__":
    main()
