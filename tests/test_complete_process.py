"""Тести Дня 10: завершення бізнес-процесу і контроль результатів.

Перевіряємо, що:
  * повернення завершує прокат: статус «Повернено», примірник на полиці,
    штраф при запізненні, запис в історії (таблиця operations);
  * повторне або недопустиме завершення відхиляється, і база НЕ змінюється;
  * скасування працює лише за правилом BR-20, запис прокату лишається;
  * усі пов'язані таблиці оновлюються в одній транзакції (ROLLBACK при збої);
  * стара база (без CANCELLED і operations) оновлюється без втрати даних.
"""

import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

import main
from database import Database
from models import Client, Game, OperationType, RentalStatus
from services import RentalService

DAY = date(2026, 12, 1)
S = RentalStatus
OP = OperationType


class CompleteProcessTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(
            Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, total_copies=2))
        self.client = self.service.register_client(
            Client("Коваленко Олена", "+380931112233"))

    def tearDown(self):
        self.db.close()

    def issue(self, days=3, issue_date=DAY, game=None):
        game = game or self.game
        return self.service.issue_game(self.client.id, game.id, days, issue_date)

    def snapshot(self):
        """Стан усіх таблиць, які змінює завершення прокату."""
        return (
            [(r.id, r.status, r.return_date) for r in self.db.list_rentals()],
            [(g.id, g.available_copies) for g in self.db.list_games(order_by="id")],
            [(f.id, f.is_paid) for f in self.db.list_fines()],
            len(self.db.list_operations()),
        )

    def assert_rejected(self, message, action, *args):
        before = self.snapshot()
        with self.assertRaises(ValueError) as ctx:
            action(*args)
        self.assertIn(message, str(ctx.exception))
        self.assertEqual(self.snapshot(), before)  # база не змінилась

    def history(self, rental_id):
        return [(o.op_type, o.status_from, o.status_to)
                for o in self.db.list_operations(rental_id)]

    # ---------- повернення: успішні сценарії ----------

    def test_return_on_time(self):
        rental = self.issue(3)
        fine = self.service.return_game(rental.id, DAY + timedelta(days=2))
        self.assertIsNone(fine)
        result = self.service.return_summary(rental.id)
        self.assertEqual(result.rental.status, S.RETURNED)
        self.assertEqual(result.rental.return_date, DAY + timedelta(days=2))
        self.assertEqual(result.game.available_copies, 2)   # примірник на полиці
        self.assertEqual(result.active_count, 0)
        self.assertIsNone(result.fine)
        self.assertEqual(self.history(rental.id), [
            (OP.ISSUE, None, S.ISSUED),
            (OP.RETURN, S.ISSUED, S.RETURNED),
        ])

    def test_return_late_creates_fine_and_history(self):
        rental = self.issue(3)
        plan = self.service.prepare_return(rental.id, DAY + timedelta(days=5))
        self.assertEqual((plan.days_overdue, plan.fine_amount), (2, 50.0))
        self.assertEqual(self.db.get_rental(rental.id).return_date, None)

        fine = self.service.return_game(rental.id, DAY + timedelta(days=5))
        self.assertEqual(fine.amount, 50.0)  # 2 дні × 50% × 50 грн (BR-09)
        result = self.service.return_summary(rental.id)
        self.assertEqual(result.fine.id, fine.id)
        self.assertEqual(result.unpaid_total, 50.0)
        self.assertEqual(self.history(rental.id), [
            (OP.ISSUE, None, S.ISSUED),
            (OP.OVERDUE, S.ISSUED, S.OVERDUE),      # BR-08
            (OP.RETURN, S.OVERDUE, S.RETURNED),
        ])
        self.assertEqual(self.db.list_operations(rental.id)[-1].amount, 50.0)

    def test_full_cycle_with_fine_payment(self):
        rental = self.issue(3)
        fine = self.service.return_game(rental.id, DAY + timedelta(days=5))
        with self.assertRaisesRegex(ValueError, "несплачений штраф"):  # BR-04
            self.issue(1, DAY + timedelta(days=5))
        self.service.pay_fine(fine.id, DAY + timedelta(days=5))
        self.assertTrue(self.db.get_fine(fine.id).is_paid)
        self.assertEqual(self.history(rental.id)[-1], (OP.FINE_PAID, S.RETURNED, S.RETURNED))
        self.issue(1, DAY + timedelta(days=5))  # тепер можна знову

    # ---------- повернення: відхилені сценарії ----------

    def test_repeated_return_rejected(self):  # BR-10
        rental = self.issue(3)
        self.service.return_game(rental.id, DAY)
        self.assert_rejected("Повторне повернення неможливе",
                             self.service.return_game, rental.id, DAY)

    def test_return_cancelled_rejected(self):
        rental = self.issue(3)
        self.service.cancel_rental(rental.id, today=DAY)
        self.assert_rejected("скасовано, повертати нічого",
                             self.service.return_game, rental.id, DAY)

    def test_return_before_issue_rejected(self):  # BR-07
        rental = self.issue(3)
        self.assert_rejected("раніше дати видачі",
                             self.service.return_game, rental.id, DAY - timedelta(days=1))

    def test_return_not_found(self):
        self.assert_rejected("не знайдено", self.service.return_game, 99, DAY)

    def test_db_guard_against_double_finish(self):
        rental = self.issue(3)
        self.service.return_game(rental.id, DAY)
        stale = self.db.get_rental(rental.id)
        stale.status = S.RETURNED
        # у базі прокат уже закрито: UPDATE з умовою на статус не змінить рядок
        self.assertEqual(self.db.finish_rental(stale, [S.ISSUED, S.OVERDUE]), 0)

    def test_rollback_when_game_update_fails(self):
        rental = self.issue(3)
        game = self.db.get_game(self.game.id)
        game.available_copies = game.total_copies  # дані «зіпсовано»
        self.db.update_game(game)
        self.service.check_overdue(DAY + timedelta(days=5))  # BR-08 окремо
        self.assert_rejected("дані не узгоджені",
                             self.service.return_game, rental.id, DAY + timedelta(days=5))
        self.assertEqual(self.db.get_rental(rental.id).status, S.OVERDUE)
        self.assertEqual(self.db.list_fines(), [])

    # ---------- скасування за бізнес-правилом BR-20 ----------

    def test_cancel_same_or_next_day(self):
        first = self.issue(3)
        game = self.service.cancel_rental(first.id, today=DAY)
        self.assertEqual(game.available_copies, 2)
        self.assertEqual(self.db.get_rental(first.id).status, S.CANCELLED)
        self.assertEqual(self.history(first.id)[-1], (OP.CANCEL, S.ISSUED, S.CANCELLED))
        second = self.issue(3)  # BR-06: скасований прокат не заважає взяти гру знову
        self.service.cancel_rental(second.id, today=DAY + timedelta(days=1))
        self.assertEqual(self.db.count_rentals(client_id=self.client.id), 2)

    def test_cancel_too_late_rejected(self):
        rental = self.issue(5)
        self.assert_rejected("лише в день видачі або наступного дня",
                             self.service.cancel_rental, rental.id,
                             DAY + timedelta(days=2))

    def test_cancel_twice_rejected(self):
        rental = self.issue(3)
        self.service.cancel_rental(rental.id, today=DAY)
        self.assert_rejected("уже скасовано",
                             self.service.cancel_rental, rental.id, DAY)

    def test_cancel_returned_rejected(self):
        rental = self.issue(3)
        self.service.return_game(rental.id, DAY)
        self.assert_rejected("Гру вже повернено",
                             self.service.cancel_rental, rental.id, DAY)

    def test_cancelled_rental_keeps_game_history(self):  # BR-12
        rental = self.issue(3)
        self.service.cancel_rental(rental.id, today=DAY)
        self.assertEqual(self.service.game_delete_check(self.game.id), "deactivate")

    # ---------- історія і пов'язані записи ----------

    def test_extend_logged(self):
        rental = self.issue(3)
        self.service.change_rental_days(rental.id, 5, today=DAY)
        last = self.db.list_operations(rental.id)[-1]
        self.assertEqual(last.op_type, OP.EXTEND)
        self.assertEqual(last.amount, 100.0)
        self.assertIn("строк 3 → 5 дн.", last.note)

    def test_history_with_names(self):
        rental = self.issue(3)
        self.service.return_game(rental.id, DAY)
        rows = self.service.operation_history(client_id=self.client.id)
        self.assertEqual([r[0].op_type for r in rows], [OP.ISSUE, OP.RETURN])
        self.assertEqual(rows[0][1:], ("Діксіт", "Коваленко Олена"))
        with self.assertRaisesRegex(ValueError, "не знайдено"):
            self.service.operation_history(rental_id=99)

    def test_delete_client_removes_history(self):
        rental = self.issue(3)
        self.service.return_game(rental.id, DAY)
        self.service.delete_client(self.client.id)
        self.assertEqual(self.db.counts()["operations"], 0)


class MigrationTest(unittest.TestCase):
    """Стара база після Дня 9: rentals без CANCELLED, немає таблиці operations."""

    OLD_RENTALS = """CREATE TABLE rentals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id INTEGER NOT NULL REFERENCES games(id),
        client_id INTEGER NOT NULL REFERENCES clients(id),
        issue_date TEXT NOT NULL, due_date TEXT NOT NULL, return_date TEXT,
        cost REAL NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('ISSUED', 'OVERDUE', 'RETURNED')))"""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)
        db = Database(self.path)
        service = RentalService(db)
        game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = service.register_client(Client("Олена", "+380931112233"))
        rental = service.issue_game(client.id, game.id, 3, DAY)
        fine = service.return_game(rental.id, DAY + timedelta(days=5))  # зі штрафом
        service.pay_fine(fine.id, DAY + timedelta(days=5))
        service.issue_game(client.id, game.id, 3, DAY + timedelta(days=5))
        db.close()
        # робимо з неї «стару» базу
        con = sqlite3.connect(self.path)
        con.executescript(f"""
            PRAGMA foreign_keys = OFF;
            DROP TABLE operations;
            CREATE TABLE r_copy AS SELECT * FROM rentals;
            DROP TABLE rentals;
            {self.OLD_RENTALS};
            INSERT INTO rentals SELECT * FROM r_copy;
            DROP TABLE r_copy;
        """)
        con.close()

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_old_database_upgraded(self):
        db = Database(self.path)
        self.assertIn("operations", db.table_names())
        self.assertEqual(db.counts()["rentals"], 2)
        self.assertEqual(db.counts()["fines"], 1)
        self.assertEqual(db.get_rental(1).status, S.RETURNED)
        self.assertEqual(db.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(db.connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        RentalService(db).cancel_rental(2, today=DAY + timedelta(days=5))
        self.assertEqual(db.get_rental(2).status, S.CANCELLED)
        self.assertFalse(db.migrate_rentals_status())  # вдруге нічого не робить
        db.close()


# ---------- через меню ----------

GAME = ["1", "2", "Діксіт", "Вечірка", "3", "8", "8", "50", "2", "0"]
GAME_2 = ["1", "2", "Каркасон", "Стратегія", "2", "5", "7", "40", "1", "0"]
CLIENT = ["2", "2", "Коваленко Олена", "+380931112233", "", "0"]


def run(*answers):
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(":memory:")
    return out.getvalue()


class MenuCompleteTest(unittest.TestCase):
    def test_return_on_time_and_repeat_rejected(self):
        output = run(*GAME, *GAME_2, *CLIENT,
                     "3", "1", "1", "3", "так",
                     "3", "1", "2", "2", "так",
                     "4", "9", "1", "", "так",      # 9 не знайдено -> 1, сьогодні
                     "4", "1")                      # повторне повернення
        self.assertIn("прокат з ID 9 не знайдено. Спробуйте ще раз", output)
        self.assertIn("Повернено вчасно, штрафу немає", output)
        self.assertIn("Гру повернено, прокат 1 закрито", output)
        self.assertIn("Гра «Діксіт»: вільно 2/2", output)
        self.assertIn("активних прокатів: 1 з 3", output)
        self.assertIn("Прокат 1 уже закрито: гру повернено", output)
        self.assertIn("Повторне повернення неможливе", output)

    def test_return_not_confirmed(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "так",
                     "4", "1", "", "ні", "8", "1", "0")
        self.assertIn(main.RETURN_NOT_CONFIRMED, output)
        self.assertIn("150.00 грн, Видано", output)

    def test_nothing_to_return_or_pay(self):
        output = run("4", "6")
        self.assertIn(main.NO_ACTIVE_RENTALS, output)
        self.assertIn(main.NO_UNPAID_FINES, output)

    def test_cancel_and_history_in_menu(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "так",
                     "8", "5", "1", "так", "5", "1", "6", "", "0")
        self.assertIn("Прокат 1 скасовано, «Діксіт»: вільно 2/2", output)
        self.assertIn("Прокат 1 уже скасовано, повторне скасування неможливе", output)
        self.assertIn("Видача, — → Видано, 150.00 грн", output)
        self.assertIn("Скасування, Видано → Скасовано", output)


class MenuLateReturnTest(unittest.TestCase):
    """Прострочений прокат: видано 10 днів тому на 3 дні."""

    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        game = self.service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = self.service.register_client(Client("Олена", "+380931112233"))
        self.issued = date.today() - timedelta(days=10)
        self.rental = self.service.issue_game(client.id, game.id, 3, self.issued)

    def tearDown(self):
        self.db.close()

    def call(self, function, *answers):
        """Виклик пункту меню: усе, що надруковано, плюс повернений текст."""
        out = io.StringIO()
        with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
            result = function(self.service)
        return out.getvalue() + result

    def test_late_return_fine_and_payment(self):
        text = self.call(main.return_game, "1", "2020-01-01", "", "так")
        self.assertIn("Прострочено 7 дн.", text)
        self.assertIn("7 дн., 175.00 грн, НЕ сплачено", text)
        self.assertIn("Поки їх не сплачено, нові ігри не видаються", text)
        text = self.call(main.pay_fine, "1", "так")
        self.assertIn("Боргів немає, клієнту знову можна видавати ігри", text)
        self.assertEqual(self.call(main.pay_fine), main.NO_UNPAID_FINES)  # повторно
        kinds = [o.op_type for o in self.db.list_operations(self.rental.id)]
        self.assertEqual(kinds, [OP.ISSUE, OP.OVERDUE, OP.RETURN, OP.FINE_PAID])

    def test_cancel_overdue_rejected(self):
        text = self.call(main.cancel_rental, "1")
        self.assertIn("а цей «Прострочено»", text)
        self.assertIn("Оформіть повернення", text)
        self.assertEqual(self.db.get_rental(self.rental.id).status, S.OVERDUE)


if __name__ == "__main__":
    unittest.main()
