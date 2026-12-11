-- День 12: перевірка обмежень SQLite прямим SQL, повз програму.
-- Запуск: sqlite3 -echo rental.db < docs/validation-checks.sql
-- Кожен запит, крім двох SELECT наприкінці, база має відхилити.
PRAGMA foreign_keys = ON;
UPDATE games SET price_per_day = -5 WHERE id = 1;
UPDATE games SET price_per_day = 'дорого' WHERE id = 1;
UPDATE games SET max_players = 99 WHERE id = 1;
INSERT INTO clients (full_name, phone, registered_at) VALUES ('Тест', '12345', '2026-12-10');
UPDATE clients SET phone = '+380502223344' WHERE id = 1;
UPDATE rentals SET due_date = '2026-12-32' WHERE id = 2;
UPDATE rentals SET return_date = '2020-01-01' WHERE id = 1;
DELETE FROM games WHERE id = 1;
UPDATE rentals SET status = 'ISSUED' WHERE id = 1;
SELECT id, title, price_per_day, max_players FROM games WHERE id = 1;
SELECT phone FROM clients WHERE id = 1;
