"""Бізнес-логіка: видача, повернення, прострочення, штрафи.

День 6: RentalService працює з об'єктами з models.py і зберігає їх
через Database (database.py). Сервіс перевіряє правила, які стосуються
кількох об'єктів одразу (BR-04 – BR-06), а правила одного об'єкта
перевіряють самі класи (Game.take_copy, Rental.close, Fine.pay ...).

Розрахунок штрафу винесено в окремі класи-стратегії (патерн Strategy).
"""

from abc import ABC, abstractmethod
from datetime import date, timedelta

from models import Client, Fine, Game, Rental, RentalStatus

MIN_DAYS = 1
MAX_DAYS = 14                 # BR-02
MAX_ACTIVE_RENTALS = 3        # BR-05
REGULAR_CLIENT_RETURNS = 5    # повернень вчасно, щоб стати постійним клієнтом


# ---------- стратегії розрахунку штрафу (BR-09) ----------

class FineStrategy(ABC):
    """Інтерфейс: як рахувати штраф за прострочення."""

    @abstractmethod
    def calculate(self, price_per_day, days_overdue):
        """Повертає суму штрафу в гривнях."""


class StandardFineStrategy(FineStrategy):
    """Стандартний тариф: днів × 50% ціни за день."""

    RATE = 0.5

    def calculate(self, price_per_day, days_overdue):
        return round(days_overdue * price_per_day * self.RATE, 2)


class RegularClientFineStrategy(FineStrategy):
    """Пільговий тариф для постійних клієнтів: днів × 25% ціни за день."""

    RATE = 0.25

    def calculate(self, price_per_day, days_overdue):
        return round(days_overdue * price_per_day * self.RATE, 2)


# ---------- сервіс ----------

class RentalService:
    """Сценарії прокату. Зберігає дані тільки через self.db."""

    def __init__(self, db, fine_strategy=None,
                 regular_strategy=None):
        self.db = db
        self.fine_strategy = fine_strategy or StandardFineStrategy()
        self.regular_strategy = regular_strategy or RegularClientFineStrategy()

    # --- довідники ---

    def add_game(self, game: Game):
        game.validate()
        return self.db.add_game(game)

    def register_client(self, client: Client):
        client.validate()
        return self.db.add_client(client)  # унікальність телефону перевіряє БД

    def _get_game(self, game_id):
        game = self.db.get_game(game_id)
        if game is None:
            raise ValueError(f"Гру з ID {game_id} не знайдено")
        return game

    def _get_client(self, client_id):
        client = self.db.get_client(client_id)
        if client is None:
            raise ValueError(f"Клієнта з ID {client_id} не знайдено")
        return client

    def _get_rental(self, rental_id):
        rental = self.db.get_rental(rental_id)
        if rental is None:
            raise ValueError(f"Прокат з ID {rental_id} не знайдено")
        return rental

    # --- видача ---

    def can_client_rent(self, client_id):
        """BR-04, BR-05: ValueError з причиною, якщо клієнту не можна видавати."""
        self._get_client(client_id)
        active = self.db.list_rentals(
            client_id=client_id,
            statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE])
        if any(r.status == RentalStatus.OVERDUE for r in active):
            raise ValueError("Відмова: у клієнта є прострочений прокат")
        if self.db.list_fines(client_id=client_id, only_unpaid=True):
            raise ValueError("Відмова: у клієнта є несплачений штраф")
        if len(active) >= MAX_ACTIVE_RENTALS:
            raise ValueError(
                f"Відмова: у клієнта вже {MAX_ACTIVE_RENTALS} активні прокати")

    def issue_game(self, client_id, game_id, days, issue_date=None):
        """UC-03. Видати гру клієнту на days днів. Повертає новий Rental."""
        issue_date = issue_date or date.today()
        if not MIN_DAYS <= days <= MAX_DAYS:
            raise ValueError(f"Строк прокату від {MIN_DAYS} до {MAX_DAYS} днів")
        self.check_overdue(issue_date)  # щоб BR-04 бачило свіжі статуси
        self.can_client_rent(client_id)
        game = self._get_game(game_id)
        same_game = self.db.list_rentals(
            client_id=client_id, game_id=game_id,
            statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE])
        if same_game:  # BR-06
            raise ValueError("Клієнт ще не повернув цю гру")

        game.take_copy()  # BR-01: помилка, якщо гру списано або немає примірників
        rental = Rental(
            game_id=game.id, client_id=client_id,
            issue_date=issue_date,
            due_date=issue_date + timedelta(days=days),      # BR-02
            cost=round(game.price_per_day * days, 2),       # BR-03
        )
        with self.db.transaction():  # rentals + games разом
            self.db.add_rental(rental)
            self.db.update_game(game)
        return rental

    # --- повернення і штрафи ---

    def is_regular_client(self, client_id):
        """Постійний клієнт: 5+ повернень без запізнення."""
        returned = self.db.list_rentals(client_id=client_id,
                                        statuses=[RentalStatus.RETURNED])
        on_time = [r for r in returned if r.return_date <= r.due_date]
        return len(on_time) >= REGULAR_CLIENT_RETURNS

    def _strategy_for(self, client_id):
        if self.is_regular_client(client_id):
            return self.regular_strategy
        return self.fine_strategy

    def return_game(self, rental_id, return_date=None):
        """UC-04. Повернути гру. Повертає Fine при запізненні або None."""
        return_date = return_date or date.today()
        rental = self._get_rental(rental_id)
        game = self._get_game(rental.game_id)
        strategy = self._strategy_for(rental.client_id)  # до закриття прокату

        rental.close(return_date)  # BR-07, BR-10
        game.return_copy()

        fine = None
        days = rental.days_overdue(return_date)
        if days > 0:  # BR-09
            fine = Fine(rental_id=rental.id, days_overdue=days,
                        amount=strategy.calculate(game.price_per_day, days))
        with self.db.transaction():  # rentals + games + fines разом
            self.db.update_rental(rental)
            self.db.update_game(game)
            if fine:
                self.db.add_fine(fine)
        return fine

    def check_overdue(self, today=None):
        """BR-08: позначити прострочені прокати. Повертає, скільки змінено."""
        today = today or date.today()
        changed = 0
        with self.db.transaction():
            for rental in self.db.list_rentals(statuses=[RentalStatus.ISSUED]):
                if rental.mark_overdue(today):
                    self.db.update_rental(rental)
                    changed += 1
        return changed

    def overdue_rentals(self, today=None):
        self.check_overdue(today)
        return self.db.list_rentals(statuses=[RentalStatus.OVERDUE])

    def pay_fine(self, fine_id):
        """UC-06. Сплатити штраф."""
        fine = self.db.get_fine(fine_id)
        if fine is None:
            raise ValueError(f"Штраф з ID {fine_id} не знайдено")
        fine.pay()
        self.db.update_fine(fine)
        return fine

    def client_history(self, client_id):
        """UC-08. Усі прокати клієнта."""
        self._get_client(client_id)
        return self.db.list_rentals(client_id=client_id)
