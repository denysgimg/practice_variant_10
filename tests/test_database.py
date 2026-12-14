"""Тести роботи з SQLite (День 18, рівень 10–12).

Кожен тест працює з окремою тестовою базою:
- Database(":memory:") - база в оперативній пам'яті, зникає після close();
- тимчасовий файл у tempfile.TemporaryDirectory() - для перевірки
  збереження даних після повторного відкриття (перезапуску програми).
Основна база програми rental.db тестами не відкривається і не змінюється.

Структура тестів: Arrange (підготовка) - Act (дія) - Assert (перевірка).
Запуск: python -m unittest tests.test_database -v
"""

import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from database import DEFAULT_PATH, Database, DataError
from models import Client, Game, Rental, RentalStatus

TESTS_DIR = Path(__file__).resolve().parent


def make_game(title="Каркасон", copies=2):
    return Game(title, "Стратегія", 2, 5, 7, 60.0, total_copies=copies)


def make_client(phone="+380671234567"):
    return Client("Іваненко Іван", phone, registered_at=date(2026, 12, 1))


class TestDatabaseCrud(unittest.TestCase):
    """CRUD для ігор і клієнтів на базі в пам'яті."""

    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def test_new_database_has_all_tables(self):
        tables = self.db.table_names()
        for name in ("games", "clients", "rentals", "fines", "operations"):
            with self.subTest(table=name):
                self.assertIn(name, tables)

    def test_new_database_is_empty(self):
        counts = self.db.counts()
        self.assertEqual(counts["games"], 0)
        self.assertEqual(counts["clients"], 0)

    def test_add_game_returns_id(self):
        game = self.db.add_game(make_game())
        self.assertIsNotNone(game.id)
        self.assertGreater(game.id, 0)

    def test_get_game(self):
        game_id = self.db.add_game(make_game()).id

        loaded = self.db.get_game(game_id)

        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.title, "Каркасон")
        self.assertEqual(loaded.price_per_day, 60.0)
        self.assertEqual(loaded.available_copies, 2)  # усі примірники вільні
        self.assertTrue(loaded.is_active)

    def test_update_game(self):
        game = self.db.add_game(make_game())
        game.title = "Каркасон. Мисливці"
        game.price_per_day = 75.0

        changed = self.db.update_game(game)

        self.assertEqual(changed, 1)
        loaded = self.db.get_game(game.id)
        self.assertEqual(loaded.title, "Каркасон. Мисливці")
        self.assertEqual(loaded.price_per_day, 75.0)

    def test_delete_game(self):
        game_id = self.db.add_game(make_game()).id

        deleted = self.db.delete_game(game_id)

        self.assertEqual(deleted, 1)
        self.assertIsNone(self.db.get_game(game_id))

    def test_get_nonexistent_game(self):
        self.assertIsNone(self.db.get_game(999))

    def test_add_and_find_client_by_phone(self):
        client_id = self.db.add_client(make_client()).id

        loaded = self.db.get_client_by_phone("+380671234567")

        self.assertEqual(loaded.id, client_id)
        self.assertEqual(loaded.full_name, "Іваненко Іван")
        self.assertEqual(loaded.registered_at, date(2026, 12, 1))

    def test_take_and_return_copy_in_database(self):
        game_id = self.db.add_game(make_game(copies=1)).id

        self.assertEqual(self.db.take_game_copy(game_id), 1)
        self.assertEqual(self.db.get_game(game_id).available_copies, 0)
        self.assertEqual(self.db.take_game_copy(game_id), 0)  # вільних немає

        self.assertEqual(self.db.return_game_copy(game_id), 1)
        self.assertEqual(self.db.get_game(game_id).available_copies, 1)
        self.assertEqual(self.db.return_game_copy(game_id), 0)  # зайвий примірник


class TestDatabaseConstraints(unittest.TestCase):
    """Помилкові операції: база сама відхиляє некоректні дані."""

    def setUp(self):
        self.db = Database(":memory:")
        self.game = self.db.add_game(make_game())
        self.client = self.db.add_client(make_client())

    def tearDown(self):
        self.db.close()

    def test_duplicate_phone_rejected(self):  # UNIQUE
        with self.assertRaises(ValueError):
            self.db.add_client(make_client())
        self.assertEqual(self.db.counts()["clients"], 1)

    def test_negative_price_rejected(self):  # CHECK (price_per_day > 0)
        bad = make_game("Погана ціна")
        bad.price_per_day = -10
        with self.assertRaises(DataError) as ctx:
            self.db.add_game(bad)
        self.assertIn(ctx.exception.kind, ("check", "rule"))
        self.assertEqual(self.db.counts()["games"], 1)

    def test_rental_for_missing_client_rejected(self):  # FOREIGN KEY
        rental = Rental(game_id=self.game.id, client_id=999,
                        issue_date=date(2026, 12, 1),
                        due_date=date(2026, 12, 4), cost=180.0)
        with self.assertRaises(DataError) as ctx:
            self.db.add_rental(rental)
        self.assertEqual(ctx.exception.kind, "foreign_key")
        self.assertEqual(self.db.counts()["rentals"], 0)

    def test_delete_game_with_rentals_rejected(self):
        self.db.add_rental(Rental(game_id=self.game.id, client_id=self.client.id,
                                  issue_date=date(2026, 12, 1),
                                  due_date=date(2026, 12, 4), cost=180.0))
        with self.assertRaises(ValueError):
            self.db.delete_game(self.game.id)
        self.assertIsNotNone(self.db.get_game(self.game.id))

    def test_transaction_rolls_back_all_changes(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.take_game_copy(self.game.id)
                self.db.add_client(make_client("+380501112233"))
                raise RuntimeError("збій посеред операції")
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)
        self.assertIsNone(self.db.get_client_by_phone("+380501112233"))


class TestDatabaseFile(unittest.TestCase):
    """Збереження даних у файлі: тимчасова база, не rental.db."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_data_persistence(self):
        first_db = Database(self.db_path)
        try:
            game_id = first_db.add_game(make_game()).id
            client_id = first_db.add_client(make_client()).id
            rental = first_db.add_rental(Rental(
                game_id=game_id, client_id=client_id,
                issue_date=date(2026, 12, 1), due_date=date(2026, 12, 4),
                cost=180.0))
        finally:
            first_db.close()

        second_db = Database(self.db_path)  # «перезапуск програми»
        try:
            self.assertEqual(second_db.get_game(game_id).title, "Каркасон")
            self.assertEqual(second_db.get_client(client_id).phone,
                             "+380671234567")
            loaded = second_db.get_rental(rental.id)
            self.assertEqual(loaded.status, RentalStatus.ISSUED)
            self.assertEqual(loaded.due_date, date(2026, 12, 4))
        finally:
            second_db.close()

    def test_reopen_does_not_duplicate_or_lose_data(self):
        for _ in range(3):  # тричі відкрити ту саму базу
            db = Database(self.db_path)
            try:
                if db.counts()["games"] == 0:
                    db.add_game(make_game())
                counts = db.counts()
                integrity = db.check_integrity()
            finally:
                db.close()
            self.assertEqual(counts["games"], 1)
            self.assertEqual(integrity, [])  # [] = проблем немає


class TestMainDatabaseUntouched(unittest.TestCase):
    """Тести не повинні відкривати основну базу програми."""

    def test_default_path_is_main_database(self):
        self.assertEqual(DEFAULT_PATH, "rental.db")

    def test_tests_never_open_default_database(self):
        # Database() без аргументу або main.main() без шляху відкрили б rental.db
        forbidden = re.compile(r"Database\(\s*\)|main\.main\(\s*\)|Database\(\s*[\"']rental\.db")
        for path in sorted(TESTS_DIR.glob("test*.py")):
            code = [line for line in path.read_text(encoding="utf-8").splitlines()
                    if not line.strip().startswith("#") and "re.compile" not in line]
            with self.subTest(file=path.name):
                self.assertEqual([l for l in code if forbidden.search(l)], [])


if __name__ == "__main__":
    unittest.main()
