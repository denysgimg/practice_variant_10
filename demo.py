"""День 6: приклади об'єктів і перевірка методів.

Запуск: python demo.py
Використовує базу в пам'яті (:memory:), тому файл rental.db не змінюється.
"""

from datetime import date

from database import Database
from models import Client, Fine, Game, Rental, RentalStatus
from services import RentalService


def section(title):
    print()
    print(f"=== {title} ===")


def try_call(description, func, *args):
    """Викликає func і показує або результат, або текст помилки."""
    try:
        result = func(*args)
        print(f"  {description}: OK{'' if result is None else f' -> {result}'}")
    except ValueError as error:
        print(f"  {description}: помилка -> {error}")


def demo_objects():
    section("1. Створення об'єктів і __str__")
    game = Game("Каркасон", "Стратегія", 2, 5, 7, 60.0, total_copies=2, id=1)
    client = Client("Іваненко Іван", "+380671234567", "ivan@example.com", id=1)
    rental = Rental(game_id=1, client_id=1, issue_date=date(2026, 11, 20),
                    due_date=date(2026, 11, 23), cost=180.0, id=1)
    fine = Fine(rental_id=1, days_overdue=2, amount=60.0, id=1)
    for obj in (game, client, rental, fine):
        print(" ", obj)

    section("2. Методи Game")
    print("  is_available():", game.is_available())
    print("  suits_players(4):", game.suits_players(4))
    print("  suits_players(6):", game.suits_players(6))
    game.take_copy()
    game.take_copy()
    print("  після 2 × take_copy():", game)
    try_call("третій take_copy()", game.take_copy)
    try_call("deactivate() з виданими примірниками", game.deactivate)
    game.return_copy()
    game.return_copy()
    game.deactivate()
    print("  після повернення і deactivate():", game)

    section("3. Перевірка даних validate()")
    try_call("правильна гра", Game("Uno", "Карткова", 2, 10, 6, 30, 3).validate)
    try_call("мін. гравців > макс.", Game("Uno", "Карткова", 5, 2, 6, 30, 3).validate)
    try_call("від'ємна ціна", Game("Uno", "Карткова", 2, 4, 6, -5, 3).validate)
    try_call("правильний клієнт", client.validate)
    try_call("телефон 0671234567", Client("Петренко Петро", "0671234567").validate)
    try_call("email без @", Client("Петренко Петро", "+380501112233", "petro.ua").validate)
    try_call("порожнє ПІБ", Client("  ", "+380501112233").validate)

    section("4. Статуси прокату Rental")
    print("  is_active():", rental.is_active())
    print("  days_overdue(2026-11-25):", rental.days_overdue(date(2026, 11, 25)))
    print("  mark_overdue(2026-11-22):", rental.mark_overdue(date(2026, 11, 22)))
    print("  mark_overdue(2026-11-25):", rental.mark_overdue(date(2026, 11, 25)))
    print("  статус:", rental.status)
    try_call("close(2026-11-19) раніше видачі", rental.close, date(2026, 11, 19))
    rental.close(date(2026, 11, 25))
    print("  після close():", rental)
    try_call("повторне повернення", rental.close, date(2026, 11, 26))
    print("  RETURNED.can_change_to(ISSUED):",
          RentalStatus.RETURNED.can_change_to(RentalStatus.ISSUED))

    section("5. Штраф Fine")
    fine.pay()
    print(" ", fine)
    try_call("повторна оплата", fine.pay)


def demo_service():
    section("6. Зв'язки між об'єктами: RentalService + Database (:memory:)")
    db = Database(":memory:")
    service = RentalService(db)

    game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 1))
    client = service.register_client(Client("Коваленко Олена", "+380931112233"))
    other = service.register_client(Client("Шевчук Андрій", "+380502223344"))
    print("  гра:", game)
    print("  клієнт:", client)
    try_call("клієнт з тим самим телефоном", service.register_client,
             Client("Дубль", "+380931112233"))

    rental = service.issue_game(client.id, game.id, 3, date(2026, 11, 20))
    print("  видано:", rental)
    print("  гра після видачі:", db.get_game(game.id))
    try_call("видати другому клієнту (0 примірників)",
             service.issue_game, other.id, game.id, 2, date(2026, 11, 20))
    try_call("строк 20 днів", service.issue_game, other.id, game.id, 20)

    print("  check_overdue(2026-11-25):", service.check_overdue(date(2026, 11, 25)))
    print("  прокат:", db.get_rental(rental.id))

    fine = service.return_game(rental.id, date(2026, 11, 25))
    print("  повернено, штраф:", fine)
    print("  гра після повернення:", db.get_game(game.id))
    try_call("видати боржнику", service.issue_game, client.id, game.id, 2,
             date(2026, 11, 26))
    service.pay_fine(fine.id)
    print("  після оплати:", db.get_fine(fine.id))
    try_call("видати після оплати", service.issue_game, client.id, game.id, 2,
             date(2026, 11, 26))

    print("  історія клієнта:")
    for r in service.client_history(client.id):
        print("   ", r)
    db.close()


if __name__ == "__main__":
    demo_objects()
    demo_service()
