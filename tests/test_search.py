"""Тести пошуку, фільтрації і сортування (День 13, docs/search-check.md).

Дані: demo_data.fill_demo_data (15 ігор, 10 клієнтів, 14 прокатів) на
базі в пам'яті з фіксованою датою «сьогодні», тому результати однакові
при кожному запуску. Головний критерій: пошук і фільтр повертають ЛИШЕ
записи, які відповідають умовам, і ВСІ такі записи (порівняння з
перевіркою кожного запису в Python).
"""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest.mock import patch

import main
from database import (GAME_SORTS, Database, like_pattern, phone_digits, ukr_key,
                      ulower)
from demo_data import fill_demo_data
from models import RentalStatus
from services import RentalService

TODAY = date(2026, 12, 11)


def titles(rows):
    return [game.title for game, _ in rows]


def names(rows):
    return [row[0].full_name for row in rows]


class SearchTestCase(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.service = RentalService(self.db)
        fill_demo_data(self.service, TODAY)
        self.all_games = self.db.list_games(order_by="id")

    def tearDown(self):
        self.db.close()


class HelpersTest(unittest.TestCase):
    def test_ulower_cyrillic_and_apostrophe(self):
        self.assertEqual(ulower("КАТАН Ґанок ЄІЇ"), "катан ганок єії".replace("г", "ґ", 1))
        self.assertEqual(ulower("Пан’ко"), ulower("ПАНʼКО"))
        self.assertIsNone(ulower(None))

    def test_ukrainian_alphabet_order(self):
        words = ["Шевчук", "Іваненко", "Бондар", "Єрмак", "Ґудзь", "Гончар", "Яковенко"]
        self.assertEqual(sorted(words, key=ukr_key),
                         ["Бондар", "Гончар", "Ґудзь", "Єрмак", "Іваненко",
                          "Шевчук", "Яковенко"])

    def test_like_pattern_escapes_wildcards(self):
        self.assertEqual(like_pattern("50%_x"), "%50\\%\\_x%")

    def test_phone_digits(self):
        self.assertEqual(phone_digits("067 123-45"), "06712345")
        self.assertEqual(phone_digits("+380 (67)"), "38067")
        self.assertEqual(phone_digits("Олена"), "")


class DemoDataTest(SearchTestCase):
    def test_enough_demo_objects(self):
        counts = self.db.counts()
        self.assertGreaterEqual(counts["games"], 8)
        self.assertGreaterEqual(counts["clients"], 8)
        self.assertGreaterEqual(counts["rentals"], 8)

    def test_all_rental_states_present(self):
        statuses = {r.status for r in self.db.list_rentals()}
        self.assertEqual(statuses, set(RentalStatus))


class GameSearchTest(SearchTestCase):
    def test_case_insensitive_title(self):
        for text in ("кат", "КАТ", "КаТаН", "  катан  "):
            self.assertEqual(titles(self.service.search_games(text)), ["Катан"], text)

    def test_part_in_the_middle(self):
        self.assertEqual(titles(self.service.search_games("касо")), ["Каркасон"])

    def test_latin_title(self):
        self.assertEqual(titles(self.service.search_games("uNo")), ["Uno"])

    def test_text_matches_title_or_genre(self):
        found = titles(self.service.search_games("вечір"))
        expected = sorted((g.title for g in self.all_games if g.genre == "Вечірка"),
                          key=ukr_key)
        self.assertEqual(found, expected)

    def test_nothing_found(self):
        self.assertEqual(self.service.search_games("Монополіяя"), [])

    def test_wildcards_are_literal(self):
        self.assertEqual(self.service.search_games("%"), [])
        self.assertEqual(self.service.search_games("_"), [])

    def test_sql_injection_text_is_just_text(self):
        self.assertEqual(self.service.search_games("' OR 1=1 --"), [])
        self.assertEqual(self.db.counts()["games"], 15)

    def test_empty_text_returns_all(self):
        self.assertEqual(len(self.service.search_games("")), 15)
        self.assertEqual(len(self.service.search_games(None)), 15)

    def test_genre_filter_case_insensitive(self):
        found = titles(self.service.search_games(genre="стратегія"))
        self.assertEqual(found, ["Еволюція", "Каркасон", "Катан"])

    def test_players_filter_only_matching(self):
        for players in range(1, 21):
            found = {g.id for g, _ in self.service.search_games(players=players)}
            expected = {g.id for g in self.all_games if g.suits_players(players)}
            self.assertEqual(found, expected, players)

    def test_price_and_age_filters_only_matching(self):
        found = self.service.search_games(max_price=40, player_age=8)
        expected = {g.id for g in self.all_games
                    if g.price_per_day <= 40 and g.age_limit <= 8}
        self.assertEqual({g.id for g, _ in found}, expected)
        self.assertTrue(expected)

    def test_state_filters(self):
        available = self.service.search_games(state="available")
        self.assertTrue(all(g.is_available() for g, _ in available))
        rented = titles(self.service.search_games(state="rented_out"))
        self.assertEqual(rented, ["Діксіт", "Еволюція", "Квиток на потяг: Європа"])
        self.assertEqual(titles(self.service.search_games(state="inactive")), ["Шакал"])

    def test_combined_conditions(self):
        found = titles(self.service.search_games(
            genre="Стратегія", players=4, state="available", sort="price",
            descending=True))
        self.assertEqual(found, ["Катан", "Каркасон"])

    def test_every_combination_returns_only_matching(self):
        for text in (None, "ка", "в"):
            for players in (None, 2, 6):
                for state in (None, "available"):
                    rows = self.service.search_games(text, players=players, state=state)
                    for game in self.all_games:
                        ok = ((not text or text in game.title.casefold()
                               or text in game.genre.casefold())
                              and (players is None or game.suits_players(players))
                              and (state is None or game.is_available()))
                        self.assertEqual(game.id in {g.id for g, _ in rows}, ok,
                                         (text, players, state, game.title))

    def test_sort_by_price(self):
        prices = [g.price_per_day for g, _ in self.service.search_games(sort="price")]
        self.assertEqual(prices, sorted(prices))
        prices = [g.price_per_day for g, _ in
                  self.service.search_games(sort="price", descending=True)]
        self.assertEqual(prices, sorted(prices, reverse=True))

    def test_sort_by_popularity(self):
        rows = self.service.search_games(sort="popularity", descending=True)
        counts = [n for _, n in rows]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(counts[0], 2)
        # скасований прокат не рахується: «Кодові імена» 0 прокатів
        self.assertEqual(dict((g.title, n) for g, n in rows)["Кодові імена"], 0)

    def test_sort_by_title_ukrainian_alphabet(self):
        found = titles(self.service.search_games(sort="title"))
        self.assertEqual(found, sorted(found, key=ukr_key))
        self.assertEqual(found[0], "Uno")  # латиниця перед кирилицею

    def test_all_sort_keys_work(self):
        for key in GAME_SORTS:
            self.assertEqual(len(self.service.search_games(sort=key)), 15)

    def test_unknown_sort_rejected(self):
        with self.assertRaises(ValueError):
            self.service.search_games(sort="title; DROP TABLE games")
        self.assertEqual(self.db.counts()["games"], 15)

    def test_invalid_conditions_rejected(self):
        for kwargs in ({"players": 0}, {"players": 21}, {"max_price": 0},
                       {"player_age": -1}, {"text": "х" * 51}, {"text": "ка\x00т"}):
            with self.assertRaises(ValueError, msg=kwargs):
                self.service.search_games(**kwargs)

    def test_genres_without_duplicates_in_alphabet_order(self):
        genres = self.db.list_genres()
        self.assertEqual(genres, sorted(set(genres), key=ukr_key))
        self.assertIn("Сімейна", genres)

    def test_old_search_name_removed(self):
        # День 15: дубль Database.search_games прибрано, лишився find_games
        self.assertFalse(hasattr(self.db, "search_games"))
        self.assertEqual(self.db.find_games("дік")[0][0].title, "Діксіт")
        self.assertTrue(all(g.is_available()
                            for g, _ in self.db.find_games(state="available")))


class ClientSearchTest(SearchTestCase):
    def test_name_case_insensitive(self):
        self.assertEqual(names(self.service.search_clients("олена", today=TODAY)),
                         ["Коваленко Олена"])
        self.assertEqual(names(self.service.search_clients("ІВАН", today=TODAY)),
                         ["Іваненко Іван"])

    def test_phone_part(self):
        self.assertEqual(names(self.service.search_clients("067", today=TODAY)),
                         ["Іваненко Іван", "Шевчук Марія"])
        self.assertEqual(names(self.service.search_clients("067 123", today=TODAY)),
                         ["Іваненко Іван"])

    def test_email_part(self):
        self.assertEqual(names(self.service.search_clients("UKR.NET", today=TODAY)),
                         ["Бондар Тарас", "Мельник Ірина"])

    def test_nothing_found(self):
        self.assertEqual(self.service.search_clients("Петренкоо", today=TODAY), [])

    def test_state_filters(self):
        def found(state):
            return names(self.service.search_clients(state=state, today=TODAY))
        self.assertEqual(found("debtors"),
                         ["Петренко Петро", "Ткаченко Андрій", "Шевчук Марія"])
        self.assertEqual(found("no_rentals"), ["Лисенко Дмитро"])
        self.assertEqual(found("active"),
                         ["Кравченко Олег", "Мельник Ірина", "Олійник Софія",
                          "Петренко Петро", "Ткаченко Андрій"])
        for client in found("can_rent"):
            self.assertNotIn(client, found("debtors"))

    def test_active_filter_matches_rentals_table(self):
        rows = self.service.search_clients(state="active", today=TODAY)
        for client, _, active, _ in rows:
            self.assertEqual(active, len(self.service.active_rentals(client.id)))
            self.assertGreater(active, 0)

    def test_sort_by_debt_and_name(self):
        rows = self.service.search_clients(sort="debt", descending=True, today=TODAY)
        self.assertEqual((rows[0][0].full_name, rows[0][3]), ("Шевчук Марія", 120.0))
        found = names(self.service.search_clients(sort="name", today=TODAY))
        self.assertEqual(found[:2], ["Бондар Тарас", "Іваненко Іван"])

    def test_sort_by_registration_desc(self):
        rows = self.service.search_clients(sort="registered", descending=True,
                                           today=TODAY)
        dates = [row[0].registered_at for row in rows]
        self.assertEqual(dates, sorted(dates, reverse=True))


class RentalSearchTest(SearchTestCase):
    def test_status_filter_only_matching(self):
        for status in RentalStatus:
            rows = self.service.search_rentals(statuses=[status], today=TODAY)
            self.assertTrue(rows, status)
            self.assertTrue(all(r.status == status for r, _, _ in rows))
            expected = [r.id for r in self.db.list_rentals(statuses=[status])]
            self.assertEqual(sorted(r.id for r, _, _ in rows), sorted(expected))

    def test_overdue_rentals(self):
        rows = self.service.search_rentals(statuses=[RentalStatus.OVERDUE], today=TODAY)
        self.assertEqual([(g, c) for _, g, c in rows],
                         [("Монополія", "Ткаченко Андрій"), ("Пандемія", "Петренко Петро")])

    def test_text_game_or_client(self):
        rows = self.service.search_rentals("КАТАН", today=TODAY)
        self.assertEqual([c for _, _, c in rows], ["Іваненко Іван", "Шевчук Марія"])
        rows = self.service.search_rentals("ірина", today=TODAY)
        self.assertEqual([g for _, g, _ in rows], ["Каркасон", "Діксіт"])

    def test_text_and_status(self):
        rows = self.service.search_rentals("каркасон", statuses=[RentalStatus.RETURNED],
                                           today=TODAY)
        self.assertEqual([c for _, _, c in rows], ["Коваленко Олена"])

    def test_date_range(self):
        start, end = date(2026, 11, 20), date(2026, 12, 5)
        rows = self.service.search_rentals(date_from=start, date_to=end, today=TODAY)
        self.assertTrue(rows)
        self.assertTrue(all(start <= r.issue_date <= end for r, _, _ in rows))
        outside = [r for r in self.db.list_rentals() if not start <= r.issue_date <= end]
        self.assertEqual(len(rows) + len(outside), 14)

    def test_wrong_date_range(self):
        with self.assertRaises(ValueError):
            self.service.search_rentals(date_from=TODAY, date_to=date(2026, 1, 1))

    def test_sort_return_date_empty_last(self):
        rows = self.service.search_rentals(sort="return_date", descending=True,
                                           today=TODAY)
        dates = [r.return_date for r, _, _ in rows]
        filled = [d for d in dates if d]
        self.assertEqual(filled, sorted(filled, reverse=True))
        self.assertTrue(all(d is None for d in dates[len(filled):]))

    def test_sort_by_cost(self):
        costs = [r.cost for r, _, _ in
                 self.service.search_rentals(sort="cost", descending=True, today=TODAY)]
        self.assertEqual(costs, sorted(costs, reverse=True))

    def test_quick_search(self):
        games, clients, rentals = self.service.quick_search("катан", today=TODAY)
        self.assertEqual((len(games), len(clients), len(rentals)), (1, 0, 2))
        with self.assertRaises(ValueError):
            self.service.quick_search("   ")


class SearchMenuTest(unittest.TestCase):
    """Пункт 7 меню на демо-базі у файлі (введення підставляється)."""

    @classmethod
    def setUpClass(cls):
        handle, cls.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.remove(cls.path)
        db = Database(cls.path)
        fill_demo_data(RentalService(db))
        db.close()

    @classmethod
    def tearDownClass(cls):
        os.remove(cls.path)

    def run_menu(self, *answers):
        out = io.StringIO()
        with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
            main.main(self.path)
        return out.getvalue()

    def test_games_search_found(self):
        output = self.run_menu("7", "1", "кат", "", "", "", "", "", "", "", "0", "0")
        self.assertIn("Знайдено ігор: 1", output)
        self.assertIn("Катан", output)

    def test_games_filter_and_sort(self):
        output = self.run_menu("7", "1", "", "7", "4", "", "", "1", "3", "2", "0", "0")
        self.assertIn("Умови: жанр «Стратегія»; підходить для 4 гравців; "
                      "стан: є вільні примірники", output)
        self.assertIn("Сортування: популярність (кількість прокатів), за спаданням",
                      output)
        self.assertIn("Знайдено ігор: 2", output)

    def test_nothing_found_message(self):
        output = self.run_menu("7", "1", "zzz", "", "", "", "", "", "", "", "0", "0")
        self.assertIn(main.NOTHING_FOUND, output)

    def test_wrong_choice_asked_again(self):
        output = self.run_menu("7", "2", "", "9", "abc", "2", "", "", "0", "0")
        self.assertEqual(output.count("введіть номер від 1 до 4"), 2)
        self.assertIn("Знайдено клієнтів: 3", output)

    def test_rentals_overdue(self):
        output = self.run_menu("7", "3", "", "2", "", "", "", "", "0", "0")
        self.assertIn("Знайдено прокатів: 2", output)
        self.assertIn("Умови: стан: Прострочено", output)
        self.assertIn("«Монополія» → Ткаченко Андрій", output)
        self.assertIn("«Пандемія» → Петренко Петро", output)

    def test_quick_search(self):
        output = self.run_menu("7", "4", "ІРИНА", "0", "0")
        self.assertIn("Клієнти: 1", output)
        self.assertIn("Прокати: 2", output)

    def test_empty_database_message(self):
        out = io.StringIO()
        answers = ["7", "1", "", "", "", "", "", "", "", "", "0", "0"]
        with patch("builtins.input", side_effect=answers), redirect_stdout(out):
            main.main(":memory:")
        self.assertIn(main.EMPTY_DATABASE, out.getvalue())
        self.assertNotIn(main.NOTHING_FOUND, out.getvalue())

    def test_cancel_search(self):
        output = self.run_menu("7", "1", "-", "0", "0")
        self.assertIn(main.CANCELLED, output)


if __name__ == "__main__":
    unittest.main()
