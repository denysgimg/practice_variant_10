"""Бізнес-логіка: видача, повернення, прострочення, штрафи.

День 5: каркас сервісу. Кожен метод відповідає пункту меню
(варіанту використання з docs/scenarios.md) і поки що лише повертає
повідомлення-заглушку. Реалізація буде на наступних етапах.
"""

NOT_IMPLEMENTED = "Функція буде реалізована пізніше."


class RentalService:
    """Сервіс прокату: точка входу для всіх операцій меню."""

    def __init__(self, database=None):
        self.database = database  # Database (database.py), з'явиться на День 6–7

    def manage_games(self):
        """UC-01. Каталог ігор: додати, переглянути, редагувати, списати, видалити."""
        return NOT_IMPLEMENTED

    def manage_clients(self):
        """UC-02. Клієнти: зареєструвати, переглянути, редагувати, видалити."""
        return NOT_IMPLEMENTED

    def issue_game(self):
        """UC-03. Видати гру клієнту."""
        return NOT_IMPLEMENTED

    def return_game(self):
        """UC-04. Повернути гру (з нарахуванням штрафу при запізненні)."""
        return NOT_IMPLEMENTED

    def show_overdue(self):
        """UC-05. Переглянути прострочені прокати."""
        return NOT_IMPLEMENTED

    def pay_fine(self):
        """UC-06. Сплатити штраф."""
        return NOT_IMPLEMENTED

    def search_games(self):
        """UC-07. Шукати, фільтрувати, сортувати ігри."""
        return NOT_IMPLEMENTED

    def client_history(self):
        """UC-08. Переглянути історію прокатів клієнта."""
        return NOT_IMPLEMENTED

    def show_statistics(self):
        """UC-09. Переглянути статистику."""
        return NOT_IMPLEMENTED
