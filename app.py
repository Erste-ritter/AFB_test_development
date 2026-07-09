import io
from fastapi import FastAPI, UploadFile, File, HTTPException
from pathlib import Path
import psycopg2
from psycopg2.extras import execute_values
import pandas as pd

# Параметры базы данных PostgreSQL
DB_PARAMS = {
    "dbname": "afb_db",
    "user": "postgres",
    "password": "postgres",
    "host": "localhost",
    "port": "5444"
}

# Словарь для сопоставления типов данных pandas и PostgreSQL
PG_TYPES = {
    'int': 'BIGINT',
    'float': 'DOUBLE PRECISION',
    'object': 'TEXT',
    'string': 'TEXT',
    'bool': 'BOOLEAN',
    'datetime': 'TIMESTAMP',
    'date': 'DATE'
}

app = FastAPI()

def to_pg_type(pandas_type):
    """
    Функция для приведения типов значения из pandas в postgres
    """

    type_str = str(pandas_type).lower()
    for key, pg_type in PG_TYPES.items():
        if key in type_str:
            return pg_type
    return "TEXT" # Тип данных по умолчанию для неопределенных типов


def clean_name(text: str) -> str:
    """
    Функция для получения названия таблицы из названия файла
    """
    return text.lower().replace(' ', '_').replace('-', '_')


def prepare_data(df):
    """
    Функция для подготовки данных для postgres
    """
    df_clean = df.where(pd.notna(df), None)
    return df_clean.to_numpy().tolist()

# Эндпоинт для загрузки данных в БД
@app.post('/upload-table')
def read_file(file: UploadFile):
    """
    Принимает файл, проверяет на соответствие форматам .csv и .xls/xlsx,
    создает таблицу в БД со схемой, соответствующей файлу, и заполняет её данными.
    """
    file_name = file.filename
    file_path = Path(file_name)

    # Чтение переданного файла в буфер оперативной памяти
    try:
        contents = file.file.read()
        file_buffer = io.BytesIO(contents)

        # Парсинг в зависимости от расширения файла
        if file_path.suffix == '.csv':
            df = pd.read_csv(file_buffer, sep=None, engine='python')
        elif file_path.suffix in ['.xls', '.xlsx']:
            df = pd.read_excel(file_buffer)
        else:
            raise HTTPException(status_code=400, detail="Неподходящее расширение файла")

    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Ошибка чтения файла: {str(e)}")

    # Формируем безопасное название для будущей таблицы БД
    table_name = clean_name(file_path.stem)

    col_types = [] # Массив для хранения пар "имя_колонки ТИП" для CREATE TABLE
    col_names = [] # Массив очищенных имен колонок для INSERT INTO

    # Динамическое определение типов данных колонок
    for col in df.columns:
        clean_col_name = clean_name(str(col))
        pg_type = to_pg_type(df[col].dtype)
        col_types.append(f'"{clean_col_name}" {pg_type}')
        col_names.append(f'"{clean_col_name}"')

    # Подготовка данных
    data_to_insert = prepare_data(df)

    # Формирование SQL запросов
    create_table_query = f"""
    CREATE TABLE IF NOT EXISTS "{table_name}" ( {", ".join(col_types)} );
    """

    insert_query = f"""INSERT INTO "{table_name}" ({', '.join(col_names)}) VALUES %s"""

    conn = None
    cursor = None

    # Запись в базу данных
    try:
        conn = psycopg2.connect(**DB_PARAMS)
        cursor = conn.cursor()

        # Создание таблицы
        cursor.execute(create_table_query)

        # Вставка данных
        execute_values(cursor, insert_query, data_to_insert)
        conn.commit()

        return {
            "message": "Таблица успешно создана и заполнена",
            "table_name": table_name,
            "rows_inserted": len(data_to_insert),
            "columns": [c.strip('"') for c in col_names],
        }

    except psycopg2.Error as e:
        if conn:
            conn.rollback() # Откат транзакции в случае ошибки
        raise HTTPException(status_code=500, detail=f"Ошибка базы данных: {str(e)}")

    # Закрытие соединений
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

# Эндпоинт для получения списка всех таблиц в БД
@app.get("/tables")
async def get_tables():
    """
    Возвращает список имен всех таблиц, которые находятся в публичной схеме (public) БД.
    """
    conn = None
    cursor = None
    try:
        conn = psycopg2.connect(**DB_PARAMS)
        cursor = conn.cursor()

        # Запрос на получение таблиц
        cursor.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public'
            ORDER BY tablename;
            """
        )
        rows = cursor.fetchall()
        tables = [row[0] for row in rows] # Извлекаем строки из кортежей ответа

        return tables

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка получения таблиц: {str(e)}")

    # Закрываем соединения
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

# Эндпоинт получение данных из таблицы, лежащей в БД
@app.get("/table/{table_name}")
async def get_table_data(table_name, limit: int = 100):
    """
    Возвращает данные выбранной таблицы с возможностью ограничения количества выводимых строк.
    """
    conn = None
    cursor = None
    try:
        conn = psycopg2.connect(**DB_PARAMS)
        cursor = conn.cursor()

        # Проверка существования запрашиваемой таблицы в БД
        cursor.execute("""
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_schema = 'public' 
                AND table_name = %s
            );
        """, (table_name,))

        if not cursor.fetchone()[0]:
            raise HTTPException(status_code=404, detail=f"Таблица '{table_name}' не найдена")

        # Извлечение строк таблицы с лимитом
        cursor.execute(f'SELECT * FROM "{table_name}" LIMIT {limit}')
        rows = cursor.fetchall()

        # Получение названий колонок в правильном порядке
        cursor.execute(f"""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_schema = 'public' 
            AND table_name = %s
            ORDER BY ordinal_position;
        """, (table_name,))
        columns = [row[0] for row in cursor.fetchall()]

        # Получение общего объема записей в таблице
        cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        total_rows = cursor.fetchone()[0]

        # Возвращаем данные
        return {
            "columns": columns,
            "data": rows,
            "rows": total_rows
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка чтения данных таблицы: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()