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

День 10: завершення бізнес-процесу і контроль результатів.
  Повернення (UC-04): check_rental_for_return -> prepare_return (план:
  прострочення і штраф, база не змінюється) -> return_game (rentals +
  games + fines + operations в одній транзакції) -> return_summary.
  Скасування помилкової видачі за правилом BR-20: cancel_rental
  (статус «Скасовано», запис прокату лишається).
  Сплата штрафу: pay_fine. Кожна зміна прокату пишеться в таблицю
  operations (історія операцій) у тій самій транзакції.
  Повторне завершення неможливе: перевірка в сервісі + умова на статус
  прямо в UPDATE (finish_rental, mark_fine_paid).
Перевірка результатів: docs/business-check.md.

День 11: стани прокату як скінченний автомат (docs/states.md).
  rental_state: поточний стан, куди можна і куди не можна перейти (з
  причиною), історія змін стану з таблиці operations.
  check_state_change -> change_state: перехід у вибраний стан. Спершу
  таблиця переходів (InvalidTransition), потім бізнес-правила (BR-08,
  BR-20), і лише тоді звичайна операція: повернення або скасування.

День 13: пошук, фільтрація і сортування (docs/search-check.md).
  search_games, search_clients, search_rentals, quick_search: перевірка
  умов (текст до 50 символів, межі чисел, порядок дат), оновлення
  прострочень (BR-08), щоб фільтр за станом бачив актуальні статуси,
  і виклик SQL-запиту з database.py (find_games, find_clients,
  find_rentals). Порожня умова означає «не фільтрувати».

День 14: патерн Strategy для розрахунку штрафу (docs/design-pattern.md).
  Стратегії (алгоритми розрахунку) лежать у fine_strategies.py, а
  RentalService є контекстом: тримає поточну стратегію (тариф, який
  вибрав адміністратор, зберігається в таблиці settings), для
  постійного клієнта бере пільгову, якщо вона не дорожча, і викликає
  strategy.calculate(). Формули тут немає, тому новий тариф не змінює
  ні повернення, ні цей клас.
  fine_tariffs / set_fine_tariff: перелік і зміна тарифу,
  choose_fine_strategy: вибір стратегії для клієнта,
  compare_fines: сума за кожним тарифом (калькулятор),
  fine_preview: скільки заплатить клієнт, якщо поверне гру сьогодні.

День 15: рефакторинг та інтеграційна перевірка (docs/integration-check.md).
  * RentalService став єдиною точкою входу для меню: main.py більше не
    звертається до service.db, а читає дані методами сервісу (get_game,
    list_games, rental_rows, active_rental_rows, unpaid_fines ...).
  * Сервіс не імпортує database.py: межі SEARCH_MAX_LEN і
    MAX_ACTIVE_RENTALS тепер у models.py. Сервіс знає лише інтерфейс
    сховища (об'єкт db з методами get_*/list_*/add_*), тому працює і з
    підставною реалізацією без SQLite (tests/test_integration.py).
  * Бізнес-розрахунки, які були в меню, перенесено сюди: борг клієнта
    (unpaid_total), підсумок оплати (payment_summary), картка клієнта
    (client_summary).
  * Повтори «знайти прокат з назвою гри і ПІБ або помилка» (3 рази) і
    «сума несплачених штрафів» (3 рази) винесено в _rental_row і
    unpaid_total; список статусів [ISSUED, OVERDUE] замінено на ACTIVE.
  * Нові сценарії для пунктів меню, які були заглушками:
    overdue_report (5. Прострочені прокати) і statistics (9. Статистика).
"""

from dataclasses import dataclass
from datetime import date, timedelta

from fine_strategies import (  # noqa: F401 - класи стратегій доступні й звідси
    BASE_TARIFFS, DEFAULT_TARIFF, FINE_STRATEGIES, CappedFineStrategy,
    FineStrategy, GraceDayFineStrategy, RegularClientFineStrategy,
    StandardFineStrategy, make_fine_strategy)
from models import (MAX_ACTIVE_RENTALS, MAX_PLAYERS_LIMIT, PRICE_MAX,
                    SEARCH_MAX_LEN, Client, Fine, Game, InvalidTransition,
                    Operation, OperationType, Rental, RentalStatus, check_text,
                    event_for, forbidden_reason)

MIN_DAYS = 1
MAX_DAYS = 14                 # BR-02
# MAX_ACTIVE_RENTALS (BR-05) з Дня 15 визначено в models.py, імпортовано вище
REGULAR_CLIENT_RETURNS = 5    # повернень вчасно, щоб стати постійним клієнтом
CANCEL_PERIOD_DAYS = 1        # BR-20: скасувати можна в день видачі або наступного дня
ACTIVE = (RentalStatus.ISSUED, RentalStatus.OVERDUE)  # прокат ще не завершено
MAX_PLAYER_AGE = 99           # День 13: фільтр «вік гравця»
TARIFF_SETTING = "fine_tariff"  # День 14: ключ у таблиці settings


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


# ---------- дані для повернення гри (День 10) ----------

@dataclass
class ReturnPlan:
    """Що буде оформлено при поверненні: результат перевірок ДО збереження."""

    rental: Rental
    game: Game
    client: Client
    return_date: date
    days_overdue: int
    fine_amount: float   # 0, якщо повернено вчасно
    tariff: str          # назва тарифу штрафу


@dataclass
class ReturnResult:
    """Що оформлено: дані, перечитані з бази ПІСЛЯ повернення."""

    rental: Rental
    game_title: str
    client_name: str
    game: Game            # з новим available_copies
    fine: object          # Fine або None
    active_count: int     # активних прокатів клієнта після повернення
    unpaid_total: float   # несплачені штрафи клієнта, грн


# ---------- стан прокату (День 11) ----------

@dataclass
class TransitionOption:
    """Один можливий перехід з поточного стану."""

    target: RentalStatus
    allowed: bool   # можна виконати зараз (таблиця переходів + бізнес-правила)
    reason: str     # як виконати, або чому не можна
    in_table: bool = True  # False: перехід заборонено таблицею переходів


@dataclass
class RentalState:
    """Поточний стан прокату, переходи з нього та історія станів."""

    rental: Rental
    game_title: str
    client_name: str
    since: date                 # коли прокат перейшов у поточний стан
    options: list               # [TransitionOption] для всіх інших станів
    history: list               # [Operation], де змінювався стан


# ---------- дані для тарифів штрафу (День 14) ----------

@dataclass
class TariffInfo:
    """Тариф у списку: стратегія і чи вона зараз основна."""

    strategy: FineStrategy
    is_current: bool
    selectable: bool     # чи можна зробити основним (пільговий: ні)


@dataclass
class FineOption:
    """Скільки був би штраф за одним тарифом."""

    strategy: FineStrategy
    amount: float
    is_current: bool     # основний тариф
    is_applied: bool     # саме його вибере сервіс для цього клієнта


@dataclass
class FinePreview:
    """Штраф за прокатом, якщо гру повернуть on_date (база не змінюється)."""

    rental: Rental
    game: Game
    client: Client
    on_date: date
    days_overdue: int
    is_regular: bool
    strategy: FineStrategy   # стратегія, яку вибрав контекст
    amount: float
    options: list            # [FineOption] для всіх тарифів


# ---------- звіти (День 15) ----------

@dataclass
class ClientSummary:
    """Картка клієнта: скільки прокатів усього, на руках і борг."""

    client: Client
    rentals_count: int
    active_count: int
    unpaid_total: float


@dataclass
class PaymentResult:
    """Що стало після оплати штрафу: дані, перечитані з бази."""

    fine: Fine
    client_name: str
    unpaid_left: float   # скільки ще винен клієнт


@dataclass
class OverdueItem:
    """Прострочений прокат і штраф, якщо гру повернуть сьогодні."""

    rental: Rental
    game_title: str
    client: Client
    days_overdue: int
    fine_amount: float
    tariff: str


@dataclass
class Statistics:
    """Зведені показники для пункту меню 9."""

    on_date: date
    game_titles: int
    active_titles: int
    copies: int
    rented_copies: int
    clients: int
    rentals_by_status: dict   # {RentalStatus: кількість}
    revenue: float            # вартість прокатів без скасованих
    fines_count: int
    fines_total: float
    fines_paid: float
    overdue_fines_expected: float  # якщо всі прострочені повернуть сьогодні
    top_games: list           # [(назва, кількість прокатів)]

    @property
    def rentals_total(self):
        return sum(self.rentals_by_status.values())

    @property
    def fines_unpaid(self):
        return round(self.fines_total - self.fines_paid, 2)


# ---------- сервіс ----------

class RentalService:
    """Сценарії прокату. Зберігає дані тільки через self.db."""

    def __init__(self, db, fine_strategy=None,
                 regular_strategy=None):
        """fine_strategy: основний тариф. Якщо не передано, береться тариф,
        збережений у базі (таблиця settings), або стандартний."""
        self.db = db
        self.fine_strategy = fine_strategy or self._saved_strategy()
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

    def _rental_row(self, rental_id):
        """(Rental, назва гри, ПІБ клієнта) або ValueError «не знайдено»."""
        rows = self.db.rental_details(rental_id=rental_id)
        if not rows:
            raise ValueError(f"Прокат з ID {rental_id} не знайдено")
        return rows[0]

    # --- читання даних для меню (День 15: меню не звертається до db) ---

    def get_game(self, game_id):
        """Гра або None (меню саме пише «не знайдено»)."""
        return self.db.get_game(game_id)

    def get_client(self, client_id):
        return self.db.get_client(client_id)

    def get_rental(self, rental_id):
        return self.db.get_rental(rental_id)

    def get_fine(self, fine_id):
        return self.db.get_fine(fine_id)

    def list_games(self, only_available=False):
        """Каталог за ID. only_available: лише ті, що можна видати зараз."""
        games = self.db.list_games(order_by="id")
        return [g for g in games if g.is_available()] if only_available else games

    def list_clients(self):
        return self.db.list_clients(order_by="id")

    def list_genres(self):
        return self.db.list_genres()

    def find_client_by_phone(self, phone):
        return self.db.get_client_by_phone(phone)

    def count_game_rentals(self, game_id):
        return self.db.count_rentals(game_id=game_id)

    def rental_rows(self, rental_id=None, client_id=None):
        """[(Rental, назва гри, ПІБ клієнта)]: усі, один прокат або клієнта."""
        return self.db.rental_details(rental_id=rental_id, client_id=client_id)

    def active_rental_rows(self, today=None):
        """Видані й прострочені прокати зі свіжими статусами (BR-08)."""
        self.check_overdue(today)
        return [row for row in self.db.rental_details() if row[0].status in ACTIVE]

    def unpaid_fines(self, client_id=None):
        return self.db.list_fines(client_id=client_id, only_unpaid=True)

    def unpaid_total(self, client_id):
        """Сума несплачених штрафів клієнта, грн (BR-04)."""
        return round(sum(f.amount for f in self.unpaid_fines(client_id)), 2)

    def client_summary(self, client_id):
        """Картка клієнта: прокатів усього, на руках, борг."""
        client = self._get_client(client_id)
        rentals = self.db.list_rentals(client_id=client_id)
        return ClientSummary(client, len(rentals),
                             sum(1 for r in rentals if r.is_active()),
                             self.unpaid_total(client_id))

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
        old_days = (rental.due_date - rental.issue_date).days
        old_cost = rental.cost
        rental.due_date = rental.issue_date + timedelta(days=days)  # BR-02
        rental.cost = round(game.price_per_day * days, 2)          # BR-03
        with self.db.transaction():  # rentals + operations разом
            self.db.update_rental(rental)
            self.db.add_operation(Operation(
                rental.id, OperationType.EXTEND, today or date.today(),
                status_from=rental.status, status_to=rental.status,
                amount=round(rental.cost - old_cost, 2),
                note=f"строк {old_days} → {days} дн., вартість "
                     f"{old_cost:.2f} → {rental.cost:.2f} грн"))
        self.check_overdue(today)  # якщо новий строк уже минув
        return self.db.get_rental(rental_id)

    def check_rental_for_cancel(self, rental_id, today=None):
        """BR-20: чи можна скасувати прокат. Повертає Rental або ValueError.

        Скасувати (помилкова видача, клієнт одразу відмовився) можна тільки
        прокат «Видано» і не пізніше ніж через CANCEL_PERIOD_DAYS день після
        видачі. Прострочений або давній прокат закривається тільки поверненням.
        """
        today = today or date.today()
        self.check_overdue(today)
        rental = self._get_rental(rental_id)
        if rental.status == RentalStatus.CANCELLED:
            raise ValueError(f"Прокат {rental_id} уже скасовано, "
                             f"повторне скасування неможливе")
        if rental.status != RentalStatus.ISSUED:
            hint = (" Гру вже повернено." if rental.status == RentalStatus.RETURNED
                    else " Оформіть повернення (головне меню → 4).")
            raise ValueError(
                f"Скасувати можна тільки прокат «{RentalStatus.ISSUED}», "
                f"а цей «{rental.status}».{hint}")
        if (today - rental.issue_date).days > CANCEL_PERIOD_DAYS:
            raise ValueError(
                f"Скасувати можна лише в день видачі або наступного дня "
                f"(видано {rental.issue_date.isoformat()}). "
                f"Оформіть повернення (головне меню → 4)")
        return rental

    def cancel_rental(self, rental_id, today=None):
        """Скасувати помилкову видачу (BR-20). Повертає гру з новим залишком.

        В одній транзакції: статус прокату «Скасовано» (UPDATE з умовою
        status = 'ISSUED'), примірник назад у games, запис в operations.
        Запис прокату НЕ видаляється: історія зберігається.
        """
        today = today or date.today()
        rental = self.check_rental_for_cancel(rental_id, today)
        old_status = rental.status
        rental.cancel()  # BR-10: ISSUED -> CANCELLED
        with self.db.transaction():  # rentals + games + operations разом
            if self.db.finish_rental(rental, [RentalStatus.ISSUED]) != 1:
                raise ValueError(f"Прокат {rental_id} уже завершено іншою операцією")
            if self.db.return_game_copy(rental.game_id) != 1:
                raise ValueError("Усі примірники гри вже на місці, дані не узгоджені")
            self.db.add_operation(Operation(
                rental.id, OperationType.CANCEL, today,
                status_from=old_status, status_to=rental.status,
                amount=rental.cost,
                note=f"помилкова видача, повернути клієнту {rental.cost:.2f} грн"))
        return self._get_game(rental.game_id)

    # --- видача: основний бізнес-процес (День 9) ---

    def active_rentals(self, client_id):
        """Прокати клієнта, які ще не закриті («Видано» або «Прострочено»)."""
        return self.db.list_rentals(client_id=client_id, statuses=ACTIVE)

    def can_client_rent(self, client_id):
        """BR-04, BR-05: ValueError з причиною, якщо клієнту не можна видавати.

        Повертає список активних прокатів клієнта (щоб показати «N з 3»).
        """
        self._get_client(client_id)
        active = self.active_rentals(client_id)
        if any(r.status == RentalStatus.OVERDUE for r in active):
            raise ValueError("Відмова: у клієнта є прострочений прокат")  # BR-04
        unpaid = self.unpaid_total(client_id)
        if unpaid:  # BR-04
            raise ValueError(f"Відмова: у клієнта є несплачений штраф {unpaid:.2f} грн")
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
            client_id=client_id, game_id=game_id, statuses=ACTIVE)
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
        with self.db.transaction():  # games + rentals + operations разом
            if self.db.take_game_copy(plan.game.id) != 1:  # BR-01 на рівні БД
                raise ValueError(
                    f"Немає вільних примірників гри «{plan.game.title}»")
            self.db.add_rental(rental)
            self.db.add_operation(Operation(  # День 10: історія
                rental.id, OperationType.ISSUE, plan.issue_date,
                status_to=rental.status, amount=rental.cost,
                note=f"{plan.days} дн., повернути до {plan.due_date.isoformat()}"))
        return rental

    def issue_summary(self, rental_id):
        """Результат видачі, прочитаний з бази після збереження.

        Повертає IssueResult: прокат, назва гри, ПІБ, гра з новим залишком
        примірників і кількість активних прокатів клієнта.
        """
        rental, game_title, client_name = self._rental_row(rental_id)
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

    # --- тарифи штрафу: контекст патерна Strategy (День 14) ---

    def _saved_strategy(self):
        """Тариф із таблиці settings. Немає або невідомий код: стандартний."""
        code = self.db.get_setting(TARIFF_SETTING, DEFAULT_TARIFF)
        if code not in BASE_TARIFFS:
            code = DEFAULT_TARIFF
        return make_fine_strategy(code)

    def fine_tariffs(self):
        """Усі тарифи: [TariffInfo], основний позначено is_current."""
        return [TariffInfo(strategy=cls(),
                           is_current=code == self.fine_strategy.CODE,
                           selectable=code in BASE_TARIFFS)
                for code, cls in FINE_STRATEGIES.items()]

    def set_fine_tariff(self, code):
        """Зробити тариф code основним і зберегти вибір у базі.

        Діє для наступних повернень; уже нараховані штрафи не змінюються.
        ValueError: невідомий код або пільговий тариф (він не основний).
        """
        strategy = make_fine_strategy(code)
        if code not in BASE_TARIFFS:
            raise ValueError(f"Тариф «{strategy.NAME}» діє автоматично для "
                             f"постійних клієнтів, основним його зробити не можна")
        self.db.set_setting(TARIFF_SETTING, code)
        self.fine_strategy = strategy
        return strategy

    def choose_fine_strategy(self, client_id, price_per_day, days_overdue):
        """Яку стратегію застосувати до клієнта.

        Звичайний клієнт: основний тариф. Постійний: пільговий, але
        тільки якщо він не дорожчий за основний (пільга не може зробити
        штраф більшим, напр. в акцію «перший день без штрафу»).
        """
        base = self.fine_strategy
        if not self.is_regular_client(client_id):
            return base
        regular = self.regular_strategy
        if (regular.calculate(price_per_day, days_overdue)
                <= base.calculate(price_per_day, days_overdue)):
            return regular
        return base

    def compare_fines(self, price_per_day, days_overdue, applied=None):
        """Сума штрафу за кожним тарифом: [FineOption] (калькулятор)."""
        if price_per_day <= 0 or price_per_day > PRICE_MAX:
            raise ValueError(f"Ціна за день має бути від 0.01 до {PRICE_MAX:.0f} грн")
        if days_overdue < 0:
            raise ValueError("Кількість днів прострочення не може бути від'ємною")
        applied = applied or self.fine_strategy
        return [FineOption(strategy=info.strategy,
                           amount=info.strategy.calculate(price_per_day, days_overdue),
                           is_current=info.is_current,
                           is_applied=info.strategy.CODE == applied.CODE)
                for info in self.fine_tariffs()]

    def fine_preview(self, rental_id, on_date=None):
        """Скільки заплатить клієнт, якщо поверне гру on_date. База не змінюється
        (крім звичайного оновлення статусу «Прострочено», BR-08)."""
        on_date = on_date or date.today()
        self.check_overdue(on_date)
        rental = self.check_rental_for_return(rental_id)
        if on_date < rental.issue_date:
            raise ValueError("Дата повернення не може бути раніше дати видачі")
        game = self._get_game(rental.game_id)
        days = rental.days_overdue(on_date)
        strategy = self.choose_fine_strategy(rental.client_id, game.price_per_day, days)
        return FinePreview(
            rental=rental, game=game, client=self._get_client(rental.client_id),
            on_date=on_date, days_overdue=days,
            is_regular=self.is_regular_client(rental.client_id),
            strategy=strategy, amount=strategy.calculate(game.price_per_day, days),
            options=self.compare_fines(game.price_per_day, days, applied=strategy))

    def check_rental_for_return(self, rental_id):
        """Крок 1 повернення: прокат існує і ще не завершений (BR-07, BR-10).

        Повертає Rental. ValueError, якщо гру вже повернено або прокат
        скасовано: повторне завершення неможливе.
        """
        rental = self._get_rental(rental_id)
        if rental.status == RentalStatus.RETURNED:
            raise ValueError(
                f"Прокат {rental_id} уже закрито: гру повернено "
                f"{rental.return_date.isoformat()}. Повторне повернення неможливе")
        if rental.status == RentalStatus.CANCELLED:
            raise ValueError(f"Прокат {rental_id} скасовано, повертати нічого")
        return rental

    def prepare_return(self, rental_id, return_date=None):
        """Перевірити повернення і порахувати штраф, НЕ змінюючи базу.

        Повертає ReturnPlan. ValueError, якщо прокат уже завершено (BR-10)
        або дата повернення раніше дати видачі (BR-07).
        """
        return_date = return_date or date.today()
        self.check_overdue(return_date)  # BR-08: статус «Прострочено», якщо треба
        rental = self.check_rental_for_return(rental_id)
        if return_date < rental.issue_date:  # BR-07
            raise ValueError("Дата повернення не може бути раніше дати видачі")
        game = self._get_game(rental.game_id)
        days = rental.days_overdue(return_date)
        # День 14: контекст вибирає стратегію (до закриття прокату), формули тут немає
        strategy = self.choose_fine_strategy(rental.client_id, game.price_per_day, days)
        return ReturnPlan(
            rental=rental, game=game, client=self._get_client(rental.client_id),
            return_date=return_date, days_overdue=days,
            fine_amount=strategy.calculate(game.price_per_day, days) if days else 0.0,
            tariff=strategy.NAME,
        )

    def return_game(self, rental_id, return_date=None):
        """UC-04. Повернути гру. Повертає Fine при запізненні або None.

        Перевірки виконуються ще раз безпосередньо перед збереженням.
        В ОДНІЙ транзакції:
          1) UPDATE rentals: «Повернено» + дата (тільки якщо статус ще
             «Видано» або «Прострочено»: умова прямо в WHERE);
          2) UPDATE games: available_copies + 1;
          3) INSERT INTO fines, якщо було прострочення (BR-09);
          4) INSERT INTO operations: запис в історію.
        Будь-яка помилка -> ROLLBACK, база не змінюється.
        """
        plan = self.prepare_return(rental_id, return_date)
        rental = plan.rental
        old_status = rental.status
        rental.close(plan.return_date)  # BR-07, BR-10

        fine = None
        if plan.days_overdue > 0 and plan.fine_amount > 0:  # BR-09
            fine = Fine(rental_id=rental.id, days_overdue=plan.days_overdue,
                        amount=plan.fine_amount)
        if fine:
            note = (f"прострочено {plan.days_overdue} дн., штраф "
                    f"{plan.fine_amount:.2f} грн, тариф: {plan.tariff}")
        elif plan.days_overdue:  # тариф не нарахував штрафу (пільговий день)
            note = (f"прострочено {plan.days_overdue} дн., штраф не нараховано, "
                    f"тариф: {plan.tariff}")
        else:
            note = "вчасно, без штрафу"
        with self.db.transaction():  # rentals + games + fines + operations
            if self.db.finish_rental(rental, ACTIVE) != 1:  # захист від повтору
                raise ValueError(f"Прокат {rental_id} уже закрито, "
                                 f"повторне повернення неможливе")
            if self.db.return_game_copy(rental.game_id) != 1:
                raise ValueError("Усі примірники гри вже на місці, дані не узгоджені")
            if fine:
                self.db.add_fine(fine)
            self.db.add_operation(Operation(
                rental.id, OperationType.RETURN, plan.return_date,
                status_from=old_status, status_to=rental.status,
                amount=fine.amount if fine else 0.0, note=note))
        return fine

    def return_summary(self, rental_id):
        """Результат повернення, прочитаний з бази після збереження."""
        rental, game_title, client_name = self._rental_row(rental_id)
        return ReturnResult(
            rental=rental, game_title=game_title, client_name=client_name,
            game=self._get_game(rental.game_id),
            fine=self.db.get_fine_by_rental(rental_id),
            active_count=len(self.active_rentals(rental.client_id)),
            unpaid_total=self.unpaid_total(rental.client_id),
        )

    def check_overdue(self, today=None):
        """BR-08: позначити прострочені прокати. Повертає, скільки змінено.

        Кожна зміна статусу записується в історію операцій.
        """
        today = today or date.today()
        changed = 0
        with self.db.transaction():
            for rental in self.db.list_rentals(statuses=[RentalStatus.ISSUED]):
                if rental.mark_overdue(today):
                    self.db.update_rental(rental)
                    self.db.add_operation(Operation(
                        rental.id, OperationType.OVERDUE, today,
                        status_from=RentalStatus.ISSUED, status_to=rental.status,
                        note=f"строк минув {rental.due_date.isoformat()}"))
                    changed += 1
        return changed

    def overdue_rentals(self, today=None):
        self.check_overdue(today)
        return self.db.list_rentals(statuses=[RentalStatus.OVERDUE])

    def overdue_report(self, today=None):
        """Пункт меню 5: прострочені прокати, найдовше прострочення першим.

        Для кожного: клієнт (щоб зателефонувати), днів прострочення і
        штраф за тарифом, який сервіс застосує, якщо гру повернуть сьогодні.
        """
        today = today or date.today()
        items = []
        for rental in self.overdue_rentals(today):
            preview = self.fine_preview(rental.id, today)
            items.append(OverdueItem(
                rental=rental, game_title=preview.game.title,
                client=preview.client, days_overdue=preview.days_overdue,
                fine_amount=preview.amount, tariff=preview.strategy.NAME))
        items.sort(key=lambda item: (-item.days_overdue, item.rental.id))
        return items

    def statistics(self, today=None):
        """Пункт меню 9: зведені показники з бази (статуси вже актуальні)."""
        today = today or date.today()
        expected = sum(item.fine_amount for item in self.overdue_report(today))
        return Statistics(on_date=today, **self.db.statistics(),
                          overdue_fines_expected=round(expected, 2),
                          top_games=self.db.top_games())

    def pay_fine(self, fine_id, pay_date=None):
        """UC-06. Сплатити штраф (повторна оплата неможлива)."""
        fine = self.db.get_fine(fine_id)
        if fine is None:
            raise ValueError(f"Штраф з ID {fine_id} не знайдено")
        fine.pay()  # «Штраф уже сплачено», якщо is_paid
        rental = self._get_rental(fine.rental_id)
        with self.db.transaction():  # fines + operations разом
            if self.db.mark_fine_paid(fine_id) != 1:
                raise ValueError("Штраф уже сплачено")
            self.db.add_operation(Operation(
                rental.id, OperationType.FINE_PAID, pay_date or date.today(),
                status_from=rental.status, status_to=rental.status,
                amount=fine.amount, note=f"штраф #{fine.id}"))
        return fine

    def payment_summary(self, fine_id):
        """Після оплати: штраф з бази і скільки ще винен клієнт."""
        fine = self.db.get_fine(fine_id)
        if fine is None:
            raise ValueError(f"Штраф з ID {fine_id} не знайдено")
        rental, _, client_name = self._rental_row(fine.rental_id)
        return PaymentResult(fine, client_name, self.unpaid_total(rental.client_id))

    # --- стани прокату (День 11) ---

    def check_state_change(self, rental_id, target, today=None):
        """Чи можна зараз перевести прокат у стан target. Повертає Rental.

        1) таблиця переходів (models.TRANSITIONS): InvalidTransition;
        2) бізнес-правила (умови-guard на діаграмі станів): ValueError.
        База не змінюється.
        """
        today = today or date.today()
        self.check_overdue(today)  # BR-08: стан має бути актуальним
        rental = self._get_rental(rental_id)
        if not rental.status.can_change_to(target):
            raise InvalidTransition(rental.status, target, rental_id)
        if target == RentalStatus.OVERDUE:  # [сьогодні > строк], автоматично
            raise ValueError(
                f"Стан «{target}» встановлюється автоматично, коли мине строк "
                f"повернення ({rental.due_date.isoformat()}). Строк ще не минув")
        if target == RentalStatus.CANCELLED:
            self.check_rental_for_cancel(rental_id, today)  # BR-20
        return rental

    def change_state(self, rental_id, target, today=None):
        """Перевести прокат у стан target через відповідну операцію.

        Повернено: return_game (штраф, якщо прострочено); Скасовано:
        cancel_rental. Повертає Rental, перечитаний з бази.
        """
        today = today or date.today()
        self.check_state_change(rental_id, target, today)
        if target == RentalStatus.RETURNED:
            self.return_game(rental_id, today)
        elif target == RentalStatus.CANCELLED:
            self.cancel_rental(rental_id, today)
        return self.db.get_rental(rental_id)

    def rental_state(self, rental_id, today=None):
        """Стан прокату: поточний, дозволені й заборонені переходи, історія."""
        today = today or date.today()
        self.check_overdue(today)
        rental, game_title, client_name = self._rental_row(rental_id)
        history = [op for op, _, _ in self.db.operation_details(rental_id=rental_id)
                   if op.status_from != op.status_to]
        since = history[-1].op_date if history else rental.issue_date
        options = []
        for target in RentalStatus:
            if target is rental.status:
                continue
            if not rental.status.can_change_to(target):
                options.append(TransitionOption(
                    target, False,
                    forbidden_reason(rental.status, target, with_allowed=False),
                    in_table=False))
                continue
            try:
                self.check_state_change(rental_id, target, today)
            except ValueError as error:  # умова (guard) зараз не виконується
                text = str(error)
                options.append(TransitionOption(target, False,
                                                text[0].lower() + text[1:]))
            else:
                options.append(TransitionOption(
                    target, True, f"подія «{event_for(rental.status, target)}»"))
        return RentalState(rental, game_title, client_name, since, options, history)

    def operation_history(self, rental_id=None, client_id=None):
        """Історія операцій з бази: [(Operation, назва гри, ПІБ клієнта)]."""
        if rental_id is not None:
            self._get_rental(rental_id)
        if client_id is not None:
            self._get_client(client_id)
        return self.db.operation_details(rental_id=rental_id, client_id=client_id)

    def client_history(self, client_id):
        """UC-08. Усі прокати клієнта."""
        self._get_client(client_id)
        return self.db.list_rentals(client_id=client_id)

    # --- пошук, фільтрація, сортування (День 13) ---

    @staticmethod
    def clean_search_text(text):
        """Текст пошуку: зайві пробіли прибрано, до SEARCH_MAX_LEN символів.

        Порожній текст (None, '', пробіли) -> None: умову не враховувати.
        """
        text = " ".join((text or "").split())
        if not text:
            return None
        check_text(text, "Текст пошуку", min_len=1, max_len=SEARCH_MAX_LEN)
        return text

    def search_games(self, text=None, genre=None, players=None, max_price=None,
                     player_age=None, state=None, sort="title", descending=False):
        """Ігри за умовами (усі необов'язкові). [(Game, кількість прокатів)]."""
        text = self.clean_search_text(text)
        if players is not None and not 1 <= players <= MAX_PLAYERS_LIMIT:
            raise ValueError(f"Кількість гравців від 1 до {MAX_PLAYERS_LIMIT}")
        if max_price is not None and not 0 < max_price <= PRICE_MAX:
            raise ValueError(f"Ціна від 0 до {PRICE_MAX:.0f} грн")
        if player_age is not None and not 0 <= player_age <= MAX_PLAYER_AGE:
            raise ValueError(f"Вік гравця від 0 до {MAX_PLAYER_AGE}")
        return self.db.find_games(text=text, genre=genre or None, players=players,
                                  max_price=max_price, player_age=player_age,
                                  state=state, sort=sort, descending=descending)

    def search_clients(self, text=None, state=None, sort="name", descending=False,
                       today=None):
        """Клієнти за умовами. [(Client, прокатів, активних, борг)]."""
        text = self.clean_search_text(text)
        self.check_overdue(today)  # BR-08: «боржники» з актуальними статусами
        return self.db.find_clients(text=text, state=state, sort=sort,
                                    descending=descending)

    def search_rentals(self, text=None, statuses=None, date_from=None, date_to=None,
                       sort="issue_date", descending=False, today=None):
        """Прокати за умовами. [(Rental, назва гри, ПІБ клієнта)]."""
        text = self.clean_search_text(text)
        if date_from and date_to and date_from > date_to:
            raise ValueError("Дата «від» не може бути пізніше дати «до»")
        self.check_overdue(today)  # BR-08: фільтр «Прострочено» без запізнень
        return self.db.find_rentals(text=text, statuses=statuses,
                                    date_from=date_from, date_to=date_to,
                                    sort=sort, descending=descending)

    def quick_search(self, text, today=None):
        """Один текст у всіх даних: (ігри, клієнти, прокати)."""
        text = self.clean_search_text(text)
        if text is None:
            raise ValueError("Введіть текст для пошуку")
        return (self.search_games(text),
                self.search_clients(text, today=today),
                self.search_rentals(text, today=today))
