"""Бізнес-логіка: видача, повернення, прострочення, штрафи.

День 6: RentalService працює з об'єктами з models.py і зберігає їх
через Database (database.py). Сервіс перевіряє правила, які стосуються
кількох об'єктів одразу (BR-04 – BR-06), а правила одного об'єкта
перевіряють самі класи (Game.take_copy, Rental.close, Fine.pay ...).

День 8: редагування і видалення з перевіркою правил BR-11 – BR-13:
  update_game / delete_game / deactivate_game,
  update_client / delete_client,
  change_rental_days / cancel_rental.
Кожен метод спочатку шукає об'єкт за ID (ValueError «не знайдено»),
потім перевіряє правила і лише тоді змінює базу.

День 9: основний бізнес-процес «Видача гри» (UC-03) розбито на кроки:
  check_client_for_issue -> check_game_for_issue -> prepare_issue
  (перевірки і розрахунок, база не змінюється) -> issue_game
  (UPDATE games + INSERT rentals в одній транзакції) -> issue_summary.
Опис: docs/business-process.md.

Розрахунок штрафу винесено в окремі класи-стратегії (патерн Strategy).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, timedelta

from models import Client, Fine, Game, Rental, RentalStatus

MIN_DAYS = 1
MAX_DAYS = 14                 # BR-02
MAX_ACTIVE_RENTALS = 3        # BR-05
REGULAR_CLIENT_RETURNS = 5    # повернень вчасно, щоб стати постійним клієнтом


# ---------- дані для видачі гри (День 9) ----------

@dataclass
class IssuePlan:
    """Що буде оформлено: результат перевірок ДО збереження в базу."""

    client: Client
    game: Game
    days: int
    issue_date: date
    due_date: date
    cost: float
    active_count: int  # скільки активних прокатів у клієнта зараз


@dataclass
class IssueResult:
    """Що оформлено: дані, перечитані з бази ПІСЛЯ збереження."""

    rental: Rental
    game_title: str
    client_name: str
    game: Game          # з новим available_copies
    active_count: int   # уже разом з новим прокатом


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

    # --- редагування і видалення (День 8) ---

    def update_game(self, game_id, title, genre, min_players, max_players,
                    age_limit, price_per_day, total_copies):
        """FR-04, BR-13. Змінити дані гри. Повертає гру з бази після зміни."""
        game = self._get_game(game_id)
        rented = game.rented_copies()
        if total_copies < rented:  # BR-13
            raise ValueError(
                f"Зараз видано {rented} прим., менше примірників зробити не можна")
        game.title, game.genre = title, genre
        game.min_players, game.max_players = min_players, max_players
        game.age_limit, game.price_per_day = age_limit, price_per_day
        game.total_copies = total_copies
        game.available_copies = total_copies - rented  # видані лишаються виданими
        game.validate()
        self.db.update_game(game)
        return self.db.get_game(game_id)

    def game_delete_check(self, game_id):
        """BR-12: що можна зробити з грою. Повертає "delete" або "deactivate".

        ValueError, якщо гру не знайдено або вона зараз у прокаті.
        """
        game = self._get_game(game_id)
        if game.rented_copies() > 0 or self.db.list_rentals(
                game_id=game_id,
                statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE]):
            raise ValueError("Неможливо видалити: гра зараз у прокаті")
        if self.db.count_rentals(game_id=game_id) > 0:
            return "deactivate"  # є історія: тільки списати
        return "delete"

    def delete_game(self, game_id):
        """FR-05, BR-12. Видалити гру, яку ніколи не видавали."""
        if self.game_delete_check(game_id) != "delete":
            raise ValueError("Неможливо видалити: гру вже видавали, її можна "
                             "тільки списати (щоб зберегти історію прокатів)")
        self.db.delete_game(game_id)

    def deactivate_game(self, game_id):
        """FR-05, BR-12. Списати гру (is_active = 0), історія прокатів лишається."""
        game = self._get_game(game_id)
        if not game.is_active:
            raise ValueError(f"Гру «{game.title}» уже списано")
        game.deactivate()  # помилка, якщо є видані примірники
        self.db.update_game(game)
        return game

    def update_client(self, client_id, full_name, phone, email):
        """FR-08. Змінити ПІБ, телефон, email. Повертає клієнта з бази."""
        client = self._get_client(client_id)
        client.full_name, client.phone, client.email = full_name, phone, email or None
        client.validate()
        self.db.update_client(client)  # дубль телефону -> ValueError з БД
        return self.db.get_client(client_id)

    def client_delete_check(self, client_id):
        """BR-11. Повертає кількість прокатів клієнта (вони видаляться разом з ним).

        ValueError, якщо клієнта не знайдено, є активні прокати або борг.
        """
        self._get_client(client_id)
        active = self.db.list_rentals(
            client_id=client_id,
            statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE])
        if active:
            raise ValueError(
                f"Неможливо видалити: у клієнта {len(active)} активн. прокат(и)")
        if self.db.list_fines(client_id=client_id, only_unpaid=True):
            raise ValueError("Неможливо видалити: у клієнта є несплачені штрафи")
        return self.db.count_rentals(client_id=client_id)

    def delete_client(self, client_id):
        """FR-09, BR-11. Видалити клієнта разом із завершеними прокатами і штрафами.

        Повертає (скільки прокатів, скільки штрафів видалено).
        """
        self.client_delete_check(client_id)
        with self.db.transaction():  # fines -> rentals -> clients разом
            removed = self.db.delete_client_history(client_id)
            self.db.delete_client(client_id)
        return removed

    def change_rental_days(self, rental_id, days, today=None):
        """Змінити строк прокату «Видано»: нова дата повернення і вартість."""
        if not MIN_DAYS <= days <= MAX_DAYS:  # BR-02
            raise ValueError(f"Строк прокату від {MIN_DAYS} до {MAX_DAYS} днів")
        self.check_overdue(today)
        rental = self._get_rental(rental_id)
        if rental.status != RentalStatus.ISSUED:
            raise ValueError(
                f"Змінити строк можна тільки прокату «{RentalStatus.ISSUED}», "
                f"а цей «{rental.status}»")
        game = self._get_game(rental.game_id)
        rental.due_date = rental.issue_date + timedelta(days=days)  # BR-02
        rental.cost = round(game.price_per_day * days, 2)          # BR-03
        self.db.update_rental(rental)
        self.check_overdue(today)  # якщо новий строк уже минув
        return self.db.get_rental(rental_id)

    def cancel_rental(self, rental_id, today=None):
        """Анулювати помилкову видачу: DELETE прокату + примірник назад у games.

        Дозволено тільки для прокату «Видано» (без прострочення і штрафу).
        """
        self.check_overdue(today)
        rental = self._get_rental(rental_id)
        if rental.status != RentalStatus.ISSUED:
            raise ValueError(
                f"Анулювати можна тільки прокат «{RentalStatus.ISSUED}», "
                f"а цей «{rental.status}»")
        game = self._get_game(rental.game_id)
        game.return_copy()
        with self.db.transaction():  # rentals + games разом
            self.db.delete_rental(rental_id)
            self.db.update_game(game)
        return game

    # --- видача: основний бізнес-процес (День 9) ---

    def active_rentals(self, client_id):
        """Прокати клієнта, які ще не закриті («Видано» або «Прострочено»)."""
        return self.db.list_rentals(
            client_id=client_id,
            statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE])

    def can_client_rent(self, client_id):
        """BR-04, BR-05: ValueError з причиною, якщо клієнту не можна видавати.

        Повертає список активних прокатів клієнта (щоб показати «N з 3»).
        """
        self._get_client(client_id)
        active = self.active_rentals(client_id)
        if any(r.status == RentalStatus.OVERDUE for r in active):
            raise ValueError("Відмова: у клієнта є прострочений прокат")  # BR-04
        unpaid = self.db.list_fines(client_id=client_id, only_unpaid=True)
        if unpaid:  # BR-04
            total = sum(f.amount for f in unpaid)
            raise ValueError(f"Відмова: у клієнта є несплачений штраф {total:.2f} грн")
        if len(active) >= MAX_ACTIVE_RENTALS:  # BR-05
            raise ValueError(
                f"Відмова: у клієнта вже {MAX_ACTIVE_RENTALS} активні прокати")
        return active

    def check_client_for_issue(self, client_id, today=None):
        """Крок 1 видачі (UC-10): клієнт існує і має право на прокат.

        Спершу оновлює прострочення (BR-08), щоб BR-04 бачило свіжі статуси.
        Повертає (Client, кількість активних прокатів).
        """
        self.check_overdue(today or date.today())
        client = self._get_client(client_id)
        active = self.can_client_rent(client_id)
        return client, len(active)

    def check_game_for_issue(self, client_id, game_id):
        """Крок 2 видачі: гру можна видати саме цьому клієнту.

        BR-01: гра активна і має вільний примірник; BR-06: клієнт не має
        цієї гри на руках. Повертає Game.
        """
        game = self._get_game(game_id)
        if not game.is_active:
            raise ValueError(f"Гру «{game.title}» списано")
        if game.available_copies <= 0:
            raise ValueError(f"Немає вільних примірників гри «{game.title}»")
        same_game = self.db.list_rentals(
            client_id=client_id, game_id=game_id,
            statuses=[RentalStatus.ISSUED, RentalStatus.OVERDUE])
        if same_game:  # BR-06
            raise ValueError(f"Клієнт ще не повернув цю гру («{game.title}»)")
        return game

    def prepare_issue(self, client_id, game_id, days, issue_date=None):
        """Перевірити всі правила і порахувати прокат, НЕ змінюючи базу.

        Повертає IssuePlan: що саме буде оформлено (для підтвердження).
        ValueError з причиною, якщо порушено бізнес-правило.
        """
        issue_date = issue_date or date.today()
        if not MIN_DAYS <= days <= MAX_DAYS:  # BR-02
            raise ValueError(f"Строк прокату від {MIN_DAYS} до {MAX_DAYS} днів")
        client, active_count = self.check_client_for_issue(client_id, issue_date)
        game = self.check_game_for_issue(client_id, game_id)
        return IssuePlan(
            client=client, game=game, days=days, issue_date=issue_date,
            due_date=issue_date + timedelta(days=days),       # BR-02
            cost=round(game.price_per_day * days, 2),          # BR-03
            active_count=active_count,
        )

    def issue_game(self, client_id, game_id, days, issue_date=None):
        """UC-03. Видати гру клієнту на days днів. Повертає новий Rental.

        Перевірки виконуються ще раз безпосередньо перед збереженням
        (дані могли змінитися, поки адміністратор підтверджував).
        Зміни у двох таблицях робляться в ОДНІЙ транзакції:
          1) UPDATE games: available_copies - 1 (тільки якщо гра активна
             і примірник ще є: умова прямо в WHERE);
          2) INSERT INTO rentals: новий прокат зі статусом «Видано».
        Якщо будь-який крок не вдався, ROLLBACK: база не змінюється.
        """
        plan = self.prepare_issue(client_id, game_id, days, issue_date)
        rental = Rental(
            game_id=plan.game.id, client_id=plan.client.id,
            issue_date=plan.issue_date, due_date=plan.due_date, cost=plan.cost,
        )
        with self.db.transaction():  # games + rentals разом
            if self.db.take_game_copy(plan.game.id) != 1:  # BR-01 на рівні БД
                raise ValueError(
                    f"Немає вільних примірників гри «{plan.game.title}»")
            self.db.add_rental(rental)
        return rental

    def issue_summary(self, rental_id):
        """Результат видачі, прочитаний з бази після збереження.

        Повертає IssueResult: прокат, назва гри, ПІБ, гра з новим залишком
        примірників і кількість активних прокатів клієнта.
        """
        rows = self.db.rental_details(rental_id=rental_id)
        if not rows:
            raise ValueError(f"Прокат з ID {rental_id} не знайдено")
        rental, game_title, client_name = rows[0]
        return IssueResult(
            rental=rental, game_title=game_title, client_name=client_name,
            game=self._get_game(rental.game_id),
            active_count=len(self.active_rentals(rental.client_id)),
        )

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
