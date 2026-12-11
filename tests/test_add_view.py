"""Тести Дня 7: додавання і перегляд об'єктів через меню, повторне відкриття бази."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import main
from database import RULE_TABLES, SCHEMA, STATE_TRIGGERS, TABLES, Database
from models import Client, Game

# відповіді на питання форм (див. main.add_game / main.add_client)
GAME_1 = ["1", "2", "Діксіт", "Вечірка", "3", "8", "8", "50", "2", "0"]
GAME_2 = ["1", "2", "Каркасон", "Стратегія", "2", "5", "7", "45,5", "1", "0"]
CLIENT_1 = ["2", "2", "Коваленко Олена", "+380931112233", "olena@ukr.net", "0"]
CLIENT_2 = ["2", "2", "Шевчук Андрій", "+380502223344", "", "0"]


def run(*answers, db_path=":memory:"):
    """Запускає main() з підставленим введенням, повертає виведений текст."""
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(db_path)
    return out.getvalue()


class AddAndViewTest(unittest.TestCase):
    def test_empty_lists_show_message(self):
        output = run("1", "1", "0", "2", "1", "0", "8", "1", "0", "3")
        self.assertIn(main.EMPTY_GAMES, output)
        self.assertIn(main.EMPTY_CLIENTS, output)
        self.assertIn(main.EMPTY_RENTALS, output)

    def test_add_several_games_and_view(self):
        output = run(*GAME_1, *GAME_2, "1", "1", "0")
        self.assertIn("Гру додано, ID = 1", output)
        self.assertIn("Гру додано, ID = 2", output)
        self.assertIn("Каталог ігор (усього: 2)", output)
        self.assertIn("[1] Діксіт (Вечірка), 3-8 гравців, 8+, 50.00 грн/день, "
                      "вільно 2/2, доступна", output)
        self.assertIn("[2] Каркасон (Стратегія), 2-5 гравців, 7+, 45.50 грн/день",
                      output)

    def test_wrong_input_is_asked_again(self):
        answers = ["1", "2", "", "Діксіт", "Вечірка", "abc", "0", "3", "2", "8",
                   "8", "-5", "50", "2", "0"]
        output = run(*answers)
        self.assertIn("поле не може бути порожнім", output)
        self.assertIn("«abc» не є цілим числом", output)
        self.assertIn("число має бути не менше 1", output)
        self.assertIn("число має бути не менше 3", output)  # макс < мін
        self.assertIn("ціна має бути більшою за 0", output)
        self.assertIn("Гру додано, ID = 1", output)

    def test_view_game_by_id(self):
        output = run(*GAME_1, *GAME_2, "1", "3", "2", "3", "99", "0")
        self.assertIn("Гра:\n  [2] Каркасон", output)
        self.assertIn("Гру з ID 99 не знайдено", output)

    def test_add_clients_and_view(self):
        output = run(*CLIENT_1, *CLIENT_2, "2", "1", "3", "2", "3", "7", "0")
        self.assertIn("Клієнта зареєстровано, ID = 1", output)
        self.assertIn("Клієнти (усього: 2)", output)
        self.assertIn("[1] Коваленко Олена, тел. +380931112233, "
                      "email: olena@ukr.net", output)
        self.assertIn("[2] Шевчук Андрій, тел. +380502223344, email: —", output)
        self.assertIn("Клієнт:\n  [2] Шевчук Андрій", output)
        self.assertIn("Клієнта з ID 7 не знайдено", output)

    def test_invalid_client_not_saved(self):
        # День 12: телефон перевіряється одразу, поле питається ще раз
        output = run("2", "2", "Іван", "12345", "-", "1", "0")
        self.assertIn("Телефон: формат +380XXXXXXXXX. Спробуйте ще раз", output)
        self.assertIn(main.CANCELLED, output)
        self.assertIn(main.EMPTY_CLIENTS, output)

    def test_duplicate_phone_not_saved(self):
        # День 12: дубль телефону видно одразу, ще до збереження
        output = run(*CLIENT_1, "2", "2", "Інший", "+380931112233", "-", "1", "0")
        self.assertIn("телефон +380931112233 уже має клієнт [1]", output)
        self.assertIn("Клієнти (усього: 1)", output)

    def test_issue_and_view_rentals(self):
        output = run(*GAME_1, *CLIENT_1, *CLIENT_2,
                     "3", "1", "1", "3", "так",  # клієнт 1 бере гру 1 на 3 дні
                     "3", "2", "1", "2", "так",  # клієнт 2 бере гру 1 на 2 дні
                     "8", "1", "2", "2", "3", "1", "3", "2", "0",
                     "1", "1", "0")
        self.assertIn("Гру видано, ID прокату = 1", output)
        self.assertIn("Гру видано, ID прокату = 2", output)
        self.assertIn("Прокати (усього: 2)", output)
        self.assertIn("[1] «Діксіт» → Коваленко Олена", output)
        self.assertIn("150.00 грн, Видано", output)
        self.assertIn("Прокат:\n  [2] «Діксіт» → Шевчук Андрій", output)
        self.assertIn("Історія клієнта «Коваленко Олена» (усього: 1)", output)
        self.assertIn("вільно 0/2, немає в наявності", output)

    def test_issue_errors(self):
        output = run(*GAME_1, *CLIENT_1,
                     "3", "5", "1", "1", "3", "так",   # ID 5 немає: питає ще раз
                     "3", "1", "1", "-")               # BR-06: питає ще раз, «-»
        self.assertIn("клієнта з ID 5 не знайдено. Спробуйте ще раз", output)
        self.assertIn("Гру видано", output)
        self.assertIn("Клієнт ще не повернув цю гру", output)  # BR-06
        self.assertIn(main.CANCELLED, output)

    def test_issue_without_data(self):
        output = run("3", *CLIENT_1, "3")
        self.assertIn(main.EMPTY_CLIENTS, output)
        self.assertIn("Немає ігор, доступних для видачі", output)

    def test_history_of_client_without_rentals(self):
        output = run(*CLIENT_1, "8", "3", "1", "0")
        self.assertIn("У клієнта «Коваленко Олена» ще немає прокатів", output)


class CancelTest(unittest.TestCase):
    def test_cancel_add_game_on_genre(self):
        output = run("1", "2", "Діксіт з помилкою", "-", "1", "0")
        self.assertIn(main.CANCELLED, output)
        self.assertIn(main.EMPTY_GAMES, output)  # гру не збережено

    def test_cancel_then_add_again(self):
        output = run("1", "2", "Дікс", "-", *GAME_1[1:])
        self.assertIn(main.CANCELLED, output)
        self.assertIn("Гру додано, ID = 1", output)

    def test_cancel_number_field(self):
        output = run("1", "2", "Діксіт", "Вечірка", "3", "-", "0")
        self.assertIn(main.CANCELLED, output)

    def test_cancel_client_and_issue(self):
        output = run("2", "2", "Коваленко", "-", "1", "0", *GAME_1, *CLIENT_1,
                     "3", "-", "8", "1", "0")
        self.assertEqual(output.count(main.CANCELLED), 2)
        self.assertIn(main.EMPTY_CLIENTS, output)
        self.assertIn(main.EMPTY_RENTALS, output)

    def test_ctrl_c_in_form_cancels_not_exits(self):
        out = io.StringIO()
        answers = ["1", "2", "Діксіт", KeyboardInterrupt(), "1", "0", "0"]
        with patch("builtins.input", side_effect=answers), redirect_stdout(out):
            main.main(":memory:")
        output = out.getvalue()
        self.assertIn(main.CANCELLED, output)
        self.assertIn(main.EMPTY_GAMES, output)


class ReopenDatabaseTest(unittest.TestCase):
    """Дані зберігаються у файлі і читаються після перезапуску програми."""

    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(self.path)  # Database сама створить файл

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_tables_created_by_code(self):
        db = Database(self.path)
        self.assertEqual(db.table_names(), sorted(TABLES + RULE_TABLES))
        db.close()

    def test_reopen_keeps_data(self):
        db = Database(self.path)
        db.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        db.add_client(Client("Коваленко Олена", "+380931112233"))
        db.close()

        db = Database(self.path)  # повторне відкриття: CREATE TABLE IF NOT EXISTS
        self.assertEqual(db.counts(), {"clients": 1, "games": 1,
                                       "rentals": 0, "fines": 0,
                                       "operations": 0})
        self.assertEqual(db.get_game(1).title, "Діксіт")
        game = db.add_game(Game("Каркасон", "Стратегія", 2, 5, 7, 45.0, 1))
        self.assertEqual(game.id, 2)  # ID продовжуються, а не починаються з 1
        db.close()

    def test_menu_data_after_restart(self):
        run(*GAME_1, *CLIENT_1, "3", "1", "1", "3", "так", db_path=self.path)
        output = run("1", "1", "0", "8", "1", "0", db_path=self.path)
        self.assertIn("ігор: 1, клієнтів: 1, прокатів: 1", output)
        self.assertIn("[1] Діксіт", output)
        self.assertIn("[1] «Діксіт» → Коваленко Олена", output)


class SchemaFileTest(unittest.TestCase):
    def test_schema_sql_matches_code(self):
        path = Path(__file__).resolve().parent.parent / "schema.sql"
        text = path.read_text(encoding="utf-8")
        self.assertIn(SCHEMA.strip(), text)
        self.assertIn(STATE_TRIGGERS.strip(), text)


if __name__ == "__main__":
    unittest.main()
