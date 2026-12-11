"""День 13: демонстраційні дані для перевірки пошуку, фільтрації і сортування.

Запуск:
    python demo_data.py            # створює demo.db з демонстраційними даними
    python main.py demo.db         # меню на цій базі (пункт 7)

Файл demo.db щоразу створюється заново, тому rental.db не змінюється.
Дати рахуються від сьогоднішнього дня, тому статуси (видано, прострочено)
завжди однакові: 15 ігор, 10 клієнтів, 14 прокатів у всіх станах, 3 штрафи.
Прокати оформлюються звичайними методами сервісу (видача, повернення,
скасування, оплата штрафу), тобто з усіма бізнес-правилами.
"""

import os
import sys
from datetime import date, timedelta

from database import Database
from models import Client, Game
from services import RentalService

DEMO_PATH = "demo.db"

# назва, жанр, мін. і макс. гравців, вік від, ціна за день, примірників
GAMES = [
    ("Каркасон", "Стратегія", 2, 5, 7, 60.0, 2),
    ("Катан", "Стратегія", 3, 4, 10, 80.0, 2),
    ("Діксіт", "Вечірка", 3, 8, 8, 50.0, 1),
    ("Кодові імена", "Вечірка", 2, 8, 10, 45.0, 2),
    ("Uno", "Карткова", 2, 10, 6, 30.0, 3),
    ("Свинтус", "Карткова", 2, 10, 6, 25.0, 2),
    ("Пандемія", "Кооперативна", 2, 4, 12, 75.5, 2),
    ("Квиток на потяг: Європа", "Сімейна", 2, 5, 8, 70.0, 1),
    ("Шакал", "Сімейна", 2, 4, 8, 40.0, 1),
    ("Монополія", "Економічна", 2, 6, 8, 35.0, 2),
    ("Еволюція", "Стратегія", 2, 4, 12, 55.0, 1),
    ("Мафія", "Вечірка", 6, 20, 14, 20.0, 2),
    ("Активіті", "Вечірка", 3, 16, 12, 40.0, 1),
    ("Шахи", "Класична", 2, 2, 6, 15.0, 2),
    ("Манчкін", "Карткова", 3, 6, 12, 45.0, 1),
]
INACTIVE = ["Шакал"]  # списана гра

# ПІБ, телефон, email, зареєстровано днів тому
CLIENTS = [
    ("Коваленко Олена", "+380931112233", None, 60),
    ("Іваненко Іван", "+380671234567", "ivan@example.com", 55),
    ("Петренко Петро", "+380501112233", None, 50),
    ("Бондар Тарас", "+380631234500", "taras@ukr.net", 45),
    ("Шевчук Марія", "+380671119988", "maria.shevchuk@gmail.com", 40),
    ("Ткаченко Андрій", "+380992223344", None, 30),
    ("Мельник Ірина", "+380665554433", "iryna@ukr.net", 20),
    ("Кравченко Олег", "+380731237788", None, 10),
    ("Олійник Софія", "+380681010101", "sofia@example.com", 5),
    ("Лисенко Дмитро", "+380951112200", None, 2),
]

# Події в порядку дат: (днів тому, дія, ...).
#   issue: клієнт, гра, днів прокату (номер прокату = порядок видачі, з 1)
#   return / cancel: номер прокату; pay: номер прокату зі штрафом
EVENTS = [
    (40, "issue", "Коваленко Олена", "Каркасон", 3),       # 1 повернено вчасно
    (38, "return", 1),
    (35, "issue", "Іваненко Іван", "Катан", 5),            # 2 штраф, сплачено
    (30, "issue", "Петренко Петро", "Діксіт", 2),          # 3 повернено вчасно
    (29, "return", 3),
    (28, "return", 2),
    (27, "pay", 2),
    (25, "issue", "Коваленко Олена", "Uno", 3),            # 4 штраф, сплачено
    (20, "return", 4),
    (20, "pay", 4),
    (20, "issue", "Бондар Тарас", "Пандемія", 7),          # 5 повернено вчасно
    (18, "return", 5),
    (15, "issue", "Шевчук Марія", "Кодові імена", 3),      # 6 скасовано
    (15, "cancel", 6),
    (14, "issue", "Шевчук Марія", "Катан", 5),             # 7 штраф НЕ сплачено
    (10, "issue", "Ткаченко Андрій", "Монополія", 4),      # 8 прострочено
    (8, "issue", "Іваненко Іван", "Манчкін", 5),           # 9 повернено вчасно
    (6, "return", 7),
    (5, "issue", "Мельник Ірина", "Каркасон", 7),          # 10 видано
    (4, "return", 9),
    (4, "issue", "Петренко Петро", "Пандемія", 3),         # 11 прострочено
    (3, "issue", "Мельник Ірина", "Діксіт", 3),            # 12 видано
    (2, "issue", "Кравченко Олег", "Квиток на потяг: Європа", 14),  # 13 видано
    (1, "issue", "Олійник Софія", "Еволюція", 2),          # 14 видано
]


def fill_demo_data(service, today=None):
    """Заповнює порожню базу демонстраційними даними. Повертає кількості."""
    today = today or date.today()
    db = service.db
    games = {}
    for title, genre, low, high, age, price, copies in GAMES:
        games[title] = service.add_game(Game(title, genre, low, high, age, price, copies)).id
    clients = {}
    for name, phone, email, days_ago in CLIENTS:
        client = Client(name, phone, email, registered_at=today - timedelta(days=days_ago))
        clients[name] = service.register_client(client).id

    rentals = []  # номер прокату (з 1) -> ID у базі
    for days_ago, action, *args in EVENTS:
        day = today - timedelta(days=days_ago)
        if action == "issue":
            name, title, days = args
            rentals.append(service.issue_game(clients[name], games[title], days, day).id)
        elif action == "return":
            service.return_game(rentals[args[0] - 1], day)
        elif action == "cancel":
            service.cancel_rental(rentals[args[0] - 1], day)
        elif action == "pay":
            fine = db.get_fine_by_rental(rentals[args[0] - 1])
            service.pay_fine(fine.id, day)
    for title in INACTIVE:
        service.deactivate_game(games[title])
    service.check_overdue(today)  # BR-08: статус «Прострочено» на сьогодні
    return db.counts()


def main(path=DEMO_PATH):
    if os.path.exists(path):
        os.remove(path)  # демо-база щоразу нова
    db = Database(path)
    counts = fill_demo_data(RentalService(db))
    db.close()
    print(f"Демонстраційну базу створено: {path}")
    for table, count in counts.items():
        print(f"  {table}: {count}")
    print(f"Запуск меню на цій базі: python main.py {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else DEMO_PATH)
