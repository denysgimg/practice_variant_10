"""Перегляд бази SQLite для демонстрації на захисті (День 20).

Показує таблиці, кількість записів, зв'язки (зовнішні ключі), тригери
і кілька записів з об'єднанням таблиць (JOIN). Базу відкриває ЛИШЕ для
читання, тому нічого в ній не змінює.

Запуск:
    python show_db.py            # rental.db
    python show_db.py demo.db    # демонстраційна база
"""

import os
import sqlite3
import sys
from pathlib import Path

STATUS_UA = {
    "ISSUED": "Видано",
    "OVERDUE": "Прострочено",
    "RETURNED": "Повернено",
    "CANCELLED": "Скасовано",
}


def open_read_only(path):
    """Відкрити наявну базу лише для читання (mode=ro)."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    # as_uri() дає file:///C:/... у Windows; кирилиця і пробіли кодуються %XX
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def show(path):
    conn = open_read_only(path)
    try:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]

        print(f"База: {path} ({os.path.getsize(path)} байт)")
        print(f"\n1. Таблиці ({len(tables)}) і кількість записів:")
        for name in tables:
            count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            print(f"   {name:<20} {count:>4}")

        print("\n2. Зв'язки між таблицями (FOREIGN KEY):")
        for name in tables:
            for fk in conn.execute(f'PRAGMA foreign_key_list("{name}")'):
                # fk: id, seq, table, from, to, on_update, on_delete, match
                print(f"   {name}.{fk[3]} -> {fk[2]}.{fk[4]}")

        triggers = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' ORDER BY name")]
        print(f"\n3. Тригери: {len(triggers)} "
              "(перевірка даних і заборонених переходів стану)")

        print("\n4. Останні 5 прокатів (JOIN rentals + games + clients, LEFT JOIN fines):")
        rows = conn.execute(
            "SELECT r.id, g.title, c.full_name, r.issue_date, r.due_date, "
            "       r.return_date, r.status, f.amount, f.is_paid "
            "FROM rentals r "
            "JOIN games g ON g.id = r.game_id "
            "JOIN clients c ON c.id = r.client_id "
            "LEFT JOIN fines f ON f.rental_id = r.id "
            "ORDER BY r.id DESC LIMIT 5").fetchall()
        for rid, title, client, issued, due, returned, status, fine, paid in rows:
            line = (f"   [{rid}] «{title}» → {client}: {issued} … {due}, "
                    f"повернено: {returned or '—'}, {STATUS_UA.get(status, status)}")
            if fine is not None:
                line += f", штраф {fine:.2f} грн ({'сплачено' if paid else 'НЕ сплачено'})"
            print(line)

        tariff = conn.execute(
            "SELECT value FROM settings WHERE key = 'fine_tariff'").fetchone()
        if tariff:
            print(f"\n5. Збережений тариф штрафу (таблиця settings): {tariff[0]}")
    finally:
        conn.close()


def main(argv):
    path = argv[1] if len(argv) > 1 else "rental.db"
    try:
        show(path)
    except FileNotFoundError:
        print(f"Файл бази «{path}» не знайдено. Спочатку запустіть програму "
              "(python main.py) або python demo_data.py.")
        return 1
    except sqlite3.Error as error:
        print(f"Не вдалося прочитати базу «{path}»: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
