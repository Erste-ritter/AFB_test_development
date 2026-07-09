import streamlit as st
import requests
import pandas as pd

# Конфигурация страницы Streamlit
st.set_page_config(page_title="Управление СУБД", layout="wide")
st.title("Управление таблицами PostgreSQL")

# Модуль загрузки нового файла в базу данных
st.subheader("1. Загрузка нового файла в БД")
file = st.file_uploader("Выберите файл формата CSV или Excel", type=['csv', 'xls', 'xlsx'])
if file:
    if st.button("Загрузить в базу данных"):
        try:
            resp = requests.post(
                "http://localhost:8000/upload-table",
                files={'file': (file.name, file.getvalue())}
            )
            if resp.status_code == 200:
                st.success("Файл успешно загружен и импортирован в PostgreSQL!")
                st.json(resp.json())
            else:
                st.error(f"Ошибка загрузки: {resp.text}")
        except Exception as e:
            st.error(f"Не удалось отправить файл: {e}")

st.divider()

# Модуль просмотра существующих таблиц
st.subheader("2. Просмотр существующих таблиц")

tables = []
try:
    response = requests.get("http://localhost:8000/tables")
    if response.status_code == 200:
        tables = response.json()
except Exception as e:
    st.error(f"Не удалось получить список таблиц: {e}")

# Если таблицы в БД существуют, показываем виджеты выбора и просмотра
if tables:
    # Выпадающий список с выбором таблицы
    selected_table = st.selectbox("Выберите таблицу для просмотра:", options=tables)

    if selected_table:
        if st.button("Показать данные"):
            try:
                data_response = requests.get(f"http://localhost:8000/table/{selected_table}")
                if data_response.status_code == 200:
                    result = data_response.json()
                    columns = result["columns"]
                    rows = result["data"]
                    total_rows = result["rows"]

                    df_to_show = pd.DataFrame(rows, columns=columns)

                    # Выводим информацию об объеме данных и саму таблицу
                    st.write(f"Отображено строк: **{len(df_to_show)}** из **{total_rows}**")
                    st.dataframe(df_to_show, use_container_width=True)
                else:
                    st.error(f"Не удалось загрузить данные: {data_response.text}")
            except Exception as e:
                st.error(f"Ошибка при запросе данных таблицы: {e}")
else:
    st.info("В базе данных пока нет созданных таблиц.")
