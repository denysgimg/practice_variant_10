"""Тести Дня 8: редагування і видалення (UPDATE, DELETE) з перевіркою правил.

BR-11: не видаляти клієнта з активними прокатами або несплаченими штрафами.
BR-12: гру в прокаті не видаляти; гру з історією тільки списати.
BR-13: кількість примірників не менша за кількість виданих.
"""

import io
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest.mock import patch

import main
from database import Database
from models import Client, Game, RentalStatus
from services import RentalService

DAY = date(2026, 11, 20)
LATER = date(2026, 11, 30)  # повернення на 7 днів пізніше (строк 3 дні)


class ServiceEditDeleteTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        self.game = self.service.add_game(
            Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, total_copies=2))
        self.client = self.service.register_client(
            Client("Коваленко Олена", "+380931112233"))

    def tearDown(self):
        self.db.close()

    def issue(self, days=3):
        return self.service.issue_game(self.client.id, self.game.id, days, DAY)

    def game_values(self, **changes):
        values = dict(title="Діксіт", genre="Вечірка", min_players=3, max_players=8,
                      age_limit=8, price_per_day=50.0, total_copies=2)
        values.update(changes)
        return values

    # ---------- редагування гри ----------

    def test_update_game_saved(self):
        updated = self.service.update_game(
            self.game.id, **self.game_values(title="Діксіт 2", price_per_day=60.0,
                                             total_copies=4))
        loaded = self.db.get_game(self.game.id)  # перевірка після зміни
        self.assertEqual(loaded.title, "Діксіт 2")
        self.assertEqual(loaded.price_per_day, 60.0)
        self.assertEqual((loaded.available_copies, loaded.total_copies), (4, 4))
        self.assertEqual(updated.title, loaded.title)

    def test_update_changes_only_selected_game(self):
        other = self.service.add_game(Game("Каркасон", "Стратегія", 2, 5, 7, 45.0, 1))
        self.service.update_game(self.game.id, **self.game_values(title="Нова"))
        self.assertEqual(self.db.get_game(other.id).title, "Каркасон")

    def test_update_game_not_found(self):
        with self.assertRaisesRegex(ValueError, "Гру з ID 99 не знайдено"):
            self.service.update_game(99, **self.game_values())

    def test_update_keeps_rented_copies(self):  # BR-13
        self.issue()
        self.service.update_game(self.game.id, **self.game_values(total_copies=5))
        game = self.db.get_game(self.game.id)
        self.assertEqual((game.available_copies, game.total_copies), (4, 5))

    def test_copies_less_than_rented_rejected(self):  # BR-13
        self.issue()
        self.service.issue_game(
            self.service.register_client(Client("Шевчук Андрій", "+380502223344")).id,
            self.game.id, 3, DAY)
        with self.assertRaisesRegex(ValueError, "Зараз видано 2"):
            self.service.update_game(self.game.id, **self.game_values(total_copies=1))
        self.assertEqual(self.db.get_game(self.game.id).total_copies, 2)

    def test_invalid_update_not_saved(self):
        with self.assertRaises(ValueError):
            self.service.update_game(self.game.id, **self.game_values(title=""))
        with self.assertRaises(ValueError):
            self.service.update_game(self.game.id,
                                     **self.game_values(min_players=9, max_players=3))
        self.assertEqual(self.db.get_game(self.game.id).title, "Діксіт")

    # ---------- видалення і списання гри ----------

    def test_delete_new_game(self):  # BR-12: прокатів не було
        self.assertEqual(self.service.game_delete_check(self.game.id), "delete")
        self.service.delete_game(self.game.id)
        self.assertIsNone(self.db.get_game(self.game.id))

    def test_delete_rented_game_rejected(self):  # BR-12, ERR-14
        self.issue()
        with self.assertRaisesRegex(ValueError, "гра зараз у прокаті"):
            self.service.delete_game(self.game.id)
        with self.assertRaises(ValueError):
            self.service.deactivate_game(self.game.id)
        self.assertTrue(self.db.get_game(self.game.id).is_active)

    def test_game_with_history_only_deactivated(self):  # BR-12
        rental = self.issue()
        self.service.return_game(rental.id, DAY)
        self.assertEqual(self.service.game_delete_check(self.game.id), "deactivate")
        with self.assertRaisesRegex(ValueError, "тільки списати"):
            self.service.delete_game(self.game.id)
        self.service.deactivate_game(self.game.id)
        self.assertFalse(self.db.get_game(self.game.id).is_active)
        self.assertEqual(len(self.db.list_rentals(game_id=self.game.id)), 1)
        with self.assertRaisesRegex(ValueError, "списано"):  # більше не видається
            self.issue()

    def test_delete_missing_game(self):
        with self.assertRaisesRegex(ValueError, "не знайдено"):
            self.service.delete_game(42)

    def test_database_protects_links(self):  # FOREIGN KEY
        self.issue()
        with self.assertRaisesRegex(ValueError, "у гри є прокати"):
            self.db.delete_game(self.game.id)
        with self.assertRaisesRegex(ValueError, "у клієнта є прокати"):
            self.db.delete_client(self.client.id)
        self.assertEqual(self.db.counts()["games"], 1)

    def test_rowcount_for_missing_id(self):
        self.assertEqual(self.db.delete_game(42), 0)
        self.assertEqual(self.db.delete_client(42), 0)

    # ---------- клієнти ----------

    def test_update_client(self):
        self.service.update_client(self.client.id, "Коваленко О. П.",
                                   "+380931110000", "o@ukr.net")
        loaded = self.db.get_client(self.client.id)
        self.assertEqual((loaded.full_name, loaded.phone, loaded.email),
                         ("Коваленко О. П.", "+380931110000", "o@ukr.net"))

    def test_update_client_errors(self):
        self.service.register_client(Client("Шевчук Андрій", "+380502223344"))
        with self.assertRaisesRegex(ValueError, "уже існує"):
            self.service.update_client(self.client.id, "Олена", "+380502223344", None)
        with self.assertRaisesRegex(ValueError, "Телефон"):
            self.service.update_client(self.client.id, "Олена", "123", None)
        with self.assertRaisesRegex(ValueError, "не знайдено"):
            self.service.update_client(77, "Олена", "+380931112233", None)
        self.assertEqual(self.db.get_client(self.client.id).phone, "+380931112233")

    def test_delete_client_without_rentals(self):
        self.assertEqual(self.service.delete_client(self.client.id), (0, 0))
        self.assertIsNone(self.db.get_client(self.client.id))

    def test_delete_client_with_active_rental_rejected(self):  # BR-11, ERR-13
        self.issue()
        with self.assertRaisesRegex(ValueError, "активн"):
            self.service.delete_client(self.client.id)
        self.assertIsNotNone(self.db.get_client(self.client.id))

    def test_delete_client_with_unpaid_fine_rejected(self):  # BR-11
        rental = self.issue()
        fine = self.service.return_game(rental.id, LATER)
        with self.assertRaisesRegex(ValueError, "несплачені штрафи"):
            self.service.delete_client(self.client.id)
        self.service.pay_fine(fine.id)
        self.assertEqual(self.service.delete_client(self.client.id), (1, 1))
        self.assertEqual(self.db.counts(),
                         {"clients": 0, "games": 1, "rentals": 0, "fines": 0,
                          "operations": 0})
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    # ---------- прокати ----------

    def test_change_rental_days(self):
        rental = self.issue(3)
        self.service.change_rental_days(rental.id, 7, today=DAY)
        loaded = self.db.get_rental(rental.id)
        self.assertEqual(loaded.due_date, date(2026, 11, 27))
        self.assertEqual(loaded.cost, 350.0)  # BR-03

    def test_change_days_errors(self):
        rental = self.issue(3)
        with self.assertRaisesRegex(ValueError, "від 1 до 14"):
            self.service.change_rental_days(rental.id, 15, today=DAY)
        self.service.return_game(rental.id, DAY)
        with self.assertRaisesRegex(ValueError, "тільки прокату «Видано»"):
            self.service.change_rental_days(rental.id, 5, today=DAY)
        with self.assertRaisesRegex(ValueError, "не знайдено"):
            self.service.change_rental_days(99, 5, today=DAY)

    def test_cancel_rental(self):
        rental = self.issue()
        self.service.cancel_rental(rental.id, today=DAY)
        # День 10: прокат не видаляється, а отримує статус «Скасовано»
        self.assertEqual(self.db.get_rental(rental.id).status, RentalStatus.CANCELLED)
        self.assertEqual(self.db.get_game(self.game.id).available_copies, 2)

    def test_cancel_overdue_or_returned_rejected(self):
        rental = self.issue(3)
        with self.assertRaisesRegex(ValueError, "Прострочено"):
            self.service.cancel_rental(rental.id, today=LATER)
        self.service.return_game(rental.id, LATER)
        with self.assertRaisesRegex(ValueError, "Повернено"):
            self.service.cancel_rental(rental.id, today=LATER)
        self.assertIsNotNone(self.db.get_rental(rental.id))

    def test_parameters_not_sql(self):  # параметризований запит
        title = "x'); DROP TABLE games; --"
        self.service.update_game(self.game.id, **self.game_values(title=title))
        self.assertEqual(self.db.get_game(self.game.id).title, title)
        self.assertIn("games", self.db.table_names())


# ---------- через меню ----------

GAME = ["1", "2", "Діксіт", "Вечірка", "3", "8", "8", "50", "2", "0"]
CLIENT = ["2", "2", "Коваленко Олена", "+380931112233", "", "0"]


def run(*answers):
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(":memory:")
    return out.getvalue()


class MenuEditDeleteTest(unittest.TestCase):
    def test_edit_game_enter_keeps_values(self):
        output = run(*GAME, "1", "4", "1", "", "Паті", "", "", "", "55,5", "4", "0")
        self.assertIn("Було:  [1] Діксіт (Вечірка)", output)
        self.assertIn("Стало: [1] Діксіт (Паті), 3-8 гравців, 8+, 55.50 грн/день, "
                      "вільно 4/4", output)

    def test_edit_nothing_changed(self):
        output = run(*GAME, "1", "4", "1", "", "", "", "", "", "", "", "0")
        self.assertIn(main.NOTHING_CHANGED, output)

    def test_edit_not_found_and_cancel(self):
        output = run(*GAME, "1", "4", "9", "4", "1", "Нова", "-", "1", "0")
        self.assertIn("Гру з ID 9 не знайдено", output)
        self.assertIn(main.CANCELLED, output)
        self.assertIn("[1] Діксіт (Вечірка)", output.split(main.CANCELLED)[1])

    def test_delete_game_needs_confirmation(self):
        output = run(*GAME, "1", "5", "1", "ні", "1", "5", "1", "може", "так", "1", "0")
        self.assertIn(main.NOT_CONFIRMED, output)
        self.assertIn("введіть «так» або «ні»", output)
        self.assertIn("Гру «Діксіт» (ID 1) видалено", output)
        self.assertIn(main.EMPTY_GAMES, output)

    def test_delete_rented_game_and_client_rejected(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "так",
                     "1", "5", "1", "0", "2", "5", "1", "0")
        self.assertIn("Помилка: Неможливо видалити: гра зараз у прокаті", output)
        self.assertIn("Помилка: Неможливо видалити: у клієнта 1 активн.", output)

    def test_deactivate_game_with_history(self):
        db = Database(":memory:")
        service = RentalService(db)
        game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
        client = service.register_client(Client("Олена", "+380931112233"))
        rental = service.issue_game(client.id, game.id, 3, DAY)
        service.return_game(rental.id, DAY)
        with patch("builtins.input", side_effect=["1", "так"]), \
                redirect_stdout(io.StringIO()):
            text = main.delete_game(service)
        self.assertIn("Гру списано", text)
        self.assertIn("списана", text)
        self.assertEqual(db.count_rentals(game_id=game.id), 1)
        db.close()

    def test_edit_and_delete_client(self):
        output = run(*CLIENT, "2", "4", "1", "", "+380501112233", "o@ukr.net",
                     "5", "1", "так", "5", "1", "0")
        self.assertIn("Стало: [1] Коваленко Олена, тел. +380501112233, "
                      "email: o@ukr.net", output)
        self.assertIn("Клієнта «Коваленко Олена» (ID 1) видалено", output)
        self.assertIn("Клієнта з ID 1 не знайдено", output)

    def test_change_days_and_cancel_rental(self):
        output = run(*GAME, *CLIENT, "3", "1", "1", "3", "так",
                     "8", "4", "1", "5", "5", "1", "так", "1", "0")
        self.assertIn("Строк змінено:", output)
        self.assertIn("250.00 грн, Видано", output)
        self.assertIn("Прокат 1 скасовано, «Діксіт»: вільно 2/2", output)
        self.assertIn("250.00 грн, Скасовано", output)  # День 10: запис лишився


if __name__ == "__main__":
    unittest.main()
