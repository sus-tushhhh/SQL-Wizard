import re
import sqlite3
import tempfile
import base64
import pandas as pd
import streamlit as st
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain.agents import create_agent

# Configuration =============================================================================================
st.set_page_config(page_title="SQL Wizard", page_icon="🔮", layout="wide", initial_sidebar_state="expanded")
st.title("🔮 SQL Wizard &nbsp;|&nbsp; :rainbow[AI Query Generator]", text_alignment="center")
st.write("")


# def set_bg_from_local(image_file):
#     with open(image_file, "rb") as f:
#         encoded_string = base64.b64encode(f.read()).decode()

#     st.markdown(
#         f"""
#         <style>
#         .stApp {{
#             background-image: linear-gradient(rgba(0, 0, 0, 0.85), rgba(0, 0, 0, 0.85)), url("data:image/png;base64,{encoded_string}");
#             background-size: cover;
#             background-position: center;
#             background-repeat: no-repeat;
#             background-attachment: fixed;
#         }}
#         </style>
#         """,
#         unsafe_allow_html=True
#     )


# set_bg_from_local("assets/harry_bg.webp")


# def set_sidebar_background(image_path):
#     with open(image_path, "rb") as image_file:
#         encoded_string = base64.b64encode(image_file.read()).decode()

#     st.markdown(
#         f"""
#         <style>
#         [data-testid="stSidebar"] {{
#             background-image: url("data:image/png;base64,{encoded_string}");
#             background-size: cover;
#             background-position: center;
#             background-repeat: no-repeat;
#         }}
#         </style>
#         """,
#         unsafe_allow_html=True
#     )


# set_sidebar_background("assets/bg.avif")


with st.sidebar:
    st.markdown("<h1 style='text-align: center; color: orange;'>⚙️Configuration</h1>", unsafe_allow_html=True)

    with st.container(border=True):
        st.subheader(":blue[Model : ]")
        default_api_key = ""
        try:
            default_api_key = st.secrets.api_key.GOOGLE_API_KEY
        except Exception:
            pass

        GOOGLE_API_KEY = st.text_input(
            label=":green[Enter Google API Key : ]",
            type='password'
        ) or default_api_key

        model_name = st.selectbox(
            label=":green[Select Model Name : ]",
            options=['gemini-3.5-flash-lite', 'gemini-3.5-flash', 'gemini-3.1-flash-lite'],
            index=0
        )

    def clear_cache():
        st.cache_resource.clear()
        st.cache_data.clear()

    with st.container(border=True):
        st.subheader(":blue[Database : ]")
        uploaded_file = st.file_uploader(
            label=":green[Upload database : ]",
            type=["db", "sqlite", "sqlite3"],
            on_change=clear_cache
        )

        @st.cache_resource
        def get_conn() -> tuple[sqlite3.Connection, str]:
            if uploaded_file is not None:
                buf = uploaded_file.getbuffer()
            else:
                with open("assets/sample.db", "rb") as f:
                    buf = f.read()

            with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp_file:
                tmp_file.write(buf)
                temp_path = tmp_file.name

            conn = sqlite3.connect(temp_path, check_same_thread=False)
            return conn, temp_path

        conn, temp_path = get_conn()
        st.session_state.temp_path = temp_path
        cursor = conn.cursor()

        if cursor:
            table_names = pd.read_sql_query("SELECT name FROM sqlite_schema WHERE type='table';", conn)
            selected_table = st.selectbox(
                label=":green[Select Table : ]",
                options=["{table_name} as placeholder"] + table_names['name'].to_list(),
                index=0
            )

    with st.container(border=True):
        st.subheader(":red[Critical : ]")
        auto_commit_toggle = st.toggle(label=":red[Auto Commit Changes]")


table_preview_placeholder = None
if selected_table != "{table_name} as placeholder":
    with st.container(border=True):
        header, download = st.columns([8, 2], vertical_alignment="bottom")
        with header:
            st.subheader(":violet[📋 Table Preview (top 5 records) : ]")
        with download:
            with open(st.session_state.temp_path, 'rb') as f:
                st.download_button(
                    "Download Database",
                    data=f.read(),
                    file_name=uploaded_file.name if uploaded_file else 'sample.db',
                    mime="application/octet-stream",
                    use_container_width=True,
                    icon=":material/download:"
                )

        table_preview_placeholder = st.empty()
        table_preview_placeholder.dataframe(
            data=pd.read_sql_query(f"SELECT * FROM `{selected_table}` LIMIT 5;", conn),
            hide_index=True
        )


# BackEnd ===================================================================================================
gemini = ChatGoogleGenerativeAI(
    model=model_name,
    google_api_key=GOOGLE_API_KEY
)

agent = create_agent(
    model=gemini
)


def update_table(query: str):
    if table_preview_placeholder is None:
        return

    clean_query = query.strip()
    if clean_query.upper().startswith('SELECT') and "limit" not in clean_query.lower():
        clean_query = clean_query.rstrip(';') + " LIMIT 5;"

    table_preview_placeholder.dataframe(
        data=pd.read_sql_query(clean_query, conn),
        hide_index=True
    )


def rollback_sql():
    conn.rollback()
    if selected_table != "{table_name} as placeholder":
        update_table(f"SELECT * FROM `{selected_table}`;")


def commit_sql():
    conn.commit()


def execute_sql(sql_query: str):
    try:
        cursor.execute(sql_query)
        if auto_commit_toggle:
            commit_sql()

        rows = cursor.fetchall()
        if selected_table != "{table_name} as placeholder":
            if rows:
                update_table(sql_query)
            else:
                update_table(f"SELECT * FROM `{selected_table}`;")

        return [True, "Successfully executed query"]

    except Exception as e:
        rollback_sql()
        return [False, "Changes were rolled back", sql_query, e]


@st.cache_data
def query_generator(query: str, table: str, _agent=agent) -> list[str]:
    prompt = f"""
        You are a Natural Language to SQL query generator agent
        create your answer in Three parts 
        first generate SQL command based on user query
        second you have to explain the query to the user
        third provide a tip for the user to enhace, optimize the query
        don't write headings of parts and don't write ```sql
        use `` to escape column names for only reserved keywords not for other column names
        always use semicolons where ever needed and highlight words in explanationa and tip using ``

        don't answer anything other than SQL queries if user says anything out of context just say
        "I can only generate SQL Queries based on the selected table"

        User query = {query}, table = {table}
    """

    if table != "{table_name} as placeholder":
        prompt += "\nSample Records : " + pd.read_sql_query(f"SELECT * FROM `{table}` LIMIT 5;", conn).to_string()
        prompt += "\nTable columns : " + pd.read_sql_query(f"PRAGMA table_info(`{table}`);", conn).to_string()

    response = _agent.invoke({'messages': [{'role': 'user', 'content': prompt}]})
    raw_content = response['messages'][-1].content

    if isinstance(raw_content, list):
        answer = "".join(
            block.get('text', '') if isinstance(block, dict) else str(block)
            for block in raw_content
        ).strip()
    else:
        answer = str(raw_content).strip()

    if answer.startswith("I can only generate SQL Queries"):
        return [answer]

    parts = [p.strip() for p in re.split(r'\n{2,}', answer, maxsplit=2) if p.strip()]
    if len(parts) == 3:
        return parts
    elif len(parts) == 2:
        return [parts[0], parts[1], "No optimization tip provided."]
    else:
        return [answer]


# FrontEnd ==================================================================================================
if "last_prompt" not in st.session_state:
    st.session_state.last_prompt = None
if "last_response" not in st.session_state:
    st.session_state.last_response = None

prompt_input = st.chat_input(placeholder="Example : Increment 10% salary for all employees")

if prompt_input is not None:
    if len(prompt_input.strip()) < 5:
        st.session_state.last_prompt = prompt_input
        st.session_state.last_response = ["Query must be longer than 5 letters."]
    elif not GOOGLE_API_KEY:
        st.session_state.last_prompt = prompt_input
        st.session_state.last_response = ["Please enter a Google API Key in the sidebar."]
    else:
        st.session_state.last_prompt = prompt_input
        with st.spinner("Generating ..."):
            st.session_state.last_response = query_generator(query=prompt_input, table=selected_table)

sql_query = None

if not st.session_state.last_prompt:
    with st.chat_message("user", avatar="🔮"):
        st.info("Please enter a query.")
else:
    with st.chat_message("user", avatar="🧙"):
            st.write(st.session_state.last_prompt)

    response = st.session_state.last_response
    if response:
        with st.chat_message("user", avatar="🔮"):
            if len(response) >= 3:
                sql_query, explaination_text, tip = response[0], response[1], response[2]

                with st.container(border=True):
                    st.subheader(":violet[✨ AI Generated Query : ]")
                    st.code(sql_query, language='sql')

                explaination_section, tip_section = st.columns(2)
                with explaination_section:
                    with st.container(border=True, height="stretch"):
                        st.subheader(":violet[📖 Explanation : ]")
                        st.write(explaination_text)

                with tip_section:
                    with st.container(border=True, height="stretch"):
                        st.subheader(":violet[💡 Pro Tip : ]")
                        st.write(tip)
            else:
                st.warning(response[0])


if selected_table != "{table_name} as placeholder":
    if not auto_commit_toggle:
        left, middle, right = st.columns(3)
        with right:
            commit_button = st.button("Commit Changes", type='primary', use_container_width=True)
            if commit_button:
                commit_sql()
                st.success("Changes committed.")
    else:
        left, middle = st.columns(2)

    with left:
        execute_button = st.button("Execute Query", type='secondary', use_container_width=True, disabled=not bool(sql_query))
        if execute_button and sql_query:
            status = execute_sql(sql_query)
            if status[0]:
                st.success(status[1])
            else:
                st.error(f"{status[1]}: {status[3]}")

    with middle:
        rollback_button = st.button("Rollback", type='secondary', use_container_width=True, disabled=auto_commit_toggle)
        if rollback_button:
            rollback_sql()
            st.info("Changes rolled back.")