"""Тести консольного меню (День 5, оновлено в Дні 7, 13 і 15)."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main
from database import Database
from services import RentalService

# День 15: заглушок більше немає, пункти 5 і 9 реалізовано
EMPTY_DB_ANSWERS = {"5": main.NO_OVERDUE, "9": "Статистика на "}


def run_with_input(*answers):
    """Запускає main() з підставленим введенням, повертає виведений текст."""
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
        main.main(":memory:")
    return out.getvalue()


class MenuTest(unittest.TestCase):
    def test_menu_has_at_least_8_items(self):
        db = Database(":memory:")
        self.assertEqual(len(main.build_menu(RentalService(db))), 10)  # 1–10, усі робочі
        db.close()

    def test_exit(self):
        output = run_with_input("0")
        self.assertIn("Роботу завершено", output)

    def test_no_placeholders_left(self):
        self.assertFalse(hasattr(main, "not_ready"))
        self.assertFalse(hasattr(main, "NOT_IMPLEMENTED"))
        for key, expected in EMPTY_DB_ANSWERS.items():
            output = run_with_input(key, "0")
            self.assertIn(expected, output, key)
            self.assertNotIn("пізніше", output, key)

    def test_wrong_item(self):
        output = run_with_input("42", "abc", "", "0")
        self.assertEqual(output.count("Помилка"), 3)
        self.assertIn("Роботу завершено", output)

    def test_repeated_choice(self):
        output = run_with_input("5", "5", "9", "5", "0")
        self.assertEqual(output.count(main.NO_OVERDUE), 3)
        self.assertEqual(output.count("Статистика на "), 1)

    def test_end_of_input_does_not_crash(self):
        out = io.StringIO()
        with patch("builtins.input", side_effect=EOFError), redirect_stdout(out):
            main.main(":memory:")  # Ctrl+D / Ctrl+Z: кінець введення
        output = out.getvalue()
        self.assertIn("Роботу завершено", output)


if __name__ == "__main__":
    unittest.main()
