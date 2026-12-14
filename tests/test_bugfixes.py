"""День 19: регресійні тести виправлених дефектів (docs/bug-reports.md).

BUG-01: Ctrl+D (Windows: Ctrl+Z, Enter) у полі введення або в підменю
давав «Непередбачена помилка (EOFError)» і запис у errors.log.
Очікувано (V-16): «Скасовано, нічого не збережено.», errors.log не створено.

У тестах Ctrl+D імітується так само, як його бачить Python: input()
кидає EOFError.
"""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main
from database import Database
from models import Client, Game


class Bug01CtrlDTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "errors.log")
        self.db_path = os.path.join(self.tmp.name, "test.db")
        db = Database(self.db_path)
        db.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50, 2))
        db.add_client(Client("Коваленко Олена", "+380931112233"))
        db.close()

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *answers):
        """main() з підставленим введенням; EOFError() у списку = Ctrl+D."""
        out = io.StringIO()
        with patch.object(main, "ERROR_LOG", self.log), \
                patch("builtins.input", side_effect=list(answers)), \
                redirect_stdout(out):
            main.main(self.db_path)
        return out.getvalue()

    def rentals_count(self):
        db = Database(self.db_path)
        try:
            return len(db.list_rentals())
        finally:
            db.close()

    def assert_no_crash_message(self, output):
        self.assertNotIn("Непередбачена помилка", output)
        self.assertNotIn("EOFError", output)
        self.assertFalse(os.path.exists(self.log), "errors.log не має створюватися")

    def test_ctrl_d_in_issue_field_cancels(self):
        # 3 (Видати гру), ID клієнта 1, на «ID гри:» Ctrl+D, далі вихід
        output = self.run_main("3", "1", EOFError(), "0")
        self.assertIn(main.CANCELLED, output)
        self.assert_no_crash_message(output)
        self.assertIn("Роботу завершено", output)
        self.assertEqual(self.rentals_count(), 0)  # дані не змінено

    def test_ctrl_d_in_add_game_form_cancels(self):
        output = self.run_main("1", "2", "Каркасон", EOFError(), "1", "0", "0")
        self.assertIn(main.CANCELLED, output)
        self.assertNotIn("Каркасон (", output)  # гру не додано
        self.assert_no_crash_message(output)

    def test_ctrl_d_in_submenu_returns_to_main_menu(self):
        # 1 (Каталог ігор), на «Оберіть дію:» Ctrl+D -> головне меню, далі 0
        output = self.run_main("1", EOFError(), "0")
        self.assert_no_crash_message(output)
        self.assertGreaterEqual(output.count("ГОЛОВНЕ МЕНЮ"), 2)
        self.assertIn("Роботу завершено", output)

    def test_end_of_piped_input_finishes_cleanly(self):
        # як у протоколі extra-02: printf "3\n1\n" | python main.py
        # після кінця введення кожен наступний input() теж дає EOFError
        answers = iter(["3", "1"])

        def fake_input(prompt=""):
            try:
                return next(answers)
            except StopIteration:
                raise EOFError from None

        out = io.StringIO()
        with patch.object(main, "ERROR_LOG", self.log), \
                patch("builtins.input", fake_input), redirect_stdout(out):
            main.main(self.db_path)
        output = out.getvalue()
        self.assertIn(main.CANCELLED, output)
        self.assertIn("Роботу завершено", output)
        self.assert_no_crash_message(output)

    def test_ctrl_c_still_cancels(self):
        # регресія: старе правильне поводження Ctrl+C не зламалося
        output = self.run_main("3", "1", KeyboardInterrupt(), "0")
        self.assertIn(main.CANCELLED, output)
        self.assert_no_crash_message(output)


if __name__ == "__main__":
    unittest.main()
