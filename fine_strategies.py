"""День 14: патерн Strategy для розрахунку штрафу за прострочення (BR-09).

Задача: пункт прокату час від часу змінює правила штрафів (звичайний
тариф, акція «перший день без штрафу», обмеження суми штрафу), а
постійним клієнтам діє пільга. Без патерна це був би ланцюжок if/elif
усередині RentalService.prepare_return, і кожен новий тариф змінював би
бізнес-логіку повернення.

Учасники патерна (docs/design-pattern.md):
  Strategy           FineStrategy: спільний інтерфейс calculate(ціна, дні).
  ConcreteStrategy   StandardFineStrategy, GraceDayFineStrategy,
                     CappedFineStrategy, RegularClientFineStrategy:
                     кожен клас містить один алгоритм розрахунку.
  Context            RentalService (services.py): зберігає поточну
                     стратегію, вибирає пільгову для постійного клієнта
                     і викликає strategy.calculate(), не знаючи формули.
  Client             меню main.py (10. Тарифи штрафів): адміністратор
                     вибирає тариф, сервіс зберігає вибір у таблиці settings.

Новий тариф = новий клас тут + рядок у FINE_STRATEGIES. RentalService,
база даних і процес повернення при цьому не змінюються.
"""

from abc import ABC, abstractmethod

STANDARD_RATE = 0.5    # BR-09: 50% ціни за день за кожен день прострочення
REGULAR_RATE = 0.25    # пільга постійного клієнта
GRACE_DAYS = 1         # акція: перший день прострочення без штрафу
CAP_DAYS = 5           # штраф не більше вартості 5 днів прокату
EXAMPLE_PRICE = 60.0   # приклад у списку тарифів: гра за 60 грн/день
EXAMPLE_DAYS = 3       # ... прострочена на 3 дні


class FineStrategy(ABC):
    """Strategy: як рахувати штраф за прострочення.

    CODE: ключ для збереження вибору в базі, NAME: назва для меню,
    RULE: формула словами.
    """

    CODE = ""
    NAME = ""
    RULE = ""

    @abstractmethod
    def calculate(self, price_per_day, days_overdue):
        """Повертає суму штрафу в гривнях (0, якщо штрафу немає)."""

    @staticmethod
    def _check(price_per_day, days_overdue):
        """Спільна перевірка вхідних даних для всіх стратегій."""
        if price_per_day <= 0:
            raise ValueError("Ціна за день має бути більшою за 0")
        if days_overdue < 0:
            raise ValueError("Кількість днів прострочення не може бути від'ємною")

    def __str__(self):
        return self.NAME

    def __repr__(self):
        return f"{type(self).__name__}()"


class StandardFineStrategy(FineStrategy):
    """Стандартний тариф (BR-09): днів × 50% ціни за день."""

    CODE = "standard"
    NAME = "стандартний, 50% ціни за день"
    RULE = "дні прострочення × ціна за день × 50%"
    RATE = STANDARD_RATE

    def calculate(self, price_per_day, days_overdue):
        self._check(price_per_day, days_overdue)
        return round(days_overdue * price_per_day * self.RATE, 2)


class GraceDayFineStrategy(FineStrategy):
    """Акція «пільговий день»: перший день прострочення без штрафу."""

    CODE = "grace"
    NAME = "перший день без штрафу, далі 50% ціни за день"
    RULE = f"(дні прострочення − {GRACE_DAYS}) × ціна за день × 50%, не менше 0"

    def calculate(self, price_per_day, days_overdue):
        self._check(price_per_day, days_overdue)
        paid_days = max(days_overdue - GRACE_DAYS, 0)
        return round(paid_days * price_per_day * STANDARD_RATE, 2)


class CappedFineStrategy(FineStrategy):
    """Тариф з обмеженням: 50% ціни за день, але не більше 5 днів прокату."""

    CODE = "capped"
    NAME = f"50% ціни за день, але не більше вартості {CAP_DAYS} днів прокату"
    RULE = f"min(дні × ціна × 50%, ціна × {CAP_DAYS})"

    def calculate(self, price_per_day, days_overdue):
        self._check(price_per_day, days_overdue)
        amount = days_overdue * price_per_day * STANDARD_RATE
        return round(min(amount, price_per_day * CAP_DAYS), 2)


class RegularClientFineStrategy(FineStrategy):
    """Пільговий тариф для постійних клієнтів: днів × 25% ціни за день."""

    CODE = "regular"
    NAME = "пільговий для постійного клієнта, 25% ціни за день"
    RULE = "дні прострочення × ціна за день × 25%"
    RATE = REGULAR_RATE

    def calculate(self, price_per_day, days_overdue):
        self._check(price_per_day, days_overdue)
        return round(days_overdue * price_per_day * self.RATE, 2)


# Реєстр стратегій: код -> клас. Новий тариф додається тільки сюди.
FINE_STRATEGIES = {
    cls.CODE: cls for cls in (StandardFineStrategy, GraceDayFineStrategy,
                              CappedFineStrategy, RegularClientFineStrategy)
}
# Тарифи, які адміністратор може зробити основними (пільговий діє
# автоматично лише для постійних клієнтів).
BASE_TARIFFS = (StandardFineStrategy.CODE, GraceDayFineStrategy.CODE,
                CappedFineStrategy.CODE)
DEFAULT_TARIFF = StandardFineStrategy.CODE


def make_fine_strategy(code):
    """Створює стратегію за кодом. Невідомий код: ValueError зі списком."""
    try:
        return FINE_STRATEGIES[code]()
    except KeyError:
        known = ", ".join(FINE_STRATEGIES)
        raise ValueError(f"Невідомий тариф «{code}». Доступні: {known}") from None
