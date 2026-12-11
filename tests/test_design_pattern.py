"""Тести Дня 14: патерн Strategy для розрахунку штрафу (docs/design-pattern.md).

Перевіряємо, що:
  * кожна конкретна стратегія правильно рахує штраф (межі: 0 днів,
    пільговий день, межа обмеження суми) і відхиляє некоректні дані;
  * усі стратегії мають один інтерфейс FineStrategy і взаємозамінні;
  * контекст (RentalService) не містить формули: підставлена нова
    стратегія працює без жодних змін сервісу;
  * основний тариф вибирається в меню, зберігається в таблиці settings
    і діє після перезапуску; невідомий тариф відхиляється;
  * постійному клієнту застосовується пільговий тариф, тільки якщо він
    не дорожчий за основний;
  * повернення гри після змін працює як раніше (основна функціональність),
    а нульовий штраф за пільговим днем не створює запису в fines.
"""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

import main
from database import Database
from fine_strategies import (BASE_TARIFFS, CAP_DAYS, DEFAULT_TARIFF,
                             FINE_STRATEGIES, CappedFineStrategy, FineStrategy,
                             GraceDayFineStrategy, RegularClientFineStrategy,
                             StandardFineStrategy, make_fine_strategy)
from models import Client, Game, RentalStatus
from services import TARIFF_SETTING, RentalService

DAY = date(2026, 12, 1)
PRICE = 50.0  # ціна гри в тестах, грн/день


class DoubleFineStrategy(FineStrategy):
    """Нова стратегія, якої немає в програмі: днів × 100% ціни."""

    CODE = "double"
    NAME = "тестовий, 100% ціни за день"
    RULE = "дні × ціна"

    def calculate(self, price_per_day, days_overdue):
        self._check(price_per_day, days_overdue)
        return round(days_overdue * price_per_day, 2)


class StrategiesTest(unittest.TestCase):
    """Конкретні стратегії (ConcreteStrategy) окремо від програми."""

    def test_standard(self):
        s = StandardFineStrategy()
        self.assertEqual(s.calculate(60, 2), 60.0)
        self.assertEqual(s.calculate(75.5, 3), 113.25)
        self.assertEqual(s.calculate(60, 0), 0.0)

    def test_regular(self):
        s = RegularClientFineStrategy()
        self.assertEqual(s.calculate(60, 2), 30.0)
        self.assertEqual(s.calculate(40, 5), 50.0)

    def test_grace_day(self):
        s = GraceDayFineStrategy()
        self.assertEqual(s.calculate(60, 0), 0.0)
        self.assertEqual(s.calculate(60, 1), 0.0)   # перший день безкоштовно
        self.assertEqual(s.calculate(60, 2), 30.0)
        self.assertEqual(s.calculate(60, 3), 60.0)

    def test_capped(self):
        s = CappedFineStrategy()
        self.assertEqual(s.calculate(60, 4), 120.0)              # менше межі
        self.assertEqual(s.calculate(60, 2 * CAP_DAYS), 60.0 * CAP_DAYS)  # рівно межа
        self.assertEqual(s.calculate(60, 30), 60.0 * CAP_DAYS)   # не більше межі

    def test_same_interface(self):
        for cls in FINE_STRATEGIES.values():
            strategy = cls()
            self.assertIsInstance(strategy, FineStrategy)
            self.assertTrue(strategy.CODE and strategy.NAME and strategy.RULE)
            self.assertIsInstance(strategy.calculate(PRICE, 3), float)
            self.assertEqual(str(strategy), strategy.NAME)

    def test_interface_is_abstract(self):
        with self.assertRaises(TypeError):
            FineStrategy()

    def test_wrong_input_rejected_by_every_strategy(self):
        for cls in FINE_STRATEGIES.values():
            with self.subTest(cls.__name__):
                with self.assertRaises(ValueError):
                    cls().calculate(PRICE, -1)
                with self.assertRaises(ValueError):
                    cls().calculate(0, 2)

    def test_registry(self):
        self.assertEqual(set(FINE_STRATEGIES),
                         {"standard", "grace", "capped", "regular"})
        self.assertIn(DEFAULT_TARIFF, BASE_TARIFFS)
        self.assertNotIn("regular", BASE_TARIFFS)
        self.assertIsInstance(make_fine_strategy("grace"), GraceDayFineStrategy)
        with self.assertRaises(ValueError) as error:
            make_fine_strategy("vip")
        self.assertIn("Невідомий тариф", str(error.exception))


class ContextTest(unittest.TestCase):
    """RentalService як контекст: вибір і заміна стратегії."""

    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(
            Game("Діксіт", "Вечірка", 3, 8, 8, PRICE, total_copies=2))
        self.client = self.service.register_client(
            Client("Коваленко Олена", "+380931112233"))

    def tearDown(self):
        self.db.close()

    def overdue_return(self, days_late, client=None):
        """Видати на 3 дні і повернути із запізненням days_late. -> (rental, fine)."""
        client = client or self.client
        rental = self.service.issue_game(client.id, self.game.id, 3, DAY)
        fine = self.service.return_game(rental.id, DAY + timedelta(days=3 + days_late))
        return rental, fine

    def make_regular(self):
        """5 повернень вчасно: клієнт стає постійним."""
        for _ in range(5):
            r = self.service.issue_game(self.client.id, self.game.id, 1, DAY)
            self.service.return_game(r.id, DAY)
        self.assertTrue(self.service.is_regular_client(self.client.id))

    def test_default_is_standard(self):
        self.assertIsInstance(self.service.fine_strategy, StandardFineStrategy)
        current = [t for t in self.service.fine_tariffs() if t.is_current]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0].strategy.CODE, "standard")

    def test_standard_return_unchanged(self):
        """Основна функціональність: повернення зі штрафом як до Дня 14."""
        rental, fine = self.overdue_return(2)
        self.assertEqual(fine.amount, 50.0)  # 2 дні × 50% × 50 грн
        self.assertEqual(self.db.get_rental(rental.id).status, RentalStatus.RETURNED)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    def test_switch_strategy_at_runtime(self):
        self.service.set_fine_tariff("grace")
        _, fine = self.overdue_return(2)
        self.assertEqual(fine.amount, 25.0)  # (2 - 1) × 50% × 50
        self.service.set_fine_tariff("capped")
        other = self.service.register_client(Client("Бондар Тарас", "+380631234500"))
        _, fine = self.overdue_return(14, other)  # в Олени вже є несплачений штраф
        self.assertEqual(fine.amount, PRICE * CAP_DAYS)  # не 350, а 250

    def test_grace_day_creates_no_fine(self):
        self.service.set_fine_tariff("grace")
        plan = self.service.prepare_return(
            self.service.issue_game(self.client.id, self.game.id, 3, DAY).id,
            DAY + timedelta(days=4))
        self.assertEqual((plan.days_overdue, plan.fine_amount), (1, 0.0))
        self.assertEqual(plan.tariff, GraceDayFineStrategy.NAME)
        fine = self.service.return_game(plan.rental.id, DAY + timedelta(days=4))
        self.assertIsNone(fine)
        self.assertEqual(self.db.list_fines(), [])
        self.assertEqual(self.db.get_rental(plan.rental.id).status, RentalStatus.RETURNED)
        note = self.service.operation_history(rental_id=plan.rental.id)[-1][0].note
        self.assertIn("штраф не нараховано", note)
        self.assertIn(GraceDayFineStrategy.NAME, note)

    def test_operation_note_has_tariff(self):
        rental, _ = self.overdue_return(2)
        note = self.service.operation_history(rental_id=rental.id)[-1][0].note
        self.assertIn("тариф: " + StandardFineStrategy.NAME, note)

    def test_new_strategy_without_changing_service(self):
        """Відкритість до розширення: новий клас підставляється в контекст."""
        service = RentalService(self.db, fine_strategy=DoubleFineStrategy())
        rental = service.issue_game(self.client.id, self.game.id, 3, DAY)
        fine = service.return_game(rental.id, DAY + timedelta(days=5))
        self.assertEqual(fine.amount, 100.0)  # 2 дні × 100% × 50

    def test_regular_client_gets_cheaper_tariff(self):
        self.make_regular()
        strategy = self.service.choose_fine_strategy(self.client.id, PRICE, 3)
        self.assertIsInstance(strategy, RegularClientFineStrategy)
        _, fine = self.overdue_return(2)
        self.assertEqual(fine.amount, 25.0)  # 2 × 25% × 50

    def test_regular_never_pays_more_than_base(self):
        self.make_regular()
        self.service.set_fine_tariff("grace")
        # 1 день: пільговий день дає 0, а пільга постійного 12.50 -> береться 0
        strategy = self.service.choose_fine_strategy(self.client.id, PRICE, 1)
        self.assertIsInstance(strategy, GraceDayFineStrategy)
        _, fine = self.overdue_return(1)
        self.assertIsNone(fine)
        # 4 дні: 75 (пільговий день) проти 50 (постійний) -> 50
        strategy = self.service.choose_fine_strategy(self.client.id, PRICE, 4)
        self.assertIsInstance(strategy, RegularClientFineStrategy)

    def test_ordinary_client_gets_base(self):
        self.service.set_fine_tariff("capped")
        strategy = self.service.choose_fine_strategy(self.client.id, PRICE, 3)
        self.assertIsInstance(strategy, CappedFineStrategy)

    def test_regular_tariff_is_not_selectable(self):
        with self.assertRaises(ValueError):
            self.service.set_fine_tariff("regular")
        with self.assertRaises(ValueError):
            self.service.set_fine_tariff("vip")
        self.assertIsInstance(self.service.fine_strategy, StandardFineStrategy)
        self.assertIsNone(self.db.get_setting(TARIFF_SETTING))

    def test_unknown_saved_tariff_falls_back_to_standard(self):
        self.db.set_setting(TARIFF_SETTING, "зіпсовано")
        self.assertIsInstance(RentalService(self.db).fine_strategy, StandardFineStrategy)

    def test_compare_fines(self):
        options = self.service.compare_fines(60, 3)
        amounts = {o.strategy.CODE: o.amount for o in options}
        self.assertEqual(amounts, {"standard": 90.0, "grace": 60.0,
                                   "capped": 90.0, "regular": 45.0})
        self.assertEqual([o.strategy.CODE for o in options if o.is_applied], ["standard"])
        with self.assertRaises(ValueError):
            self.service.compare_fines(0, 3)
        with self.assertRaises(ValueError):
            self.service.compare_fines(60, -1)

    def test_fine_preview_does_not_change_data(self):
        self.service.set_fine_tariff("grace")
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        preview = self.service.fine_preview(rental.id, DAY + timedelta(days=6))
        self.assertEqual(preview.days_overdue, 3)
        self.assertIsInstance(preview.strategy, GraceDayFineStrategy)
        self.assertEqual(preview.amount, 50.0)
        self.assertEqual(len(preview.options), len(FINE_STRATEGIES))
        self.assertEqual(self.db.list_fines(), [])
        self.assertEqual(self.db.get_rental(rental.id).status, RentalStatus.OVERDUE)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 1)

    def test_preview_of_closed_rental_rejected(self):
        rental, _ = self.overdue_return(0)
        with self.assertRaises(ValueError):
            self.service.fine_preview(rental.id, DAY + timedelta(days=5))


class SavedTariffTest(unittest.TestCase):
    """Вибір тарифу зберігається у файлі бази і діє після перезапуску."""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_tariff_survives_restart(self):
        db = Database(self.path)
        RentalService(db).set_fine_tariff("capped")
        db.close()
        db = Database(self.path)
        self.assertIsInstance(RentalService(db).fine_strategy, CappedFineStrategy)
        self.assertIn("settings", db.table_names())
        db.close()

    def test_menu_change_tariff_saved(self):
        run(self.path, "10", "2", "2", "так", "0")
        db = Database(self.path)
        self.assertEqual(db.get_setting(TARIFF_SETTING), "grace")
        db.close()
        output = run(self.path, "10", "1", "0")
        self.assertIn(GraceDayFineStrategy.NAME + "  <- ОСНОВНИЙ", output)


def run(path, *answers):
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(path)
    return out.getvalue()


class TariffMenuTest(unittest.TestCase):
    def test_menu_item(self):
        db = Database(":memory:")
        menu = main.build_menu(RentalService(db))
        self.assertEqual(menu["10"][0], "Тарифи штрафів")
        db.close()

    def test_list_tariffs(self):
        output = run(":memory:", "10", "1", "0")
        for cls in FINE_STRATEGIES.values():
            self.assertIn(cls.NAME, output)
            self.assertIn(cls.__name__, output)
        self.assertIn(StandardFineStrategy.NAME + "  <- ОСНОВНИЙ", output)

    def test_calculator(self):
        output = run(":memory:", "10", "3", "60", "3", "0")
        self.assertIn("90.00 грн  " + StandardFineStrategy.NAME
                      + "  <- основний, буде застосовано", output)
        self.assertIn("60.00 грн  " + GraceDayFineStrategy.NAME, output)
        self.assertIn("45.00 грн  " + RegularClientFineStrategy.NAME, output)

    def test_calculator_wrong_input_asks_again(self):
        output = run(":memory:", "10", "3", "0", "abc", "60", "-2", "3", "0")
        self.assertIn("ціна має бути більшою за 0", output)
        self.assertIn("«abc» не є ціною", output)
        self.assertIn("число має бути не менше 0", output)
        self.assertIn("90.00 грн", output)

    def test_change_tariff_cancel_and_same(self):
        output = run(":memory:", "10", "2", "", "2", "1", "2", "3", "ні", "0")
        self.assertIn("Тариф не змінено.", output)
        self.assertIn("Цей тариф уже основний", output)
        self.assertNotIn("Основний тариф змінено", output)

    def test_change_tariff_wrong_number(self):
        output = run(":memory:", "10", "2", "4", "3", "так", "0")
        self.assertIn("число має бути не більше 3", output)
        self.assertIn("Основний тариф змінено: " + CappedFineStrategy.NAME, output)

    def test_fine_for_rental_no_active(self):
        output = run(":memory:", "10", "4", "0")
        self.assertIn(main.NO_ACTIVE_RENTALS, output)

    def test_return_plan_shows_zero_fine(self):
        db = Database(":memory:")
        service = RentalService(db)
        game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, PRICE, 2))
        client = service.register_client(Client("Олена", "+380931112233"))
        service.set_fine_tariff("grace")
        rental = service.issue_game(client.id, game.id, 3, DAY)
        plan = service.prepare_return(rental.id, DAY + timedelta(days=4))
        text = main.format_return_plan(plan)
        self.assertIn("Тариф: " + GraceDayFineStrategy.NAME, text)
        self.assertIn("штраф не нараховується", text)
        db.close()


if __name__ == "__main__":
    unittest.main()
