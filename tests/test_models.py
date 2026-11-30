"""Тести класів предметної області (День 6)."""

import unittest
from datetime import date

from models import Client, Fine, Game, Rental, RentalStatus


def make_game(**kwargs):
    data = dict(title="Каркасон", genre="Стратегія", min_players=2,
                max_players=5, age_limit=7, price_per_day=60.0, total_copies=2)
    data.update(kwargs)
    return Game(**data)


def make_rental():
    return Rental(game_id=1, client_id=1, issue_date=date(2026, 11, 20),
                  due_date=date(2026, 11, 23), cost=180.0)


class GameTest(unittest.TestCase):
    def test_new_game_has_all_copies_available(self):
        game = make_game()
        self.assertEqual(game.available_copies, 2)
        self.assertTrue(game.is_available())
        self.assertIn("Каркасон", str(game))

    def test_suits_players(self):
        game = make_game()
        self.assertTrue(game.suits_players(2))
        self.assertTrue(game.suits_players(5))
        self.assertFalse(game.suits_players(6))

    def test_take_and_return_copy(self):
        game = make_game(total_copies=1)
        game.take_copy()
        self.assertFalse(game.is_available())
        with self.assertRaises(ValueError):
            game.take_copy()
        game.return_copy()
        with self.assertRaises(ValueError):
            game.return_copy()  # більше ніж total_copies не можна

    def test_deactivate(self):
        game = make_game()
        game.take_copy()
        with self.assertRaises(ValueError):
            game.deactivate()  # BR-12: є видані примірники
        game.return_copy()
        game.deactivate()
        self.assertFalse(game.is_available())
        with self.assertRaises(ValueError):
            game.take_copy()

    def test_validate(self):
        make_game().validate()
        bad = [dict(title=""), dict(title="A"), dict(min_players=0),
               dict(min_players=6), dict(max_players=21), dict(age_limit=19),
               dict(price_per_day=0), dict(total_copies=0),
               dict(total_copies=51), dict(genre=" ")]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                make_game(**kwargs).validate()


class ClientTest(unittest.TestCase):
    def test_create_and_str(self):
        client = Client("Іваненко Іван", "+380671234567")
        client.validate()
        self.assertIsNone(client.email)
        self.assertEqual(client.registered_at, date.today())
        self.assertIn("+380671234567", str(client))

    def test_validate_errors(self):
        bad = [("", "+380671234567", None),
               ("Іван", "0671234567", None),
               ("Іван", "+38067123456", None),
               ("Іван", "+380671234567", "ivan.example.com"),
               ("Іван", "+380671234567", "ivan@example")]
        for name, phone, email in bad:
            with self.subTest(phone=phone, email=email), self.assertRaises(ValueError):
                Client(name, phone, email).validate()


class RentalTest(unittest.TestCase):
    def test_status_transitions(self):
        S = RentalStatus
        self.assertTrue(S.ISSUED.can_change_to(S.OVERDUE))
        self.assertTrue(S.ISSUED.can_change_to(S.RETURNED))
        self.assertTrue(S.OVERDUE.can_change_to(S.RETURNED))
        self.assertFalse(S.OVERDUE.can_change_to(S.ISSUED))
        self.assertFalse(S.RETURNED.can_change_to(S.ISSUED))

    def test_mark_overdue(self):
        rental = make_rental()
        self.assertFalse(rental.mark_overdue(date(2026, 11, 23)))
        self.assertTrue(rental.mark_overdue(date(2026, 11, 24)))
        self.assertEqual(rental.status, RentalStatus.OVERDUE)
        self.assertTrue(rental.is_active())

    def test_days_overdue(self):
        rental = make_rental()
        self.assertEqual(rental.days_overdue(date(2026, 11, 21)), 0)
        self.assertEqual(rental.days_overdue(date(2026, 11, 26)), 3)

    def test_close(self):
        rental = make_rental()
        with self.assertRaises(ValueError):
            rental.close(date(2026, 11, 19))  # BR-07
        rental.close(date(2026, 11, 22))
        self.assertEqual(rental.status, RentalStatus.RETURNED)
        self.assertFalse(rental.is_active())
        with self.assertRaises(ValueError):
            rental.close(date(2026, 11, 23))  # BR-10: повторне повернення


class FineTest(unittest.TestCase):
    def test_pay_once(self):
        fine = Fine(rental_id=1, days_overdue=2, amount=60.0)
        self.assertIn("НЕ сплачено", str(fine))
        fine.pay()
        self.assertTrue(fine.is_paid)
        with self.assertRaises(ValueError):
            fine.pay()

    def test_wrong_values(self):
        with self.assertRaises(ValueError):
            Fine(rental_id=1, days_overdue=0, amount=10)
        with self.assertRaises(ValueError):
            Fine(rental_id=1, days_overdue=1, amount=0)


if __name__ == "__main__":
    unittest.main()
