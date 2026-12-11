"""Тести Дня 15: інтеграційна перевірка програми (docs/integration-check.md).

Окремі модулі (main.py -> services.py -> fine_strategies.py, models.py ->
database.py -> SQLite) перевіряються РАЗОМ, від першого введення в меню
до запису в базі і повторного запуску програми:

  С-1  повний цикл через меню: гра, клієнт, видача, повернення, історія,
       перезапуск програми з тим самим файлом бази;
  С-2  прострочення: звіт (пункт 5), зміна тарифу (10), повернення зі
       штрафом (4), відмова у видачі боржнику (3), оплата (6), нова
       видача, статистика (9) і тариф після перезапуску;
  С-3  помилкова видача: скасування, стан прокату, пошук скасованого
       прокату, неіснуючий ID, гра знову доступна;
  С-4  кожен пункт головного меню відкривається на демо-даних;
  С-5  відокремлення бізнес-логіки від SQLite: імпорти, відсутність SQL
       у сервісі, меню без service.db, сервіс на сховищі без SQLite.
"""

import ast
import io
import os
import re
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

import demo_data
import main
from database import Database
from models import Client, Game, OperationType, RentalStatus
from services import RentalService

S = RentalStatus
OP = OperationType
TODAY = date.today()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GAME = ["1", "2", "Каркасон", "Стратегія", "2", "5", "7", "60", "2", "0"]
CLIENT = ["2", "2", "Мельник Ірина", "067 123 45 67", "", "0"]


def run_program(path, *answers):
    """Запуск програми (main.main) з тим самим файлом бази і введенням answers."""
    out = io.StringIO()
    with patch("builtins.input", side_effect=list(answers) + ["0"]), \
            redirect_stdout(out):
        main.main(path)
    return out.getvalue()


class FileDbTestCase(unittest.TestCase):
    """Кожен тест має власний файл бази у тимчасовій папці."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "rental.db")

    def tearDown(self):
        self.tmp.cleanup()

    @contextmanager
    def service(self):
        """Окреме підключення до того самого файлу (як інша сесія програми)."""
        db = Database(self.path)
        try:
            yield RentalService(db)
        finally:
            db.close()


class FullCycleThroughMenuTest(FileDbTestCase):
    """С-1: усе через меню, потім перезапуск програми."""

    def test_add_issue_return_history_restart(self):
        output = run_program(
            self.path, *GAME, *CLIENT,
            "3", "1", "1", "3", "так",         # видати гру на 3 дні
            "4", "1", "", "так",               # повернути сьогодні
            "8", "3", "1", "0")                # історія клієнта
        self.assertIn("Гру додано, ID = 1", output)
        self.assertIn("Клієнта зареєстровано, ID = 1", output)
        self.assertIn("+380671234567", output)       # телефон нормалізовано
        self.assertIn("Гру видано, ID прокату = 1", output)
        self.assertIn("до сплати 180.00 грн", output)
        self.assertIn("Повернено вчасно, штрафу немає", output)
        self.assertIn("Історія клієнта «Мельник Ірина»", output)
        self.assertNotIn("Непередбачена помилка", output)

        # перезапуск: нова програма бачить ті самі дані
        output = run_program(self.path, "9", "1", "1", "0")
        self.assertIn("ігор: 1, клієнтів: 1, прокатів: 1", output)
        self.assertIn("Прокати: 1 (Видано: 0, Прострочено: 0, Повернено: 1, "
                      "Скасовано: 0)", output)
        self.assertIn("Виручка за прокат (без скасованих): 180.00 грн", output)
        self.assertIn("Найпопулярніші ігри: «Каркасон» (1)", output)
        with self.service() as service:
            self.assertEqual(service.get_game(1).available_copies, 2)
            kinds = [op.op_type for op, _, _ in service.operation_history(rental_id=1)]
            self.assertEqual(kinds, [OP.ISSUE, OP.RETURN])


class OverdueFineTariffTest(FileDbTestCase):
    """С-2: прострочення -> тариф -> штраф -> BR-04 -> оплата -> нова видача."""

    def setUp(self):
        super().setUp()
        with self.service() as service:
            game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 2))
            client = service.register_client(Client("Олена Коваленко", "+380931112233"))
            # видано 10 днів тому на 3 дні: сьогодні 7 днів прострочення
            service.issue_game(client.id, game.id, 3, TODAY - timedelta(days=10))

    def test_overdue_to_new_issue(self):
        output = run_program(self.path, "5")
        self.assertIn("прострочено 7 дн., штраф сьогодні 175.00 грн", output)  # 7×25

        output = run_program(
            self.path,
            "10", "2", "2", "так", "0",   # тариф «перший день без штрафу»
            "5",                          # звіт уже за новим тарифом
            "4", "1", "", "так",          # повернення
            "3", "1",                     # спроба видати боржнику
            "6", "1", "так",              # оплата штрафу
            "3", "1", "1", "2", "так",    # тепер видача дозволена
            "9")
        self.assertIn("Основний тариф змінено: перший день без штрафу", output)
        self.assertIn("прострочено 7 дн., штраф сьогодні 150.00 грн", output)  # 6×25
        self.assertIn("Штраф: 7 дн. = 150.00 грн", output)
        self.assertIn("Відмова: у клієнта є несплачений штраф 150.00 грн. "
                      "Прокат не оформлено.", output)
        self.assertIn("Боргів немає, клієнту знову можна видавати ігри", output)
        self.assertIn("Гру видано, ID прокату = 2", output)
        self.assertIn("Штрафи: 1 на 150.00 грн, сплачено 150.00, борг 0.00 грн",
                      output)
        self.assertIn("Прокати: 2 (Видано: 1, Прострочено: 0, Повернено: 1", output)

        with self.service() as service:  # перевірка в базі і після перезапуску
            self.assertEqual(service.fine_strategy.CODE, "grace")
            kinds = [op.op_type for op, _, _ in service.operation_history(rental_id=1)]
            self.assertEqual(kinds, [OP.ISSUE, OP.OVERDUE, OP.RETURN, OP.FINE_PAID])
            self.assertEqual(service.unpaid_total(1), 0)
            self.assertEqual(service.get_game(1).available_copies, 1)


class CancelStateSearchTest(FileDbTestCase):
    """С-3: скасування помилкової видачі, стан, пошук, неіснуючий ID."""

    def setUp(self):
        super().setUp()
        with self.service() as service:
            service.add_game(Game("Катан", "Стратегія", 3, 4, 10, 80.0, 1))
            service.register_client(Client("Петренко Петро", "+380501112233"))

    def test_cancel_then_state_and_search(self):
        output = run_program(
            self.path,
            "3", "1", "1", "2", "так",     # видача
            "8", "5", "1", "так",          # скасування (BR-20)
            "5", "1",                      # повторне скасування
            "7", "1", "",                  # стан прокату: кінцевий
            "2", "999", "0",               # неіснуючий прокат
            "7", "3", "", "4", "", "", "", "", "0",  # пошук: стан «Скасовано»
            "3", "1", "1", "1", "так")     # гра знову доступна
        self.assertIn("Прокат 1 скасовано, «Катан»: вільно 1/1", output)
        self.assertIn("Прокат 1 уже скасовано, повторне скасування неможливе", output)
        self.assertIn("Поточний стан: «Скасовано»", output)
        self.assertIn("кінцевий стан", output)
        self.assertIn("Прокат з ID 999 не знайдено.", output)
        self.assertIn("Знайдено прокатів: 1", output)
        self.assertIn("Гру видано, ID прокату = 2", output)
        self.assertNotIn("Непередбачена помилка", output)
        with self.service() as service:
            stats = service.statistics()
            self.assertEqual(stats.rentals_by_status[S.CANCELLED], 1)
            self.assertEqual(stats.revenue, 80.0)   # скасований не рахується


class AllMenuItemsTest(unittest.TestCase):
    """С-4: кожен пункт головного меню працює на демо-даних (без заглушок)."""

    def test_every_item_on_demo_data(self):
        db = Database(":memory:")
        service = RentalService(db)
        demo_data.fill_demo_data(service, TODAY)
        menu = main.build_menu(service)
        answers = {  # мінімальне введення, щоб вийти з кожного пункту
            "1": ["1", "0"], "2": ["1", "0"], "3": ["-"], "4": ["-"],
            "5": [], "6": ["-"], "7": ["4", "Катан", "0"], "8": ["1", "0"],
            "9": [], "10": ["1", "0"],
        }
        self.assertEqual(sorted(menu, key=int), sorted(answers, key=int))
        for key, inputs in answers.items():
            out = io.StringIO()
            with patch("builtins.input", side_effect=inputs), redirect_stdout(out):
                main.handle_choice(key, menu)
            text = out.getvalue()
            self.assertNotIn("Непередбачена помилка", text, key)
            self.assertNotIn("пізніше", text, key)
        overdue = service.overdue_report(TODAY)
        self.assertEqual([item.rental.id for item in overdue], [8, 11])
        self.assertEqual(sum(i.fine_amount for i in overdue),
                         service.statistics(TODAY).overdue_fines_expected)
        db.close()


# ---------- С-5: відокремлення бізнес-логіки від SQLite ----------

SQL = re.compile(r"\b(SELECT|INSERT\s+INTO|DELETE\s+FROM|UPDATE\s+\w+\s+SET|"
                 r"CREATE\s+TABLE|PRAGMA)\b", re.IGNORECASE)


def parse(filename):
    with open(os.path.join(ROOT, filename), encoding="utf-8") as file:
        return ast.parse(file.read())


def imported_modules(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    return names


def code_strings(tree):
    """Рядки в коді, крім docstring (документація може згадувати SQL)."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and \
                    isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings]


class LayerSeparationTest(unittest.TestCase):
    def test_business_modules_do_not_import_sqlite(self):
        for filename in ("services.py", "models.py", "fine_strategies.py"):
            modules = imported_modules(parse(filename))
            self.assertNotIn("sqlite3", modules, filename)
            self.assertNotIn("database", modules, filename)

    def test_no_sql_in_business_logic(self):
        for filename in ("services.py", "models.py", "fine_strategies.py", "main.py"):
            found = [s for s in code_strings(parse(filename)) if SQL.search(s)]
            self.assertEqual(found, [], filename)

    def test_menu_uses_only_service(self):
        """main.py не звертається до service.db (було 32 рази до Дня 15)."""
        tree = parse("main.py")
        bypass = [node.lineno for node in ast.walk(tree)
                  if isinstance(node, ast.Attribute) and node.attr == "db"]
        self.assertEqual(bypass, [])
        self.assertNotIn("sqlite3", imported_modules(tree))

    def test_sql_only_in_database_module(self):
        self.assertIn("sqlite3", imported_modules(parse("database.py")))
        self.assertTrue(any(SQL.search(s) for s in code_strings(parse("database.py"))))


class MemoryStorage:
    """Сховище без SQLite: лише ті методи, які викликає RentalService.

    Якщо сервіс працює з ним так само, як з Database, значить бізнес-логіка
    залежить від інтерфейсу сховища, а не від SQLite.
    """

    def __init__(self):
        self.games, self.clients, self.rentals, self.fines = {}, {}, {}, {}
        self.operations, self.settings = [], {}

    @contextmanager
    def transaction(self):
        yield

    @staticmethod
    def _save(table, obj):
        obj.id = len(table) + 1
        table[obj.id] = obj
        return obj

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value

    def add_game(self, game):
        return self._save(self.games, game)

    def add_client(self, client):
        return self._save(self.clients, client)

    def add_rental(self, rental):
        return self._save(self.rentals, rental)

    def add_fine(self, fine):
        return self._save(self.fines, fine)

    def add_operation(self, operation):
        self.operations.append(operation)

    def get_game(self, game_id):
        return self.games.get(game_id)

    def get_client(self, client_id):
        return self.clients.get(client_id)

    def get_rental(self, rental_id):
        return self.rentals.get(rental_id)

    def get_fine(self, fine_id):
        return self.fines.get(fine_id)

    def get_fine_by_rental(self, rental_id):
        return next((f for f in self.fines.values() if f.rental_id == rental_id), None)

    def list_rentals(self, client_id=None, game_id=None, statuses=None):
        return [r for r in self.rentals.values()
                if client_id in (None, r.client_id) and game_id in (None, r.game_id)
                and (not statuses or r.status in statuses)]

    def list_fines(self, client_id=None, only_unpaid=False):
        return [f for f in self.fines.values()
                if client_id in (None, self.rentals[f.rental_id].client_id)
                and not (only_unpaid and f.is_paid)]

    def rental_details(self, rental_id=None, client_id=None):
        return [(r, self.games[r.game_id].title, self.clients[r.client_id].full_name)
                for r in self.list_rentals(client_id=client_id)
                if rental_id in (None, r.id)]

    def update_rental(self, rental):
        self.rentals[rental.id] = rental

    def take_game_copy(self, game_id):
        game = self.games[game_id]
        if not game.is_active or game.available_copies <= 0:
            return 0
        game.available_copies -= 1
        return 1

    def return_game_copy(self, game_id):
        game = self.games[game_id]
        if game.available_copies >= game.total_copies:
            return 0
        game.available_copies += 1
        return 1

    def finish_rental(self, rental, allowed_from):
        self.rentals[rental.id] = rental
        return 1

    def mark_fine_paid(self, fine_id):
        self.fines[fine_id].is_paid = True
        return 1


class ServiceWithoutSqliteTest(unittest.TestCase):
    def test_business_process_on_memory_storage(self):
        storage = MemoryStorage()
        service = RentalService(storage)
        game = service.add_game(Game("Діксіт", "Вечірка", 3, 8, 8, 50.0, 1))
        client = service.register_client(Client("Олена Коваленко", "+380931112233"))
        issued = TODAY - timedelta(days=10)

        rental = service.issue_game(client.id, game.id, 3, issued)
        self.assertEqual(service.get_game(game.id).available_copies, 0)
        with self.assertRaisesRegex(ValueError, "Немає вільних примірників"):
            service.issue_game(client.id, game.id, 3, issued)  # BR-01

        self.assertEqual(service.overdue_report(TODAY)[0].fine_amount, 175.0)
        fine = service.return_game(rental.id, TODAY)
        self.assertEqual((fine.days_overdue, fine.amount), (7, 175.0))
        self.assertEqual(storage.rentals[rental.id].status, S.RETURNED)
        with self.assertRaisesRegex(ValueError, "несплачений штраф 175.00"):
            service.prepare_issue(client.id, game.id, 2)  # BR-04
        service.pay_fine(fine.id, TODAY)
        self.assertEqual(service.payment_summary(fine.id).unpaid_left, 0)
        service.set_fine_tariff("capped")
        self.assertEqual(storage.settings["fine_tariff"], "capped")
        self.assertEqual([op.op_type for op in storage.operations],
                         [OP.ISSUE, OP.OVERDUE, OP.RETURN, OP.FINE_PAID])


if __name__ == "__main__":
    unittest.main()
