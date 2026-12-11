"""Тести Дня 12: валідація введених даних та обробка помилок (docs/validation.md).

Перевіряємо, що:
  * правила полів (models.check_*) відхиляють порожні значення, неправильні
    типи (bool, NaN, нескінченність) і значення поза діапазоном;
  * введення з клавіатури (main.ask_*) пояснює помилку і питає поле ще раз;
  * неправильні пункти меню, неіснуючі ID і завеликі числа не зупиняють
    програму;
  * SQLite сама не пропускає некоректні дані (тригери перевірки, CHECK,
    UNIQUE, FOREIGN KEY, NOT NULL), а її помилки перекладаються в DataError;
  * пошкоджений або заблокований файл бази, непередбачена помилка і Ctrl+C
    посеред транзакції не валять програму і не псують дані.
"""

import io
import math
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest.mock import patch

import database
import main
from database import Database, DataError
from models import (MAX_COPIES, PRICE_MAX, Client, Game, check_email, check_int,
                    check_price, check_text, normalize_phone)
from services import RentalService

DAY = date(2026, 12, 1)


def ask(func, answers, *args, **kwargs):
    """Викликає main.ask_* з підставленим введенням: (результат, виведений текст)."""
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
        result = func(*args, **kwargs)
    return result, out.getvalue()


def run_menu(db_path, *answers):
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
        main.main(db_path)
    return out.getvalue()


def make_db():
    db = Database(":memory:")
    service = RentalService(db)
    game = service.add_game(Game("Каркасон", "Стратегія", 2, 5, 7, 60.0, 2))
    client = service.register_client(Client("Коваленко Олена", "+380931112233"))
    return db, service, game, client


class FieldRulesTest(unittest.TestCase):
    """V-01 – V-06: правила полів у models.py."""

    def test_text_empty_length_control_chars(self):
        for bad in ["", "   ", "А", "x" * 101, "Ка\x00ркасон", "Кар\tкасон", None, 5]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                check_text(bad, "Назва")
        check_text("Го", "Назва")
        check_text("x" * 100, "Назва")

    def test_int_type_and_range(self):
        for bad in [True, 2.5, "3", None, 0, 21]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                check_int(bad, "Гравців", 1, 20)
        check_int(20, "Гравців", 1, 20)

    def test_price_type_nan_inf_range(self):
        for bad in [0, -1, math.nan, math.inf, PRICE_MAX + 0.01, True, "50", None]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                check_price(bad)
        check_price(0.01)
        check_price(PRICE_MAX)

    def test_phone_normalized(self):
        self.assertEqual(normalize_phone("067 123-45-67"), "+380671234567")
        self.assertEqual(normalize_phone("(067) 1234567"), "+380671234567")
        self.assertEqual(normalize_phone("380671234567"), "+380671234567")
        self.assertEqual(normalize_phone("+380 67 123 45 67"), "+380671234567")
        self.assertEqual(normalize_phone("12345"), "12345")  # відхилить check_phone

    def test_email(self):
        for bad in ["ivan", "ivan@", "@ukr.net", "ivan@ukr", "iv an@ukr.net",
                    "ivan@@ukr.net", "ivan@ukr.", "a" * 95 + "@ukr.net"]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                check_email(bad)
        check_email(None)
        check_email("ivan.petrenko@ukr.net")

    def test_classes_use_rules(self):
        with self.assertRaises(ValueError):
            Game("Каркасон", "Стратегія", 2, 5, 7, math.nan, 2).validate()
        with self.assertRaises(ValueError):
            Game("Каркасон", "Стратегія", 2, 5, 7, 60.0, MAX_COPIES + 1).validate()
        with self.assertRaises(ValueError):
            Game("Каркасон", "С", 2, 5, 7, 60.0, 2).validate()
        with self.assertRaises(ValueError):
            Client("Іван Петренко", "+380671234567", "ivan@ukr").validate()


class InputTest(unittest.TestCase):
    """V-07 – V-11: поле з помилкою питається ще раз, решта форми не губиться."""

    def test_int_only_digits(self):
        value, out = ask(main.ask_int, ["", "abc", "2.5", "1e3", "1_000", "٣", "4"],
                         "N: ", 1, 10)
        self.assertEqual(value, 4)
        self.assertEqual(out.count("Помилка"), 6)

    def test_int_range_and_huge_number(self):
        value, out = ask(main.ask_int, ["0", "11", "9" * 30, "10"], "N: ", 1, 10)
        self.assertEqual(value, 10)
        self.assertIn("не менше 1", out)
        self.assertIn("не більше 10", out)
        self.assertIn("занадто велике", out)

    def test_id_limits(self):
        value, out = ask(main.ask_id, ["-3", str(main.MAX_ID + 1), "7"], "ID: ")
        self.assertEqual(value, 7)
        self.assertEqual(out.count("Помилка"), 2)

    def test_price(self):
        answers = ["nan", "inf", "-5", "0", "1e3", "50,555", "10001", "abc", "49,9"]
        value, out = ask(main.ask_price, answers, "Ціна: ")
        self.assertEqual(value, 49.9)
        self.assertEqual(out.count("Помилка"), len(answers) - 1)

    def test_date(self):
        answers = ["20261210", "10.12.2026", "2026-02-30", "2026-13-01",
                   "2026-11-01", "2026-12-31", "2026-12-05"]
        value, out = ask(main.ask_date, answers, "Дата: ",
                         low=date(2026, 12, 1), high=date(2026, 12, 10))
        self.assertEqual(value, date(2026, 12, 5))
        self.assertEqual(out.count("Помилка"), 6)

    def test_text_spaces_and_check(self):
        value, out = ask(main.ask_text, ["  ", "Іван 3", "  Петренко    Іван  "],
                         "ПІБ: ", check=main.check_full_name)
        self.assertEqual(value, "Петренко Іван")
        self.assertIn("поле не може бути порожнім", out)
        self.assertIn("не може містити цифри", out)

    def test_yes_no(self):
        value, out = ask(main.ask_yes_no, ["можливо", "", "ТАК"], "Видалити?")
        self.assertTrue(value)
        self.assertEqual(out.count("введіть «так» або «ні»"), 2)

    def test_cancel_anywhere(self):
        with patch("builtins.input", side_effect=["-"]), redirect_stdout(io.StringIO()):
            with self.assertRaises(main.Cancelled):
                main.ask_int("N: ", 1, 10)

    def test_phone_duplicate_checked_before_save(self):
        db, service, _, client = make_db()
        check = main.phone_checker(service)
        with self.assertRaises(ValueError) as ctx:
            check("+380931112233")
        self.assertIn(f"[{client.id}]", str(ctx.exception))
        main.phone_checker(service, client.id)("+380931112233")  # свій номер можна
        db.close()


class MenuRobustnessTest(unittest.TestCase):
    """V-12 – V-14: меню, неіснуючі ID, програма працює далі."""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)
        db, _, _, _ = make_db()
        db.connection.backup(dst := sqlite3.connect(self.path))
        dst.close()
        db.close()

    def tearDown(self):
        os.remove(self.path)

    def test_wrong_submenu_items(self):
        output = run_menu(self.path, "1", "9", "", "abc", "0", "0")
        self.assertIn("дії «9» немає", output)
        self.assertIn("дії «abc» немає", output)
        self.assertIn("Помилка: нічого не введено", output)
        self.assertIn("Роботу завершено", output)

    def test_not_existing_ids(self):
        output = run_menu(self.path,
                          "1", "3", "99", "0",          # гра
                          "2", "3", "99", "0",          # клієнт
                          "8", "2", "99", "7", "99", "6", "99", "0",  # прокат
                          "0")
        self.assertIn("Гру з ID 99 не знайдено", output)
        self.assertIn("Клієнта з ID 99 не знайдено", output)
        self.assertIn("Прокат з ID 99 не знайдено", output)
        self.assertIn("Роботу завершено", output)

    def test_huge_id_does_not_crash(self):
        """Раніше 20-значний ID давав OverflowError і програма падала."""
        output = run_menu(self.path, "1", "3", "9" * 20, "1", "0", "0")
        self.assertIn("занадто велике", output)
        self.assertIn("Гра:\n  [1] Каркасон", output)

    def test_garbage_does_not_change_data(self):
        before = Database(self.path)
        counts = before.counts()
        before.close()
        output = run_menu(self.path,
                          "x", "", "100", "1", "2", "", "Г", "-",       # додати гру
                          "4", "1", "\x00\x00", "-", "0",               # редагувати
                          "2", "2", "Іван", "12", "-", "0",             # клієнт
                          "3", "abc", "99", "-",                        # видача
                          "6", "8", "6", "1_0", "0", "0")
        self.assertIn("Роботу завершено", output)
        after = Database(self.path)
        self.assertEqual(after.counts(), counts)
        self.assertEqual(after.get_game(1).title, "Каркасон")
        after.close()


class SQLiteConstraintTest(unittest.TestCase):
    """V-15 – V-19: обмеження SQLite і тригери перевірки даних."""

    def setUp(self):
        self.db, self.service, self.game, self.client = make_db()
        self.rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)

    def tearDown(self):
        self.db.close()

    def assert_rejected(self, sql, params=(), kind="rule"):
        with self.assertRaises(DataError) as ctx:
            self.db._execute(sql, params)
        self.assertEqual(ctx.exception.kind, kind, str(ctx.exception))
        return str(ctx.exception)

    def test_triggers_created(self):
        names = [n for n in self.db.trigger_names() if "_check_" in n]
        self.assertEqual(len(names), 2 * len(database.VALIDATION_RULES))

    def test_client_triggers(self):
        sql = ("INSERT INTO clients (full_name, phone, email, registered_at)"
               " VALUES (?, ?, ?, '2026-12-01')")
        self.assertIn("ПІБ", self.assert_rejected(sql, ("І", "+380501112233", None)))
        self.assertIn("+380", self.assert_rejected(sql, ("Іван", "0501112233", None)))
        self.assertIn("email", self.assert_rejected(sql, ("Іван", "+380501112233", "a@b")))
        self.assert_rejected("UPDATE clients SET phone = 'abc'")

    def test_game_triggers_and_checks(self):
        self.assert_rejected("UPDATE games SET price_per_day = 'дорого'")
        self.assert_rejected("UPDATE games SET price_per_day = ?", (PRICE_MAX + 1,))
        self.assert_rejected("UPDATE games SET min_players = 2.5")
        self.assert_rejected("UPDATE games SET max_players = 99")
        self.assert_rejected("UPDATE games SET title = ' '")
        self.assert_rejected("UPDATE games SET price_per_day = -1", kind="check")
        self.assert_rejected("UPDATE games SET available_copies = 5", kind="check")
        self.assertEqual(self.db.get_game(self.game.id).price_per_day, 60.0)

    def test_rental_triggers(self):
        self.assert_rejected("UPDATE rentals SET due_date = '2026-02-30'")
        self.assert_rejected("UPDATE rentals SET due_date = '01.12.2026'")
        self.assert_rejected("UPDATE rentals SET due_date = issue_date")
        self.assert_rejected("UPDATE rentals SET return_date = '2026-11-01'")
        self.assert_rejected("UPDATE rentals SET cost = 0")

    def test_unique_foreign_key_not_null(self):
        self.assert_rejected(
            "INSERT INTO clients (full_name, phone, registered_at)"
            " VALUES ('Інший', '+380931112233', '2026-12-01')", kind="unique")
        self.assert_rejected("DELETE FROM games WHERE id = ?", (self.game.id,),
                             kind="foreign_key")
        self.assert_rejected(
            "INSERT INTO rentals (game_id, client_id, issue_date, due_date, cost,"
            " status) VALUES (999, 1, '2026-12-01', '2026-12-03', 10, 'ISSUED')",
            kind="foreign_key")
        self.assert_rejected(
            "INSERT INTO games (title, genre, min_players, max_players, age_limit,"
            " price_per_day, total_copies, available_copies)"
            " VALUES (NULL, 'Ст', 1, 2, 0, 5, 1, 1)", kind="not_null")

    def test_overflow(self):
        with self.assertRaises(DataError) as ctx:
            self.db.get_game(10 ** 20)
        self.assertEqual(ctx.exception.kind, "overflow")

    def test_raw_sql_also_blocked(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE clients SET full_name = ''")

    def test_integrity_check(self):
        self.assertEqual(self.db.check_integrity(), [])
        self.db.connection.execute("PRAGMA foreign_keys = OFF")
        self.db.connection.execute("UPDATE rentals SET client_id = 777")
        self.db.connection.execute("PRAGMA foreign_keys = ON")
        problems = self.db.check_integrity()
        self.assertEqual(len(problems), 1)
        self.assertIn("rentals", problems[0])

    def test_old_database_gets_validation_triggers(self):
        for name in self.db.trigger_names():
            if "_check_" in name:
                self.db.connection.execute(f"DROP TRIGGER {name}")
        self.db.create_tables()  # те саме, що відкриття старої бази
        names = [n for n in self.db.trigger_names() if "_check_" in n]
        self.assertEqual(len(names), 2 * len(database.VALIDATION_RULES))


class ErrorHandlingTest(unittest.TestCase):
    """V-20 – V-24: помилки не зупиняють програму і не псують дані."""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)

    def tearDown(self):
        for path in (self.path, self.path + "-journal"):
            if os.path.exists(path):
                os.remove(path)

    def test_corrupted_file(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("це не база даних")
        output = run_menu(self.path)  # input() навіть не викликається
        self.assertIn("Файл бази даних пошкоджений або не є базою SQLite", output)
        self.assertIn("Роботу завершено", output)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "це не база даних")

    def test_locked_database(self):
        Database(self.path).close()
        other = sqlite3.connect(self.path)
        other.execute("BEGIN EXCLUSIVE")  # інша програма тримає базу
        try:
            with patch.object(database, "BUSY_TIMEOUT", 0.1):
                db = Database.__new__(Database)
                with self.assertRaises(DataError) as ctx:
                    db.__init__(self.path)
            self.assertEqual(ctx.exception.kind, "locked")
            with patch.object(database, "BUSY_TIMEOUT", 0.1):
                output = run_menu(self.path)
            self.assertIn("Базу даних заблоковано", output)
        finally:
            other.rollback()
            other.close()

    def test_locked_during_work(self):
        db = Database(self.path)
        service = RentalService(db)
        db.connection.execute("PRAGMA busy_timeout = 100")
        other = sqlite3.connect(self.path)
        other.execute("BEGIN EXCLUSIVE")
        try:
            result = main.run_action(lambda: service.add_game(
                Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2)))
        finally:
            other.rollback()
            other.close()
        self.assertIn("Помилка бази даних: Базу даних заблоковано", result)
        self.assertEqual(db.counts()["games"], 0)
        db.close()

    def test_unexpected_error_logged(self):
        log = self.path + ".log"
        with patch.object(main, "ERROR_LOG", log):
            result = main.run_action(lambda: 1 / 0)
        self.assertIn("Непередбачена помилка (ZeroDivisionError)", result)
        self.assertIn("Програма продовжує роботу", result)
        with open(log, encoding="utf-8") as f:
            self.assertIn("ZeroDivisionError", f.read())
        os.remove(log)

    def test_database_error_inside_transaction_rolls_back(self):
        db, service, game, client = make_db()
        error = DataError("Помилка запису", "disk")
        with patch.object(db, "add_operation", side_effect=error):
            result = main.run_action(
                lambda: service.issue_game(client.id, game.id, 3, DAY))
        self.assertIn("Помилка бази даних: Помилка запису", result)
        self.assertEqual(db.get_game(game.id).available_copies, 2)
        self.assertEqual(db.list_rentals(), [])
        db.close()

    def test_ctrl_c_inside_transaction_rolls_back(self):
        db, service, game, client = make_db()
        with patch.object(db, "add_rental", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                service.issue_game(client.id, game.id, 3, DAY)
        db.connection.commit()  # навіть наступний commit не збереже половину
        self.assertEqual(db.get_game(game.id).available_copies, 2)
        self.assertEqual(db.list_rentals(), [])
        db.close()


class BusinessRulesTest(unittest.TestCase):
    """V-25: недопустимі бізнес-операції відхиляються, база не змінюється."""

    def setUp(self):
        self.db, self.service, self.game, self.client = make_db()

    def tearDown(self):
        self.db.close()

    def test_rejected_operations(self):
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        cases = [
            lambda: self.service.issue_game(self.client.id, self.game.id, 0, DAY),
            lambda: self.service.issue_game(self.client.id, 999, 3, DAY),
            lambda: self.service.delete_game(self.game.id),
            lambda: self.service.client_delete_check(self.client.id),
            lambda: self.service.update_game(self.game.id, "Каркасон", "Стратегія",
                                             2, 5, 7, 60.0, 0),
        ]
        counts = self.db.counts()
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                case()
        self.service.return_game(rental.id, DAY)
        with self.assertRaises(ValueError):
            self.service.return_game(rental.id, DAY)  # повторне повернення
        self.assertEqual(self.db.counts()["rentals"], counts["rentals"])
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)


if __name__ == "__main__":
    unittest.main()
