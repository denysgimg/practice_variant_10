"""Класи предметної області: Game, Client, Rental, Fine і перелік RentalStatus.

День 6: класи відповідають UML Class Diagram (docs/class-diagram.png,
docs/data-model.md). Кожен клас має конструктор __init__, атрибути
з діаграми, метод __str__ для виведення в консоль і методи поведінки,
які перевіряють бізнес-правила (BR-xx з docs/requirements.md).

День 10: статус «Скасовано» (CANCELLED, BR-20), метод Rental.cancel()
і клас Operation: запис історії операцій з прокатом (видача, прострочення,
повернення, скасування, зміна строку, сплата штрафу), таблиця operations.

День 11: скінченний автомат станів прокату (docs/states.md,
docs/state-diagram.png). Події RentalEvent, таблиця переходів TRANSITIONS
(стан + подія -> новий стан), виняток InvalidTransition для заборонених
переходів. Та сама таблиця переходів зберігається в SQLite
(status_transitions), і тригер бази не дає записати заборонений перехід.

Класи тут нічого не знають про базу даних: збереженням займається
database.py, а сценаріями (видача, повернення) services.py.
"""

import re
from datetime import date
from enum import Enum

PHONE_PATTERN = re.compile(r"^\+380\d{9}$")  # BR-17: +380XXXXXXXXX
NAME_MIN_LEN = 2
NAME_MAX_LEN = 100
MAX_PLAYERS_LIMIT = 20
MAX_COPIES = 50


def _check_name(value, field_name):
    """BR-14: рядок від 2 до 100 символів (пробіли по краях не рахуються)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name}: поле не може бути порожнім")
    if not NAME_MIN_LEN <= len(value.strip()) <= NAME_MAX_LEN:
        raise ValueError(
            f"{field_name}: від {NAME_MIN_LEN} до {NAME_MAX_LEN} символів"
        )


class RentalStatus(Enum):
    """Стан прокату (BR-10, День 11: скінченний автомат, docs/states.md)."""

    ISSUED = "Видано"
    OVERDUE = "Прострочено"
    RETURNED = "Повернено"
    CANCELLED = "Скасовано"   # День 10, BR-20

    def is_final(self):
        """Кінцевий стан: прокат завершено, далі змінювати нічого."""
        return self in (RentalStatus.RETURNED, RentalStatus.CANCELLED)

    def can_change_to(self, new):
        """True, якщо перехід self -> new дозволений таблицею переходів."""
        return new in _ALLOWED_TRANSITIONS[self]

    def allowed_targets(self):
        """Стани, у які можна перейти з поточного (у порядку оголошення)."""
        return [s for s in RentalStatus if s in _ALLOWED_TRANSITIONS[self]]

    def forbidden_targets(self):
        """Стани, у які перейти не можна (крім самого себе)."""
        return [s for s in RentalStatus
                if s is not self and s not in _ALLOWED_TRANSITIONS[self]]

    def __str__(self):
        return self.value


INITIAL_STATUS = RentalStatus.ISSUED  # новий прокат завжди «Видано»


class RentalEvent(Enum):
    """Подія, яка змінює стан прокату (підпис стрілки на діаграмі станів)."""

    MARK_OVERDUE = "строк минув"
    RETURN = "повернення гри"
    CANCEL = "скасування"

    def __str__(self):
        return self.value


# Таблиця переходів (День 11): (стан, подія) -> новий стан.
# Видано -> Прострочено / Повернено / Скасовано; Прострочено -> Повернено;
# Повернено і Скасовано -> нікуди (кінцеві стани).
TRANSITIONS = {
    (RentalStatus.ISSUED, RentalEvent.MARK_OVERDUE): RentalStatus.OVERDUE,
    (RentalStatus.ISSUED, RentalEvent.RETURN): RentalStatus.RETURNED,
    (RentalStatus.ISSUED, RentalEvent.CANCEL): RentalStatus.CANCELLED,
    (RentalStatus.OVERDUE, RentalEvent.RETURN): RentalStatus.RETURNED,
}

# Кожна подія веде в один і той самий стан
EVENT_TARGET = {event: target for (_, event), target in TRANSITIONS.items()}

_ALLOWED_TRANSITIONS = {status: set() for status in RentalStatus}
for (_from, _event), _to in TRANSITIONS.items():
    _ALLOWED_TRANSITIONS[_from].add(_to)


def event_for(old, new):
    """Подія, яка переводить old -> new, або None, якщо такого переходу немає."""
    for (state, event), target in TRANSITIONS.items():
        if state is old and target is new:
            return event
    return None


# Чому перехід заборонено: пояснення для користувача (docs/states.md, розділ 4)
FORBIDDEN_REASONS = {
    (RentalStatus.OVERDUE, RentalStatus.ISSUED):
        "строк уже минув, продовжити прострочений прокат не можна",
    (RentalStatus.OVERDUE, RentalStatus.CANCELLED):
        "прострочений прокат закривається тільки поверненням зі штрафом",
}


def forbidden_reason(old, new, with_allowed=True):
    """Чому перехід old -> new заборонено (текст для користувача)."""
    if old is new:
        return f"прокат уже має стан «{new}»"
    if old.is_final():
        return f"«{old}» є кінцевим станом, з нього переходів немає"
    reason = FORBIDDEN_REASONS.get((old, new), "зворотний перехід заборонено")
    if not with_allowed:
        return reason
    allowed = ", ".join(f"«{s}»" for s in old.allowed_targets())
    return f"{reason}. Дозволено: {allowed}"


class InvalidTransition(ValueError):
    """Спроба перейти в стан, який заборонено таблицею переходів."""

    def __init__(self, old, new, rental_id=None):
        self.old = old
        self.new = new
        what = f"прокату {rental_id}" if rental_id is not None else "прокату"
        super().__init__(f"Недопустимий перехід стану {what}: «{old}» → «{new}» "
                         f"({forbidden_reason(old, new)})")


class Game:
    """Настільна гра в каталозі."""

    def __init__(self, title, genre, min_players, max_players, age_limit,
                 price_per_day, total_copies, available_copies=None,
                 is_active=True, id=None):
        self.id = id
        self.title = title
        self.genre = genre
        self.min_players = min_players
        self.max_players = max_players
        self.age_limit = age_limit
        self.price_per_day = price_per_day
        self.total_copies = total_copies
        # нова гра: усі примірники вільні
        self.available_copies = (
            total_copies if available_copies is None else available_copies
        )
        self.is_active = is_active

    def is_available(self):
        """BR-01: гра активна і є хоча б один вільний примірник."""
        return self.is_active and self.available_copies > 0

    def suits_players(self, n):
        """Чи підходить гра для компанії з n гравців."""
        return self.min_players <= n <= self.max_players

    def take_copy(self):
        """Видати один примірник (зменшити available_copies на 1)."""
        if not self.is_active:
            raise ValueError(f"Гру «{self.title}» списано")
        if self.available_copies <= 0:
            raise ValueError(f"Немає вільних примірників гри «{self.title}»")
        self.available_copies -= 1

    def return_copy(self):
        """Повернути один примірник (не більше total_copies)."""
        if self.available_copies >= self.total_copies:
            raise ValueError(f"Усі примірники гри «{self.title}» уже на місці")
        self.available_copies += 1

    def rented_copies(self):
        """Скільки примірників зараз у клієнтів."""
        return self.total_copies - self.available_copies

    def deactivate(self):
        """Списати гру (BR-12: тільки якщо всі примірники повернено)."""
        if self.rented_copies() > 0:
            raise ValueError(
                f"Неможливо списати: зараз видано {self.rented_copies()} прим."
            )
        self.is_active = False

    def validate(self):
        """Перевірка даних за BR-14 – BR-16. При помилці кидає ValueError."""
        _check_name(self.title, "Назва гри")
        if not isinstance(self.genre, str) or not self.genre.strip():
            raise ValueError("Жанр: поле не може бути порожнім")
        if not 1 <= self.min_players <= self.max_players <= MAX_PLAYERS_LIMIT:
            raise ValueError(
                f"Кількість гравців: 1 ≤ мін ≤ макс ≤ {MAX_PLAYERS_LIMIT}"
            )
        if not 0 <= self.age_limit <= 18:
            raise ValueError("Вікове обмеження: від 0 до 18")
        if self.price_per_day <= 0:
            raise ValueError("Ціна за день має бути більшою за 0")
        if not 1 <= self.total_copies <= MAX_COPIES:
            raise ValueError(f"Кількість примірників: від 1 до {MAX_COPIES}")
        if not 0 <= self.available_copies <= self.total_copies:
            raise ValueError("Вільних примірників не може бути більше, ніж усього")

    def __str__(self):
        if not self.is_active:
            status = "списана"
        elif self.available_copies > 0:
            status = "доступна"
        else:
            status = "немає в наявності"
        return (
            f"[{self.id}] {self.title} ({self.genre}), "
            f"{self.min_players}-{self.max_players} гравців, {self.age_limit}+, "
            f"{self.price_per_day:.2f} грн/день, "
            f"вільно {self.available_copies}/{self.total_copies}, {status}"
        )

    def __repr__(self):
        return f"Game(id={self.id!r}, title={self.title!r})"


class Client:
    """Клієнт пункту прокату."""

    def __init__(self, full_name, phone, email=None, registered_at=None, id=None):
        self.id = id
        self.full_name = full_name
        self.phone = phone
        self.email = email or None  # порожній рядок = email не вказано
        self.registered_at = registered_at or date.today()

    def validate(self):
        """Перевірка ПІБ, телефону та email (BR-14, BR-17, BR-18).

        Унікальність телефону перевіряє база даних (UNIQUE), бо для цього
        потрібні всі інші клієнти.
        """
        _check_name(self.full_name, "ПІБ")
        if not isinstance(self.phone, str) or not PHONE_PATTERN.match(self.phone):
            raise ValueError("Телефон: формат +380XXXXXXXXX")
        if self.email is not None:
            local, _, domain = self.email.partition("@")
            if (not local or "." not in domain
                    or domain.startswith(".") or domain.endswith(".")):
                raise ValueError("Email: має містити @ і крапку в домені")

    def __str__(self):
        email = self.email or "—"
        return (
            f"[{self.id}] {self.full_name}, тел. {self.phone}, email: {email}, "
            f"зареєстровано {self.registered_at.isoformat()}"
        )

    def __repr__(self):
        return f"Client(id={self.id!r}, full_name={self.full_name!r})"


class Rental:
    """Прокат: видача однієї гри одному клієнту."""

    def __init__(self, game_id, client_id, issue_date, due_date, cost,
                 status=RentalStatus.ISSUED, return_date=None, id=None):
        self.id = id
        self.game_id = game_id
        self.client_id = client_id
        self.issue_date = issue_date
        self.due_date = due_date
        self.return_date = return_date
        self.cost = cost
        self.status = status

    def is_active(self):
        """True, поки гру не повернули (статус «Видано» або «Прострочено»)."""
        return self.status in (RentalStatus.ISSUED, RentalStatus.OVERDUE)

    def days_overdue(self, on_date):
        """Скільки днів прострочено на дату on_date (0, якщо не прострочено)."""
        return max(0, (on_date - self.due_date).days)

    def change_status(self, new):
        """Змінити стан, якщо перехід дозволений (BR-10), інакше InvalidTransition."""
        if not self.status.can_change_to(new):
            raise InvalidTransition(self.status, new, self.id)
        self.status = new

    def apply(self, event):
        """Подія автомата станів: новий стан з TRANSITIONS (День 11).

        Якщо для поточного стану такої події немає, InvalidTransition.
        """
        new = TRANSITIONS.get((self.status, event))
        if new is None:
            raise InvalidTransition(self.status, EVENT_TARGET[event], self.id)
        self.status = new
        return new

    def allowed_events(self):
        """Події, які можна застосувати в поточному стані."""
        return [e for (s, e) in TRANSITIONS if s is self.status]

    def mark_overdue(self, today):
        """BR-08: перевести у «Прострочено», якщо today > due_date.

        Повертає True, якщо статус змінився.
        """
        if self.status == RentalStatus.ISSUED and today > self.due_date:
            self.apply(RentalEvent.MARK_OVERDUE)
            return True
        return False

    def close(self, return_date):
        """Повернення гри: дата повернення і статус «Повернено» (BR-07, BR-10)."""
        if return_date < self.issue_date:
            raise ValueError("Дата повернення не може бути раніше дати видачі")
        self.apply(RentalEvent.RETURN)
        self.return_date = return_date

    def cancel(self):
        """Скасування помилкової видачі: статус «Скасовано» (BR-20, BR-10).

        Запис прокату НЕ видаляється, щоб лишилась історія.
        """
        self.apply(RentalEvent.CANCEL)

    def __str__(self):
        returned = self.return_date.isoformat() if self.return_date else "—"
        return (
            f"[{self.id}] гра #{self.game_id} → клієнт #{self.client_id}: "
            f"{self.issue_date.isoformat()} … {self.due_date.isoformat()}, "
            f"повернено: {returned}, {self.cost:.2f} грн, {self.status}"
        )

    def __repr__(self):
        return f"Rental(id={self.id!r}, status={self.status.name})"


class Fine:
    """Штраф за запізнення з поверненням (належить одному прокату)."""

    def __init__(self, rental_id, days_overdue, amount, is_paid=False, id=None):
        if days_overdue <= 0:
            raise ValueError("Штраф нараховується тільки за прострочення (> 0 днів)")
        if amount <= 0:
            raise ValueError("Сума штрафу має бути більшою за 0")
        self.id = id
        self.rental_id = rental_id
        self.days_overdue = days_overdue
        self.amount = amount
        self.is_paid = is_paid

    def pay(self):
        """Позначити штраф сплаченим; ValueError, якщо вже сплачено."""
        if self.is_paid:
            raise ValueError("Штраф уже сплачено")
        self.is_paid = True

    def __str__(self):
        paid = "сплачено" if self.is_paid else "НЕ сплачено"
        return (
            f"[{self.id}] штраф за прокат #{self.rental_id}: "
            f"{self.days_overdue} дн., {self.amount:.2f} грн, {paid}"
        )

    def __repr__(self):
        return f"Fine(id={self.id!r}, amount={self.amount!r}, is_paid={self.is_paid!r})"


class OperationType(Enum):
    """Вид операції в історії (таблиця operations, День 10)."""

    ISSUE = "Видача"
    OVERDUE = "Прострочення"
    RETURN = "Повернення"
    CANCEL = "Скасування"
    EXTEND = "Зміна строку"
    FINE_PAID = "Сплата штрафу"

    def __str__(self):
        return self.value


class Operation:
    """Один запис історії: що сталося з прокатом, коли і як змінився статус."""

    def __init__(self, rental_id, op_type, op_date, status_to, status_from=None,
                 amount=0.0, note="", id=None):
        self.id = id
        self.rental_id = rental_id
        self.op_type = op_type          # OperationType
        self.op_date = op_date          # date
        self.status_from = status_from  # RentalStatus або None (для видачі)
        self.status_to = status_to      # RentalStatus
        self.amount = amount            # гроші операції, грн (0, якщо немає)
        self.note = note

    def __str__(self):
        before = self.status_from or "—"
        money = f", {self.amount:.2f} грн" if self.amount else ""
        note = f" ({self.note})" if self.note else ""
        return (f"[{self.id}] {self.op_date.isoformat()} прокат #{self.rental_id}: "
                f"{self.op_type}, {before} → {self.status_to}{money}{note}")

    def __repr__(self):
        return f"Operation(id={self.id!r}, op_type={self.op_type.name})"
