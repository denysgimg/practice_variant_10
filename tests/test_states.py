"""Тести Дня 11: стани прокату (скінченний автомат, docs/states.md).

Перевіряємо, що:
  * у прокату 4 стани, з них 2 кінцеві; таблиця переходів TRANSITIONS
    дозволяє рівно 4 переходи, усі інші заборонені (InvalidTransition);
  * події (строк минув, повернення, скасування) змінюють стан за таблицею;
  * таблиця дозволених переходів збережена в SQLite (status_transitions),
    а тригери бази не пропускають заборонений перехід навіть прямим UPDATE;
  * стан зберігається у файлі бази і після перезапуску той самий;
  * сервіс спершу перевіряє таблицю переходів, потім бізнес-правила
    (умови на діаграмі), і при відмові база НЕ змінюється;
  * меню «Прокати → 7» показує стан і відхиляє недозволений перехід.
"""

import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from itertools import product
from unittest.mock import patch

import main
from database import Database
from models import (TRANSITIONS, Client, Game, InvalidTransition, OperationType,
                    Rental, RentalEvent, RentalStatus, event_for)
from services import RentalService

S = RentalStatus
E = RentalEvent
OP = OperationType
DAY = date(2026, 12, 1)

ALLOWED = {
    (S.ISSUED, S.OVERDUE), (S.ISSUED, S.RETURNED), (S.ISSUED, S.CANCELLED),
    (S.OVERDUE, S.RETURNED),
}


def make_rental(status=S.ISSUED):
    return Rental(game_id=1, client_id=1, issue_date=DAY,
                  due_date=DAY + timedelta(days=3), cost=150.0, status=status, id=1)


class StateMachineModelTest(unittest.TestCase):
    def test_four_states_two_final(self):
        self.assertEqual(len(S), 4)
        self.assertEqual([s for s in S if s.is_final()], [S.RETURNED, S.CANCELLED])

    def test_transition_table(self):
        pairs = {(old, new) for (old, _), new in TRANSITIONS.items()}
        self.assertEqual(pairs, ALLOWED)

    def test_every_pair_checked(self):
        """Усі 16 пар «стан → стан»: дозволені лише 4 з таблиці."""
        for old, new in product(S, S):
            rental = make_rental(old)
            with self.subTest(old=old, new=new):
                if (old, new) in ALLOWED:
                    rental.change_status(new)
                    self.assertEqual(rental.status, new)
                else:
                    with self.assertRaises(InvalidTransition):
                        rental.change_status(new)
                    self.assertEqual(rental.status, old)  # стан не змінився

    def test_final_states_have_no_exits(self):
        for final in (S.RETURNED, S.CANCELLED):
            self.assertEqual(final.allowed_targets(), [])
            self.assertEqual(len(final.forbidden_targets()), 3)

    def test_events(self):
        rental = make_rental()
        self.assertEqual(rental.allowed_events(),
                         [E.MARK_OVERDUE, E.RETURN, E.CANCEL])
        self.assertEqual(rental.apply(E.MARK_OVERDUE), S.OVERDUE)
        self.assertEqual(rental.allowed_events(), [E.RETURN])
        with self.assertRaises(InvalidTransition):
            rental.apply(E.CANCEL)  # прострочений не скасовується
        self.assertEqual(rental.apply(E.RETURN), S.RETURNED)
        self.assertEqual(rental.allowed_events(), [])

    def test_event_for(self):
        self.assertEqual(event_for(S.OVERDUE, S.RETURNED), E.RETURN)
        self.assertIsNone(event_for(S.RETURNED, S.ISSUED))

    def test_error_messages(self):
        with self.assertRaises(InvalidTransition) as ctx:
            make_rental(S.RETURNED).change_status(S.ISSUED)
        self.assertIn("«Повернено» → «Видано»", str(ctx.exception))
        self.assertIn("кінцевим станом", str(ctx.exception))
        with self.assertRaises(InvalidTransition) as ctx:
            make_rental(S.OVERDUE).change_status(S.CANCELLED)
        self.assertIn("тільки поверненням", str(ctx.exception))
        self.assertIn("Дозволено: «Повернено»", str(ctx.exception))

    def test_cancel_after_return_rejected(self):
        rental = make_rental()
        rental.close(DAY + timedelta(days=1))
        with self.assertRaises(InvalidTransition):
            rental.cancel()
        self.assertEqual(rental.status, S.RETURNED)


class StateInDatabaseTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        game = self.service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = self.service.register_client(Client("Олена", "+380931112233"))
        self.rental = self.service.issue_game(client.id, game.id, 3, DAY)

    def tearDown(self):
        self.db.close()

    def raw_status(self):
        return self.db.connection.execute(
            "SELECT status FROM rentals WHERE id = ?", (self.rental.id,)).fetchone()[0]

    def raw_update(self, status):
        self.db.connection.execute("UPDATE rentals SET status = ? WHERE id = ?",
                                   (status, self.rental.id))

    def test_rules_table_matches_code(self):
        rows = {(old, new) for old, new, _ in self.db.allowed_transitions()}
        self.assertEqual(rows, ALLOWED)
        self.assertEqual([new for _, new, _ in self.db.allowed_transitions(S.OVERDUE)],
                         [S.RETURNED])

    def test_rules_not_duplicated_on_reopen(self):
        self.db.create_state_rules()
        self.assertEqual(len(self.db.allowed_transitions()), 4)

    def test_trigger_blocks_forbidden_update(self):
        self.service.return_game(self.rental.id, DAY)
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            self.raw_update("ISSUED")  # прямо в SQL, повз Python
        self.assertIn("Недопустимий перехід", str(ctx.exception))
        self.assertEqual(self.raw_status(), "RETURNED")

    def test_trigger_blocks_overdue_to_cancelled(self):
        self.raw_update("OVERDUE")  # дозволено
        with self.assertRaises(sqlite3.IntegrityError):
            self.raw_update("CANCELLED")
        self.assertEqual(self.raw_status(), "OVERDUE")

    def test_trigger_allows_same_status(self):
        self.raw_update("ISSUED")  # зміна строку не міняє стан
        self.assertEqual(self.raw_status(), "ISSUED")

    def test_new_rental_must_be_issued(self):
        rental = make_rental(S.RETURNED)
        rental.id = None
        with self.assertRaises(ValueError) as ctx:
            self.db.add_rental(rental)
        self.assertIn("База даних відхилила", str(ctx.exception))
        self.assertEqual(len(self.db.list_rentals()), 1)

    def test_update_rental_with_forbidden_status(self):
        stale = self.db.get_rental(self.rental.id)
        self.service.cancel_rental(self.rental.id, DAY)
        stale.status = S.RETURNED  # об'єкт застарів: у базі вже «Скасовано»
        with self.assertRaises(ValueError):
            self.db.update_rental(stale)
        self.assertEqual(self.db.get_rental(self.rental.id).status, S.CANCELLED)


class StatePersistenceTest(unittest.TestCase):
    """Стан зберігається у файлі і після перезапуску програми той самий."""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_state_survives_restart(self):
        db = Database(self.path)
        service = RentalService(db)
        game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = service.register_client(Client("Олена", "+380931112233"))
        rental = service.issue_game(client.id, game.id, 3, DAY)
        service.check_overdue(DAY + timedelta(days=5))
        db.close()

        db = Database(self.path)  # «перезапуск»
        self.assertEqual(db.get_rental(rental.id).status, S.OVERDUE)
        with self.assertRaises(sqlite3.IntegrityError):  # тригер теж зберігся
            db.connection.execute("UPDATE rentals SET status = 'ISSUED'")
        db.close()

    def test_old_database_gets_rules(self):
        """База Дня 10 (без status_transitions і тригерів) оновлюється сама."""
        db = Database(self.path)
        db.connection.executescript("""
            DROP TRIGGER rentals_status_transition;
            DROP TRIGGER rentals_initial_status;
            DROP TABLE status_transitions;""")
        db.close()
        db = Database(self.path)
        self.assertEqual(len(db.allowed_transitions()), 4)
        names = [r[0] for r in db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' ORDER BY name")]
        state_triggers = [n for n in names if "_check_" not in n]  # без тригерів Дня 12
        self.assertEqual(state_triggers,
                         ["rentals_initial_status", "rentals_status_transition"])
        db.close()


class StateServiceTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        self.client = self.service.register_client(Client("Олена", "+380931112233"))
        self.rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)

    def tearDown(self):
        self.db.close()

    def snapshot(self):
        return ([(r.id, r.status) for r in self.db.list_rentals()],
                self.db.get_game(self.game.id).available_copies,
                len(self.db.list_fines()), len(self.db.list_operations()))

    def assert_rejected(self, error, message, target, today):
        before = self.snapshot()
        with self.assertRaises(error) as ctx:
            self.service.change_state(self.rental.id, target, today)
        self.assertIn(message, str(ctx.exception))
        self.assertEqual(self.snapshot(), before)  # база не змінилась

    def test_overdue_to_issued_rejected(self):
        self.service.check_overdue(DAY + timedelta(days=5))
        self.assert_rejected(InvalidTransition, "«Прострочено» → «Видано»",
                             S.ISSUED, DAY + timedelta(days=5))

    def test_overdue_to_cancelled_rejected(self):
        self.service.check_overdue(DAY + timedelta(days=5))
        self.assert_rejected(InvalidTransition, "тільки поверненням",
                             S.CANCELLED, DAY + timedelta(days=5))

    def test_same_state_rejected(self):
        self.assert_rejected(InvalidTransition, "уже має стан «Видано»",
                             S.ISSUED, DAY)

    def test_final_state_rejected(self):
        self.service.change_state(self.rental.id, S.CANCELLED, DAY)
        for target in (S.ISSUED, S.OVERDUE, S.RETURNED):
            self.assert_rejected(InvalidTransition, "кінцевим станом", target, DAY)

    def test_guard_overdue_is_automatic(self):
        self.assert_rejected(ValueError, "встановлюється автоматично",
                             S.OVERDUE, DAY + timedelta(days=1))

    def test_guard_cancel_period(self):  # BR-20
        self.assert_rejected(ValueError, "лише в день видачі",
                             S.CANCELLED, DAY + timedelta(days=2))

    def test_allowed_return_from_overdue(self):
        rental = self.service.change_state(self.rental.id, S.RETURNED,
                                           DAY + timedelta(days=5))
        self.assertEqual(rental.status, S.RETURNED)
        self.assertEqual(self.db.get_fine_by_rental(rental.id).days_overdue, 2)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    def test_allowed_cancel(self):
        rental = self.service.change_state(self.rental.id, S.CANCELLED, DAY)
        self.assertEqual(rental.status, S.CANCELLED)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    def test_rental_state_options_and_history(self):
        state = self.service.rental_state(self.rental.id, DAY + timedelta(days=5))
        self.assertEqual(state.rental.status, S.OVERDUE)
        self.assertEqual(state.since, DAY + timedelta(days=5))
        options = {o.target: (o.allowed, o.in_table) for o in state.options}
        self.assertEqual(options, {S.ISSUED: (False, False),
                                   S.RETURNED: (True, True),
                                   S.CANCELLED: (False, False)})
        self.assertEqual([(o.status_from, o.status_to) for o in state.history],
                         [(None, S.ISSUED), (S.ISSUED, S.OVERDUE)])

    def test_rental_state_guard_option(self):
        state = self.service.rental_state(self.rental.id, DAY + timedelta(days=2))
        overdue = [o for o in state.options if o.target == S.OVERDUE][0]
        self.assertEqual((overdue.allowed, overdue.in_table), (False, True))

    def test_history_has_only_state_changes(self):
        self.service.change_rental_days(self.rental.id, 5, DAY)  # стан той самий
        state = self.service.rental_state(self.rental.id, DAY)
        self.assertEqual([o.op_type for o in state.history], [OP.ISSUE])

    def test_not_found(self):
        with self.assertRaises(ValueError):
            self.service.rental_state(99)


class StateMenuTest(unittest.TestCase):
    """Меню «Прокати → 7»: прострочений прокат (видано 10 днів тому на 3 дні)."""

    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        game = self.service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = self.service.register_client(Client("Олена", "+380931112233"))
        self.rental = self.service.issue_game(
            client.id, game.id, 3, date.today() - timedelta(days=10))

    def tearDown(self):
        self.db.close()

    def call(self, *answers):
        out = io.StringIO()
        with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
            result = main.rental_state(self.service)
        return out.getvalue() + result

    def status(self):
        return self.db.get_rental(self.rental.id).status

    def test_card_and_forbidden_transition(self):
        text = self.call("1", "1")
        self.assertIn("Поточний стан: «Прострочено»", text)
        self.assertIn("+ дозволено  → «Повернено»", text)
        self.assertIn("- заборонено → «Скасовано»", text)
        self.assertIn("«Видано» → «Прострочено» (Прострочення)", text)
        self.assertIn("Помилка: Недопустимий перехід стану прокату 1", text)
        self.assertIn(main.STATE_NOT_CHANGED, text)
        self.assertEqual(self.status(), S.OVERDUE)

    def test_wrong_number_asked_again(self):
        text = self.call("1", "7", "")
        self.assertIn("введіть номер стану від 1 до 4", text)
        self.assertTrue(text.endswith(main.STATE_NOT_CHANGED))

    def test_allowed_transition_return(self):
        text = self.call("1", "3", "так")
        self.assertIn("Перевірка пройдена, буде оформлено повернення", text)
        self.assertIn("«Прострочено» → «Повернено»", text)
        self.assertEqual(self.status(), S.RETURNED)
        text = self.call("1", "4")  # з кінцевого стану
        self.assertIn("кінцевий стан", text)
        self.assertIn("кінцевим станом, з нього переходів немає", text)
        self.assertEqual(self.status(), S.RETURNED)

    def test_return_not_confirmed(self):
        text = self.call("1", "3", "ні")
        self.assertIn(main.RETURN_NOT_CONFIRMED, text)
        self.assertEqual(self.status(), S.OVERDUE)

    def test_menu_item(self):
        out = io.StringIO()
        with patch("builtins.input", side_effect=["8", "7", "1", "", "0", "0"]), \
                redirect_stdout(out):
            main.main(":memory:")
        self.assertIn("7. Стан прокату і переходи", out.getvalue())
        self.assertIn("Прокат з ID 1 не знайдено", out.getvalue())


if __name__ == "__main__":
    unittest.main()
