"""Точка входу: консольне меню системи прокату настільних ігор."""

from services import RentalService

APP_NAME = "Система управління прокатом настільних ігор"
VARIANT = 10
EXIT_CHOICE = "0"


def build_menu(service):
    """Пункти меню: номер -> (назва, функція-обробник)."""
    return {
        "1": ("Каталог ігор", service.manage_games),
        "2": ("Клієнти", service.manage_clients),
        "3": ("Видати гру", service.issue_game),
        "4": ("Повернути гру", service.return_game),
        "5": ("Прострочені прокати", service.show_overdue),
        "6": ("Сплатити штраф", service.pay_fine),
        "7": ("Пошук і фільтрація ігор", service.search_games),
        "8": ("Історія клієнта", service.client_history),
        "9": ("Статистика", service.show_statistics),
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


def main():
    service = RentalService()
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

    print("Роботу завершено. До побачення!")


if __name__ == "__main__":
    main()
