"""Класи предметної області: Game, Client, Rental, Fine.

День 5: каркас класів (атрибути з Class Diagram, docs/data-model.md).
Методи бізнес-правил (validate, take_copy, close, pay ...) будуть додані
на наступних етапах.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional


class RentalStatus(Enum):
    """Статус прокату."""

    ISSUED = "Видано"
    OVERDUE = "Прострочено"
    RETURNED = "Повернено"


@dataclass
class Game:
    """Настільна гра в каталозі."""

    title: str
    genre: str
    min_players: int
    max_players: int
    age_limit: int
    price_per_day: float
    total_copies: int
    available_copies: int
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class Client:
    """Клієнт пункту прокату."""

    full_name: str
    phone: str
    email: Optional[str] = None
    registered_at: date = field(default_factory=date.today)
    id: Optional[int] = None


@dataclass
class Rental:
    """Прокат: видача гри клієнту."""

    game_id: int
    client_id: int
    issue_date: date
    due_date: date
    cost: float
    status: RentalStatus = RentalStatus.ISSUED
    return_date: Optional[date] = None
    id: Optional[int] = None


@dataclass
class Fine:
    """Штраф за запізнення з поверненням."""

    rental_id: int
    days_overdue: int
    amount: float
    is_paid: bool = False
    id: Optional[int] = None
