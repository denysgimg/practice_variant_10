"""Тести Дня 16: автоматичне виконання тест-кейсів з docs/test-cases.md.

Кожен тест = один тест-кейс (TC-01 ... TC-30) з тими самими передумовами,
кроками, вхідними даними і очікуваним результатом, що й у документі:

  * передумова: свіжа демонстраційна база (demo_data.py: 15 ігор,
    10 клієнтів, 14 прокатів, дати від сьогодні);
  * кроки: ті самі відповіді, які тестувальник вводить у меню
    (python main.py demo.db), або той самий SQL-запит до файлу бази;
  * очікуваний результат: точні повідомлення програми і стан даних
    у базі після дії (перевіряється окремим підключенням до файлу).

Якщо тест падає, у документі тест-кейс із тим самим ID вважається
не пройденим.
"""

import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

import demo_data
import main
from database import Database
from models import RentalStatus
from services import RentalService

S = RentalStatus
T = date.today()


def d(days):
    """Дата відносно сьогодні у форматі РРРР-ММ-ДД (T+3, T-5 у документі)."""
    return (T + timedelta(days=days)).isoformat()


class TestCaseBase(unittest.TestCase):
    """Передумова всіх тест-кейсів: файл demo.db з демонстраційними даними."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "demo.db")
        with redirect_stdout(io.StringIO()):
            demo_data.main(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def run_program(self, *answers):
        """Один запуск програми: python main.py demo.db + введення answers."""
        out = io.StringIO()
        with patch("builtins.input", side_effect=list(answers) + ["0", "0"]), \
                redirect_stdout(out):
            main.main(self.path)
        return out.getvalue()

    @contextmanager
    def service(self):
        """Окреме підключення до файлу: перевірка того, що записано в базу."""
        db = Database(self.path)
        try:
            yield RentalService(db)
        finally:
            db.close()

    def counts(self):
        with self.service() as service:
            return service.db.counts()

    def sql(self, statement):
        """Пряме виконання SQL (як sqlite3 у консолі) з увімкненими FOREIGN KEY."""
        con = sqlite3.connect(self.path)
        try:
            con.execute("PRAGMA foreign_keys = ON")
            con.execute(statement)
            con.commit()
        finally:
            con.close()


# ---------------------------------------------------------------- позитивні

class PositiveTest(TestCaseBase):

    def test_tc01_add_game(self):
        out = self.run_program("1", "2", "Азул", "Абстрактна", "2", "4", "8",
                               "55", "3", "3", "16", "0")
        self.assertIn("Гру додано, ID = 16", out)
        self.assertIn("[16] Азул (Абстрактна), 2-4 гравців, 8+, 55.00 грн/день, "
                      "вільно 3/3, доступна", out)
        with self.service() as service:
            game = service.get_game(16)
            self.assertEqual((game.title, game.price_per_day, game.total_copies,
                              game.available_copies), ("Азул", 55.0, 3, 3))

    def test_tc02_register_client_phone_normalized(self):
        out = self.run_program("2", "2", "Сидоренко Анна", "050 777 88 99",
                               "anna@example.com", "0")
        self.assertIn("Клієнта зареєстровано, ID = 11", out)
        self.assertIn(f"[11] Сидоренко Анна, тел. +380507778899, "
                      f"email: anna@example.com, зареєстровано {d(0)}", out)
        with self.service() as service:
            self.assertEqual(service.get_client(11).phone, "+380507778899")

    def test_tc03_issue_game(self):
        out = self.run_program("3", "1", "2", "3", "так")
        self.assertIn("Клієнт: Коваленко Олена, активних прокатів: 0 з 3. "
                      "Можна видавати.", out)
        self.assertIn(f"Строк:   3 дн., з {d(0)} до {d(3)}", out)  # День 17, BUG-02
        self.assertIn("До сплати: 80.00 × 3 = 240.00 грн", out)
        self.assertIn("Гру видано, ID прокату = 15", out)
        self.assertIn(f"[15] «Катан» → Коваленко Олена: {d(0)} … {d(3)}, "
                      f"повернено: —, 240.00 грн, Видано", out)
        self.assertIn("Гра «Катан»: вільно 1/2", out)
        with self.service() as service:
            rental = service.get_rental(15)
            self.assertEqual((rental.status, rental.cost), (S.ISSUED, 240.0))
            self.assertEqual(service.get_game(2).available_copies, 1)

    def test_tc04_return_on_time(self):
        out = self.run_program("4", "10", "", "так")
        self.assertIn("Повернено вчасно, штрафу немає.", out)
        self.assertIn("Гру повернено, прокат 10 закрито:", out)
        self.assertIn("Гра «Каркасон»: вільно 2/2", out)
        self.assertIn("У клієнта активних прокатів: 1 з 3", out)
        with self.service() as service:
            rental = service.get_rental(10)
            self.assertEqual((rental.status, rental.return_date), (S.RETURNED, T))
            self.assertIsNone(service.db.get_fine_by_rental(10))

    def test_tc05_return_overdue_with_fine(self):
        out = self.run_program("4", "8", "", "так")
        self.assertIn("Прострочено 6 дн. Тариф: стандартний, 50% ціни за день.", out)
        self.assertIn("Штраф: 6 дн. = 105.00 грн", out)
        self.assertIn("Нараховано штраф [4] штраф за прокат #8: 6 дн., 105.00 грн, "
                      "НЕ сплачено", out)
        self.assertIn("Несплачені штрафи клієнта: 105.00 грн", out)
        with self.service() as service:
            fine = service.get_fine(4)
            self.assertEqual((fine.rental_id, fine.days_overdue, fine.amount,
                              fine.is_paid), (8, 6, 105.0, False))
            self.assertEqual(service.get_rental(8).status, S.RETURNED)

    def test_tc06_pay_fine(self):
        out = self.run_program("6", "3", "так")
        self.assertIn("[3] штраф за прокат #7: 3 дн., 120.00 грн, сплачено", out)
        self.assertIn("Клієнт: Шевчук Марія. Боргів немає, клієнту знову можна "
                      "видавати ігри.", out)
        with self.service() as service:
            self.assertTrue(service.get_fine(3).is_paid)
            self.assertEqual(service.unpaid_total(5), 0)

    def test_tc07_search_filter_sort(self):
        out = self.run_program("7", "1", "", "1", "4", "", "", "", "2", "2", "0")
        self.assertIn("Умови: жанр «Вечірка»; підходить для 4 гравців", out)
        self.assertIn("Сортування: ціна за день, за спаданням", out)
        self.assertIn("Знайдено ігор: 3", out)
        found = [line for line in out.splitlines() if "| прокатів:" in line]
        self.assertEqual([line.split("]")[0] + "]" for line in found],
                         ["  [3]", "  [4]", "  [13]"])  # 50 > 45 > 40 грн

    def test_tc08_tariff_strategy_and_restart(self):
        out = self.run_program("10", "2", "2", "так", "0")
        self.assertIn("Основний тариф змінено: перший день без штрафу, "
                      "далі 50% ціни за день.", out)
        out = self.run_program("4", "8", "", "так")  # новий запуск програми
        self.assertIn("Тариф: перший день без штрафу, далі 50% ціни за день.", out)
        self.assertIn("Штраф: 6 дн. = 87.50 грн", out)
        with self.service() as service:
            self.assertEqual(service.fine_strategy.CODE, "grace")
            self.assertEqual(service.get_fine(4).amount, 87.5)


# ---------------------------------------------------------------- негативні

class NegativeTest(TestCaseBase):

    def test_tc09_refuse_client_with_unpaid_fine(self):
        out = self.run_program("3", "5")
        self.assertIn("Відмова: у клієнта є несплачений штраф 120.00 грн. "
                      "Прокат не оформлено.", out)
        self.assertEqual(self.counts()["rentals"], 14)

    def test_tc10_refuse_client_with_overdue_rental(self):
        out = self.run_program("3", "3")
        self.assertIn("Відмова: у клієнта є прострочений прокат. "
                      "Прокат не оформлено.", out)
        self.assertEqual(self.counts()["rentals"], 14)

    def test_tc11_game_without_copies_or_written_off(self):
        out = self.run_program("3", "1", "3", "9", "-")
        self.assertIn("Помилка: Немає вільних примірників гри «Діксіт». "
                      "Оберіть іншу гру або «-» для скасування.", out)
        self.assertIn("Помилка: Гру «Шакал» списано.", out)
        self.assertIn("Скасовано, нічого не збережено.", out)
        self.assertEqual(self.counts()["rentals"], 14)

    def test_tc12_repeat_return(self):
        with self.service() as service:
            returned = service.get_rental(1).return_date.isoformat()
        out = self.run_program("4", "1")
        self.assertIn(f"Помилка: Прокат 1 уже закрито: гру повернено {returned}. "
                      "Повторне повернення неможливе. Повернення не підтверджено, "
                      "дані не змінено.", out)
        with self.service() as service:
            self.assertEqual(service.get_game(1).available_copies, 1)
            self.assertEqual(len(service.db.list_fines()), 3)

    def test_tc13_duplicate_phone(self):
        out = self.run_program("2", "2", "Новий Клієнт", "+380931112233", "-")
        self.assertIn("Помилка: телефон +380931112233 уже має клієнт "
                      "[1] Коваленко Олена. Спробуйте ще раз.", out)
        self.assertEqual(self.counts()["clients"], 10)

    def test_tc14_delete_game_in_rental(self):
        out = self.run_program("1", "5", "1")
        self.assertIn("Помилка: Неможливо видалити: гра зараз у прокаті "
                      "(видано 1 прим.).", out)
        with self.service() as service:
            self.assertIsNotNone(service.get_game(1))

    def test_tc15_min_players_greater_than_max(self):
        out = self.run_program("1", "2", "Тест", "Стратегія", "5", "3", "-")
        self.assertIn("Помилка: число має бути не менше 5.", out)
        self.assertIn("Скасовано, нічого не збережено.", out)
        self.assertEqual(self.counts()["games"], 15)

    def test_tc16_wrong_menu_item_and_id(self):
        out = self.run_program("15", "abc", "", "3", "abc", "999", "-")
        self.assertIn("Помилка: пункту «15» немає в меню. Введіть число від 0 до 10.",
                      out)
        self.assertIn("Помилка: пункту «abc» немає в меню.", out)
        self.assertIn("Помилка: нічого не введено. Введіть число від 0 до 10.", out)
        self.assertIn("Помилка: «abc» не є цілим числом.", out)
        self.assertIn("Помилка: клієнта з ID 999 не знайдено. Спробуйте ще раз.", out)
        self.assertIn("Роботу завершено. До побачення!", out)
        self.assertEqual(self.counts()["rentals"], 14)


# ---------------------------------------------------------------- граничні

class BoundaryTest(TestCaseBase):

    def test_tc17_rental_days_1_and_14_accepted(self):
        out = self.run_program("3", "1", "5", "14", "так", "3", "2", "14", "1", "так")
        self.assertIn("До сплати: 30.00 × 14 = 420.00 грн", out)
        self.assertIn(f"Повернути до {d(14)}, до сплати 420.00 грн.", out)
        self.assertIn("До сплати: 15.00 × 1 = 15.00 грн", out)
        self.assertIn(f"Повернути до {d(1)}, до сплати 15.00 грн.", out)
        self.assertEqual(self.counts()["rentals"], 16)

    def test_tc18_rental_days_0_and_15_rejected(self):
        out = self.run_program("3", "1", "2", "0", "15", "-")
        self.assertIn("Помилка: число має бути не менше 1.", out)
        self.assertIn("Помилка: число має бути не більше 14.", out)
        self.assertIn("Скасовано, нічого не збережено.", out)
        self.assertEqual(self.counts()["rentals"], 14)

    def test_tc19_limit_three_active_rentals(self):
        out = self.run_program("3", "7", "5", "2", "так", "3", "7")
        self.assertIn("Клієнт: Мельник Ірина, активних прокатів: 2 з 3. "
                      "Можна видавати.", out)
        self.assertIn("У клієнта активних прокатів: 3 з 3", out)
        self.assertIn("Відмова: у клієнта вже 3 активні прокати. "
                      "Прокат не оформлено.", out)
        self.assertEqual(self.counts()["rentals"], 15)

    def test_tc20_cancel_next_day_yes_after_two_days_no(self):
        out = self.run_program("8", "5", "14", "так", "0", "8", "5", "13", "0")
        self.assertIn("Прокат 14 скасовано, «Еволюція»: вільно 1/1. "
                      "Повернути клієнту 110.00 грн.", out)
        self.assertIn(f"Помилка: Скасувати можна лише в день видачі або наступного "
                      f"дня (видано {d(-2)}).", out)
        with self.service() as service:
            self.assertEqual(service.get_rental(14).status, S.CANCELLED)
            self.assertEqual(service.get_rental(13).status, S.ISSUED)

    def test_tc21_return_on_due_date_and_one_day_late(self):
        out = self.run_program("4", "12", "", "так")
        self.assertIn(f"повернути до {d(0)}, повертає {d(0)}", out)
        self.assertIn("Повернено вчасно, штрафу немає.", out)
        out = self.run_program("4", "11", "", "так")
        self.assertIn("Прострочено 1 дн.", out)
        self.assertIn("Штраф: 1 дн. = 37.75 грн", out)  # 75.50 × 50% × 1
        with self.service() as service:
            self.assertIsNone(service.db.get_fine_by_rental(12))
            self.assertEqual(service.db.get_fine_by_rental(11).amount, 37.75)

    def test_tc22_game_field_limits(self):
        out = self.run_program("1", "2", "Колекційна", "Стратегія", "1", "21", "20",
                               "19", "18", "10000.01", "0", "10000", "51", "50", "0")
        self.assertIn("Помилка: число має бути не більше 20.", out)
        self.assertIn("Помилка: число має бути не більше 18.", out)
        self.assertIn("Помилка: Ціна за день: не більше 10000 грн.", out)
        self.assertIn("Помилка: ціна має бути більшою за 0.", out)
        self.assertIn("Помилка: число має бути не більше 50.", out)
        self.assertIn("[16] Колекційна (Стратегія), 1-20 гравців, 18+, "
                      "10000.00 грн/день, вільно 50/50, доступна", out)


# ---------------------------------------------------------------- стани

class StateTest(TestCaseBase):

    def test_tc23_overdue_to_issued_forbidden(self):
        out = self.run_program("8", "7", "11", "1", "0")
        self.assertIn("Поточний стан: «Прострочено»", out)
        self.assertIn("«Видано» → «Прострочено» (Прострочення)", out)
        self.assertIn("+ дозволено  → «Повернено»", out)  # День 17, BUG-02
        self.assertIn("Помилка: Недопустимий перехід стану прокату 11: «Прострочено» "
                      "→ «Видано» (строк уже минув, продовжити прострочений прокат "
                      "не можна. Дозволено: «Повернено»). Стан не змінено.", out)
        with self.service() as service:
            self.assertEqual(service.get_rental(11).status, S.OVERDUE)

    def test_tc24_returned_is_final(self):
        out = self.run_program("8", "7", "1", "1", "0")
        self.assertIn("немає: кінцевий стан, будь-яка зміна буде відхилена", out)
        self.assertIn("Помилка: Недопустимий перехід стану прокату 1: «Повернено» → "
                      "«Видано» («Повернено» є кінцевим станом, з нього переходів "
                      "немає). Стан не змінено.", out)
        with self.service() as service:
            self.assertEqual(service.get_rental(1).status, S.RETURNED)

    def test_tc25_cancelled_cannot_be_returned(self):
        out = self.run_program("8", "5", "14", "так", "0", "4", "14", "-")
        self.assertIn("Запис прокату збережено зі статусом «Скасовано»", out)
        self.assertIn("Помилка: Прокат 14 скасовано, повертати нічого. "
                      "Повернення не підтверджено, дані не змінено.", out)
        with self.service() as service:
            self.assertEqual(service.get_rental(14).status, S.CANCELLED)
            self.assertIsNone(service.get_rental(14).return_date)
            self.assertEqual(service.get_game(11).available_copies, 1)


# ---------------------------------------------------- збереження і обмеження БД

class DatabaseTest(TestCaseBase):

    def test_tc26_data_kept_after_restart(self):
        self.run_program("3", "1", "2", "3", "так")
        out = self.run_program("8", "2", "15", "0")  # новий запуск, той самий файл
        self.assertIn("ігор: 15, клієнтів: 10, прокатів: 15", out)
        self.assertIn(f"[15] «Катан» → Коваленко Олена: {d(0)} … {d(3)}, "
                      f"повернено: —, 240.00 грн, Видано", out)
        with self.service() as service:
            self.assertEqual(service.get_game(2).available_copies, 1)

    def test_tc27_check_available_copies(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "CHECK constraint failed: available_copies "
                                    "BETWEEN 0 AND total_copies"):
            self.sql("UPDATE games SET available_copies = 5 WHERE id = 3")
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "CHECK constraint failed: price_per_day > 0"):
            self.sql("UPDATE games SET price_per_day = 0 WHERE id = 1")
        with self.service() as service:
            self.assertEqual(service.get_game(3).available_copies, 0)
            self.assertEqual(service.get_game(1).price_per_day, 60.0)

    def test_tc28_unique_and_format_of_phone(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "UNIQUE constraint failed: clients.phone"):
            self.sql("INSERT INTO clients (full_name, phone, registered_at) "
                     "VALUES ('Дубль Телефону', '+380931112233', '2026-12-14')")
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "телефон має бути у форматі \\+380XXXXXXXXX"):
            self.sql("INSERT INTO clients (full_name, phone, registered_at) "
                     "VALUES ('Тест Формату', '0931112233', '2026-12-14')")
        self.assertEqual(self.counts()["clients"], 10)

    def test_tc29_state_trigger(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "Недопустимий перехід стану прокату: "
                                    "перехід заборонено"):
            self.sql("UPDATE rentals SET status = 'ISSUED' WHERE id = 1")
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "новий прокат має бути ISSUED"):
            self.sql("INSERT INTO rentals (game_id, client_id, issue_date, due_date, "
                     "cost, status) VALUES (1, 1, '2026-12-14', '2026-12-17', 180, "
                     "'RETURNED')")
        with self.service() as service:
            self.assertEqual(service.get_rental(1).status, S.RETURNED)

    def test_tc30_foreign_key_and_one_fine_per_rental(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "FOREIGN KEY constraint failed"):
            self.sql("INSERT INTO rentals (game_id, client_id, issue_date, due_date, "
                     "cost, status) VALUES (999, 1, '2026-12-14', '2026-12-17', 90, "
                     "'ISSUED')")
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "UNIQUE constraint failed: fines.rental_id"):
            self.sql("INSERT INTO fines (rental_id, days_overdue, amount) "
                     "VALUES (2, 1, 10)")
        counts = self.counts()
        self.assertEqual((counts["rentals"], counts["fines"]), (14, 3))


if __name__ == "__main__":
    unittest.main()
