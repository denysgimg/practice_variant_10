"""Тести консольного меню (День 5)."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main
from database import Database
from main import NOT_IMPLEMENTED
from services import RentalService


def run_with_input(*answers):
    """Запускає main() з підставленим введенням, повертає виведений текст."""
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
        main.main(":memory:")
    return out.getvalue()


class MenuTest(unittest.TestCase):
    def test_menu_has_at_least_8_items(self):
        self.assertGreaterEqual(len(main.build_menu(RentalService(Database(":memory:")))), 8)

    def test_exit(self):
        output = run_with_input("0")
        self.assertIn("Роботу завершено", output)

    def test_every_item_shows_placeholder(self):
        keys = list(main.build_menu(RentalService(Database(":memory:"))))
        output = run_with_input(*keys, "0")
        self.assertEqual(output.count(NOT_IMPLEMENTED), len(keys))

    def test_wrong_item(self):
        output = run_with_input("42", "abc", "", "0")
        self.assertEqual(output.count("Помилка"), 3)
        self.assertIn("Роботу завершено", output)

    def test_repeated_choice(self):
        output = run_with_input("3", "3", "5", "3", "0")
        self.assertEqual(output.count(NOT_IMPLEMENTED), 4)

    def test_end_of_input_does_not_crash(self):
        out = io.StringIO()
        with patch("builtins.input", side_effect=EOFError), redirect_stdout(out):
            main.main(":memory:")  # Ctrl+D / Ctrl+Z: кінець введення
        output = out.getvalue()
        self.assertIn("Роботу завершено", output)


if __name__ == "__main__":
    unittest.main()
