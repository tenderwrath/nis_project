"""Функции данных для приложения Streamlit и модуля овербукинга.

Читает hotels.duckdb (результат скриптов 01-03), ничего не меняет. Положить рядом с приложением:
    data_api.py, hotels.duckdb

    import data_api as d
    d.get_capacity("City Hotel")                              # 226
    d.get_date_range()                                        # (date(2017,1,1), date(2017,8,31))
    d.get_night_summary("City Hotel", "2017-07-15", 7)        # словарь: на книгах, итог, ёмкость, цена
    d.get_bookings_on_books("City Hotel", "2017-07-15", 7)    # таблица броней для модели Арины

Что значит «на книгах за N дней до даты»: бронь создана не позже (дата - N) и к этому моменту
не отменена. No-Show отмены не имеет, до заезда он числится активной бронью. Это число N для
овербукинга. Итоговые числа (final_*) - то, чем всё закончилось на самом деле, нужны для проверки.
"""
import datetime as dt
import os

import duckdb
import pandas as pd

try:
    _HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:  # вставлено в ячейку Colab/Jupyter
    _HERE = os.getcwd()
DB_PATH = os.environ.get("HOTELS_DB", os.path.join(_HERE, "hotels.duckdb"))

TEST_START = dt.date(2017, 1, 1)   # тестовый период: заезды 2017 года


def _con():
    return duckdb.connect(DB_PATH, read_only=True)


def _as_date(x) -> dt.date:
    return pd.to_datetime(x).date()


def get_hotels() -> list:
    """Список отелей: ['City Hotel', 'Resort Hotel']."""
    with _con() as c:
        return [r[0] for r in c.execute("SELECT hotel FROM capacity ORDER BY hotel").fetchall()]


def get_capacity(hotel: str, share: float = 1.0) -> int:
    """Ёмкость отеля: максимум занятых номеров за ночь в 2016 году, умноженный на share.
    share < 1 нужен, чтобы овербукинг в тесте вообще срабатывал (ёмкость - допущение, см. словарь)."""
    with _con() as c:
        row = c.execute("SELECT capacity_max FROM capacity WHERE hotel = ?", [hotel]).fetchone()
    if row is None:
        raise ValueError(f"неизвестный отель: {hotel!r}; доступны: {get_hotels()}")
    return int(round(row[0] * share))


def get_date_range(hotel: str = None):
    """Диапазон дат для выбора в приложении: полные ночи тестового периода (2017)."""
    with _con() as c:
        q = "SELECT min(night), max(night) FROM night_mart WHERE is_complete AND night >= ?"
        args = [TEST_START]
        if hotel:
            q += " AND hotel = ?"
            args.append(hotel)
        lo, hi = c.execute(q, args).fetchone()
    return lo, hi


def get_night_summary(hotel: str, night, days_before: int = 7, capacity_share: float = 1.0) -> dict:
    """Сводка по ночи: что было на книгах за days_before дней до неё и чем закончилось."""
    night = _as_date(night)
    asof = night - dt.timedelta(days=days_before)
    with _con() as c:
        on_books = c.execute(
            """SELECT count(*) FROM clean
               WHERE hotel = ? AND nights > 0 AND arrival_date <= ? AND departure_date > ?
                 AND booking_date <= ? AND (cancel_date IS NULL OR cancel_date > ?)""",
            [hotel, night, night, asof, asof]).fetchone()[0]
        m = c.execute(
            """SELECT rooms_booked, rooms_canceled, rooms_occupied, avg_adr, is_complete
               FROM night_mart WHERE hotel = ? AND night = ?""", [hotel, night]).fetchone()
    if m is None:
        raise ValueError(f"нет данных по ночи {night} для {hotel}")
    return {
        "hotel": hotel, "night": night, "asof": asof, "days_before": days_before,
        "capacity": get_capacity(hotel, capacity_share),
        "on_books": int(on_books),
        "final_booked": int(m[0]), "final_canceled": int(m[1]), "final_occupied": int(m[2]),
        "avg_adr": None if pd.isna(m[3]) else float(m[3]),
        "is_complete": bool(m[4]),
    }


def get_bookings_on_books(hotel: str, night, days_before: int = 7) -> pd.DataFrame:
    """Брони на книгах за days_before дней до ночи, с теми же колонками, что в train.csv/test.csv,
    плюс booking_id (номер строки в исходном файле). Колонка is_canceled - факт (для проверки),
    при подаче в модель её нужно убрать вместе с booking_id."""
    night = _as_date(night)
    asof = night - dt.timedelta(days=days_before)
    with _con() as c:
        cols = [r[0] for r in c.execute("DESCRIBE model_test").fetchall()]
        sel = ", ".join(f'"{x}"' for x in cols)
        df = c.execute(
            f"""SELECT rowid AS booking_id, {sel} FROM clean
                WHERE hotel = ? AND nights > 0 AND arrival_date <= ? AND departure_date > ?
                  AND booking_date <= ? AND (cancel_date IS NULL OR cancel_date > ?)
                ORDER BY rowid""",
            [hotel, night, night, asof, asof]).df()
    return df


if __name__ == "__main__":
    # самопроверка на контрольных числах (City Hotel, ночь 2017-07-15)
    print("отели:", get_hotels(), "| диапазон дат:", get_date_range())
    s = get_night_summary("City Hotel", "2017-07-15", 7)
    print(s)
    ok = (s["on_books"], s["final_booked"], s["final_canceled"], s["final_occupied"], s["capacity"]) \
        == (203, 394, 179, 215, 226)
    print("контрольные числа сошлись:", ok)
    for h, n, k in [("City Hotel", "2017-07-15", 7), ("Resort Hotel", "2017-03-02", 14),
                    ("City Hotel", "2017-01-10", 1)]:
        df = get_bookings_on_books(h, n, k)
        sm = get_night_summary(h, n, k)
        print(f"{h} {n} за {k} дн.: строк {len(df)}, on_books {sm['on_books']}, "
              f"совпало: {len(df) == sm['on_books']}, колонок {df.shape[1]}")
    print("первые колонки:", list(get_bookings_on_books("City Hotel", "2017-07-15", 7).columns)[:6])
