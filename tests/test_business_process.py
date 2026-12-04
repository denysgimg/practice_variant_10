"""Тести Дня 9: основний бізнес-процес «Видача гри» (UC-03).

Перевіряємо, що операція:
  * працює для коректних даних і змінює ДВІ таблиці (rentals + games);
  * відхиляється при порушенні кожного бізнес-правила (BR-01 – BR-06),
    і тоді база НЕ змінюється;
  * виконується в одній транзакції: якщо другий крок не вдався,
    перший теж скасовується (ROLLBACK).
"""

import io
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

import main
from database import Database
from models import Client, Game, RentalStatus
from services import IssuePlan, MAX_ACTIVE_RENTALS, RentalService

DAY = date(2026, 12, 4)


class IssueServiceTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(
            Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, total_copies=2))
        self.client = self.service.register_client(
            Client("Коваленко Олена", "+380931112233"))

    def tearDown(self):
        self.db.close()

    def add_game(self, title, copies=1):
        return self.service.add_game(Game(title, "Стратегія", 2, 4, 10, 40.0, copies))

    def snapshot(self):
        """Стан таблиць, які змінює видача: кількість прокатів і вільні примірники."""
        return (self.db.counts()["rentals"],
                [(g.id, g.available_copies) for g in self.db.list_games(order_by="id")])

    def assert_rejected(self, message, client_id=None, game_id=None, days=3,
                        issue_date=DAY):
        before = self.snapshot()
        with self.assertRaises(ValueError) as ctx:
            self.service.issue_game(client_id or self.client.id,
                                    game_id or self.game.id, days, issue_date)
        self.assertIn(message, str(ctx.exception))
        self.assertEqual(self.snapshot(), before)  # база не змінилась

    # --- коректні дані ---

    def test_issue_changes_two_tables(self):
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        saved = self.db.get_rental(rental.id)
        self.assertEqual(saved.status, RentalStatus.ISSUED)
        self.assertEqual(saved.due_date, DAY + timedelta(days=3))   # BR-02
        self.assertEqual(saved.cost, 150.0)                         # BR-03
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 1)

    def test_prepare_issue_does_not_change_database(self):
        before = self.snapshot()
        plan = self.service.prepare_issue(self.client.id, self.game.id, 5, DAY)
        self.assertIsInstance(plan, IssuePlan)
        self.assertEqual(plan.cost, 250.0)
        self.assertEqual(plan.due_date, date(2026, 12, 9))
        self.assertEqual(plan.active_count, 0)
        self.assertEqual(self.snapshot(), before)

    def test_issue_summary_read_from_database(self):
        rental = self.service.issue_game(self.client.id, self.game.id, 2, DAY)
        result = self.service.issue_summary(rental.id)
        self.assertEqual(result.game_title, "Діксіт")
        self.assertEqual(result.client_name, "Коваленко Олена")
        self.assertEqual(result.game.available_copies, 1)
        self.assertEqual(result.active_count, 1)

    def test_last_copy_then_no_copies(self):
        other = self.service.register_client(Client("Шевчук Андрій", "+380502223344"))
        third = self.service.register_client(Client("Мельник Ігор", "+380673334455"))
        self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.service.issue_game(other.id, self.game.id, 3, DAY)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 0)
        self.assert_rejected("Немає вільних примірників", client_id=third.id)  # BR-01

    # --- порушення бізнес-правил: відмова, база без змін ---

    def test_unknown_client_or_game(self):
        self.assert_rejected("Клієнта з ID 99 не знайдено", client_id=99)
        self.assert_rejected("Гру з ID 99 не знайдено", game_id=99)

    def test_wrong_days(self):  # BR-02
        for days in (0, -1, 15):
            self.assert_rejected("Строк прокату від 1 до 14 днів", days=days)

    def test_deactivated_game(self):  # BR-01
        self.service.deactivate_game(self.game.id)
        self.assert_rejected("списано")

    def test_overdue_rental_blocks(self):  # BR-04
        old = self.add_game("Каркасон")
        self.service.issue_game(self.client.id, old.id, 2, DAY - timedelta(days=10))
        self.assert_rejected("прострочений прокат")
        # статус прострочення записано в базу під час перевірки
        self.assertEqual(self.db.list_rentals(statuses=[RentalStatus.OVERDUE])[0]
                         .game_id, old.id)

    def test_unpaid_fine_blocks_until_paid(self):  # BR-04
        old = self.add_game("Каркасон")
        rental = self.service.issue_game(self.client.id, old.id, 2,
                                         DAY - timedelta(days=10))
        fine = self.service.return_game(rental.id, DAY - timedelta(days=5))
        self.assert_rejected("несплачений штраф 60.00 грн")
        self.service.pay_fine(fine.id)
        self.service.issue_game(self.client.id, self.game.id, 3, DAY)  # тепер можна

    def test_limit_of_active_rentals(self):  # BR-05
        for i in range(MAX_ACTIVE_RENTALS):
            self.service.issue_game(self.client.id, self.add_game(f"Гра {i}").id, 3, DAY)
        self.assert_rejected(f"вже {MAX_ACTIVE_RENTALS} активні прокати")

    def test_same_game_twice(self):  # BR-06
        self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.assert_rejected("Клієнт ще не повернув цю гру")

    # --- узгодженість змін (транзакція) ---

    def test_rollback_when_insert_fails(self):
        before = self.snapshot()
        with patch.object(self.db, "add_rental", side_effect=RuntimeError("збій")):
            with self.assertRaises(RuntimeError):
                self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        # UPDATE games уже виконався, але ROLLBACK його скасував
        self.assertEqual(self.snapshot(), before)

    def test_copies_taken_after_check(self):
        """Між перевіркою і збереженням останній примірник забрали (інший касир)."""
        game = self.add_game("Каркасон", copies=1)
        real_prepare = self.service.prepare_issue

        def prepare_then_someone_takes_copy(*args, **kwargs):
            plan = real_prepare(*args, **kwargs)
            self.db.connection.execute(
                "UPDATE games SET available_copies = 0 WHERE id = ?", (game.id,))
            self.db.connection.commit()
            return plan

        with patch.object(self.service, "prepare_issue",
                          side_effect=prepare_then_someone_takes_copy):
            with self.assertRaises(ValueError) as ctx:
                self.service.issue_game(self.client.id, game.id, 3, DAY)
        self.assertIn("Немає вільних примірників", str(ctx.exception))
        self.assertEqual(self.db.counts()["rentals"], 0)  # прокат не створено

    def test_take_game_copy_conditions(self):
        self.assertEqual(self.db.take_game_copy(self.game.id), 1)
        self.assertEqual(self.db.take_game_copy(self.game.id), 1)
        self.assertEqual(self.db.take_game_copy(self.game.id), 0)  # примірників 0
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 0)
        self.assertEqual(self.db.take_game_copy(99), 0)


# ---------- через консольне меню ----------

GAME = ["1", "2", "Діксіт", "Вечірка", "3", "8", "8", "50", "2", "0"]
GAME_2 = ["1", "2", "Каркасон", "Стратегія", "2", "5", "7", "40", "1", "0"]
CLIENT = ["2", "2", "Коваленко Олена", "+380931112233", "", "0"]


def run(*answers):
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(":memory:")
    return out.getvalue()


class IssueMenuTest(unittest.TestCase):
    def test_plan_confirm_and_result(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "так")
        self.assertIn("активних прокатів: 0 з 3. Можна видавати", output)
        self.assertIn("Перевірка пройдена, буде оформлено прокат:", output)
        self.assertIn("До сплати: 50.00 × 3 = 150.00 грн", output)
        self.assertIn("Гру видано, ID прокату = 1", output)
        self.assertIn("Гра «Діксіт»: вільно 1/2", output)
        self.assertIn("У клієнта активних прокатів: 1 з 3", output)

    def test_not_confirmed_nothing_saved(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "ні", "8", "1", "0")
        self.assertIn(main.ISSUE_NOT_CONFIRMED, output)
        self.assertIn(main.EMPTY_RENTALS, output)

    def test_unavailable_game_asked_again(self):
        output = run(*GAME_2, *GAME, *CLIENT, *CLIENT[:2], "Шевчук Андрій",
                     "+380502223344", "", "0",
                     "3", "1", "1", "3", "так",      # остання копія Каркасону
                     "3", "2", "1", "2", "3", "так")  # гра 1 недоступна -> гра 2
        self.assertIn("Немає вільних примірників гри «Каркасон». Оберіть іншу гру",
                      output)
        self.assertIn("Гру видано, ID прокату = 2", output)

    def test_limit_refusal_ends_scenario(self):
        games = []
        for title in ("Гра А", "Гра Б", "Гра В", "Гра Г"):
            games += ["1", "2", title, "Інше", "2", "4", "0", "30", "1", "0"]
        issues = []
        for game_id in ("1", "2", "3"):
            issues += ["3", "1", game_id, "2", "так"]
        output = run(*games, *CLIENT, *issues, "3", "1")
        self.assertIn("Відмова: у клієнта вже 3 активні прокати. Прокат не оформлено",
                      output)


if __name__ == "__main__":
    unittest.main()
