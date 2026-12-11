"""Тести RentalService і Database на базі в пам'яті (День 6)."""

import unittest
from datetime import date

from database import Database
from models import Client, Game, RentalStatus
from services import (RegularClientFineStrategy, RentalService,
                      StandardFineStrategy)

DAY = date(2026, 11, 20)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(
            Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, total_copies=2))
        self.client = self.service.register_client(
            Client("Коваленко Олена", "+380931112233"))

    def tearDown(self):
        self.db.close()

    def add_game(self, title):
        return self.service.add_game(Game(title, "Стратегія", 2, 4, 10, 40.0, 1))

    def test_objects_saved_and_loaded(self):
        self.assertIsNotNone(self.game.id)
        loaded = self.db.get_client(self.client.id)
        self.assertEqual(loaded.full_name, "Коваленко Олена")
        self.assertEqual(self.service.search_games("дік")[0][0].title, "Діксіт")
        self.assertEqual(len(self.service.search_games(players=2)), 0)

    def test_duplicate_phone(self):
        with self.assertRaises(ValueError):
            self.service.register_client(Client("Інша", "+380931112233"))

    def test_issue_game(self):
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.assertEqual(rental.due_date, date(2026, 11, 23))  # BR-02
        self.assertEqual(rental.cost, 150.0)                   # BR-03
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 1)

    def test_issue_wrong_days(self):
        for days in (0, 15):
            with self.subTest(days=days), self.assertRaises(ValueError):
                self.service.issue_game(self.client.id, self.game.id, days, DAY)

    def test_same_game_twice(self):  # BR-06
        self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        with self.assertRaises(ValueError):
            self.service.issue_game(self.client.id, self.game.id, 3, DAY)

    def test_max_three_active(self):  # BR-05
        for i in range(3):
            self.service.issue_game(self.client.id, self.add_game(f"Гра {i}").id, 5, DAY)
        with self.assertRaises(ValueError):
            self.service.issue_game(self.client.id, self.game.id, 5, DAY)

    def test_return_on_time_no_fine(self):
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.assertIsNone(self.service.return_game(rental.id, date(2026, 11, 23)))
        self.assertEqual(self.db.get_rental(rental.id).status, RentalStatus.RETURNED)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    def test_overdue_fine_and_debtor(self):  # BR-04, BR-08, BR-09
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.assertEqual(self.service.check_overdue(date(2026, 11, 25)), 1)
        with self.assertRaises(ValueError):  # прострочений прокат
            self.service.issue_game(self.client.id, self.add_game("Нова").id, 1,
                                    date(2026, 11, 25))
        fine = self.service.return_game(rental.id, date(2026, 11, 25))
        self.assertEqual(fine.days_overdue, 2)
        self.assertEqual(fine.amount, 50.0)  # 2 дні × 50% × 50 грн
        with self.assertRaises(ValueError):  # несплачений штраф
            self.service.issue_game(self.client.id, self.game.id, 1, date(2026, 11, 26))
        self.service.pay_fine(fine.id)
        with self.assertRaises(ValueError):
            self.service.pay_fine(fine.id)
        self.service.issue_game(self.client.id, self.game.id, 1, date(2026, 11, 26))

    def test_return_twice(self):  # BR-10
        rental = self.service.issue_game(self.client.id, self.game.id, 3, DAY)
        self.service.return_game(rental.id, DAY)
        with self.assertRaises(ValueError):
            self.service.return_game(rental.id, DAY)

    def test_strategies(self):
        self.assertEqual(StandardFineStrategy().calculate(60, 2), 60.0)
        self.assertEqual(RegularClientFineStrategy().calculate(60, 2), 30.0)

    def test_regular_client_gets_discount(self):
        for i in range(5):
            r = self.service.issue_game(self.client.id, self.game.id, 1, DAY)
            self.service.return_game(r.id, DAY)
        self.assertTrue(self.service.is_regular_client(self.client.id))
        r = self.service.issue_game(self.client.id, self.game.id, 1, DAY)
        fine = self.service.return_game(r.id, date(2026, 11, 23))
        self.assertEqual(fine.amount, 25.0)  # 2 дні × 25% × 50 грн

    def test_transaction_rollback(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.game.available_copies = 0
                self.db.update_game(self.game)
                raise RuntimeError("збій")
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)


if __name__ == "__main__":
    unittest.main()
