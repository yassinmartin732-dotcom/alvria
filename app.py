import os
import re
import sqlite3
from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf
from google import genai

# ==========================================
# 1. CONFIGURACIÓN DE PÁGINA
# ==========================================
favicon_path = "favicon.png"
page_icon = favicon_path if os.path.exists(favicon_path) else "⚡"

st.set_page_config(
    page_title="Alvria - Asistente Financiero",
    page_icon=page_icon,
    layout="wide",
    initial_sidebar_state="auto",
)

# ==========================================
# 2. ESTILOS VISUALES (CSS)
# ==========================================
st.markdown(
    """
    <style>
    .stApp {
        background-color: #0e1117;
        color: #e3e3e3;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    [data-testid="stSidebar"] {
        background-color: #161b22;
        border-right: 1px solid #30363d;
    }
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}

    [data-testid="stSidebar"] [data-testid="stImage"] {
        background: transparent !important;
        border: none !important;
        padding: 5px 0px !important;
    }
    [data-testid="stSidebar"] [data-testid="stImage"] img {
        background: transparent !important;
        box-shadow: none !important;
    }

    [data-testid="stMetric"] {
        background-color: #161b22;
        border: 1px solid #30363d;
        padding: 10px 14px;
        border-radius: 12px;
    }
    [data-testid="stMetricValue"] {
        font-size: 1.3rem !important;
        font-weight: 600 !important;
        color: #2f81f7 !important;
    }
    [data-testid="stMetricLabel"] {
        font-size: 0.75rem !important;
        color: #8b949e !important;
    }

    .mobile-kpi-row {
        display: none;
    }

    @media (max-width: 768px) {
        .block-container {
            padding-top: 0.4rem !important;
            padding-bottom: 1rem !important;
        }
        #desktop-kpis, div[data-testid="stHorizontalBlock"]:has(div[data-testid="stMetric"]) {
            display: none !important;
        }
        .mobile-kpi-row {
            display: flex !important;
            justify-content: space-around;
            align-items: center;
            background-color: #161b22;
            border: 1px solid #30363d;
            padding: 8px 6px;
            border-radius: 12px;
            margin-bottom: 10px;
            font-size: 0.8rem;
            color: #8b949e;
        }
        .mobile-kpi-row span {
            color: #2f81f7;
            font-weight: 600;
        }
    }

    .stTabs [data-baseweb="tab-list"] {
        gap: 4px;
        background-color: #161b22;
        padding: 3px;
        border-radius: 8px;
        border: 1px solid #30363d;
        justify-content: center;
        margin-bottom: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: transparent;
        border-radius: 6px;
        padding: 4px 10px;
        color: #8b949e;
        font-weight: 500;
        border: none;
        font-size: 0.85rem;
    }
    .stTabs [aria-selected="true"] {
        background-color: #2f81f7 !important;
        color: #ffffff !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==========================================
# 3. BASE DE DATOS Y APIs
# ==========================================
DB_PATH = "portafolio.db"


def get_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS transacciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT,
            ticker TEXT,
            categoria TEXT,
            tipo TEXT,
            cantidad REAL,
            precio REAL,
            total REAL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS conversaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT,
            fecha TEXT
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS mensajes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversacion_id INTEGER,
            role TEXT,
            content TEXT,
            FOREIGN KEY (conversacion_id) REFERENCES conversaciones (id)
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS watchlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT UNIQUE
        )
        """
    )
    conn.commit()
    conn.close()


init_db()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or "AQ.Ab8RN6L9BPs7guukpVSuGag9z9nf5rZcM9rj1vzOwpR0a9wW7Q"
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY") or "db9hg7hr01qjv8c5dqfgdb9hg7hr01qjv8c5dqg0"
FRED_API_KEY = os.environ.get("FRED_API_KEY") or "9d6a4faa5b8d2d16f0213659397123b8"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash"


@st.cache_data(ttl=3600)
def obtener_datos_fred_cached(series_id: str) -> str:
    try:
        url = (
            f"https://api.stlouisfed.org/fred/series/observations"
            f"?series_id={series_id}&api_key={FRED_API_KEY}&file_type=json&sort_order=desc&limit=1"
        )
        res = requests.get(url, timeout=5)
        if res.status_code == 200:
            obs = res.json().get("observations", [])
            if obs:
                return obs[0].get("value", "N/A")
        return "N/A"
    except Exception:
        return "N/A"


@st.cache_data(ttl=1800)
def obtener_noticias_finnhub_cached(ticker: str) -> list:
    try:
        hasta_fecha = datetime.now().strftime("%Y-%m-%d")
        desde_fecha = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
        url = (
            f"https://finnhub.io/api/v1/company-news"
            f"?symbol={ticker}&from={desde_fecha}&to={hasta_fecha}&token={FINNHUB_API_KEY}"
        )
        res = requests.get(url, timeout=5)
        if res.status_code == 200:
            return res.json()[:3]
        return []
    except Exception:
        return []


@st.cache_data(ttl=300)
def obtener_precio_actual_cached(ticker: str) -> float | None:
    try:
        t = yf.Ticker(ticker)
        hist = t.history(period="5d")
        if not hist.empty and "Close" in hist:
            return float(hist["Close"].dropna().iloc[-1])
        return None
    except Exception:
        return None


def calcular_posiciones_portafolio(df_trans: pd.DataFrame) -> pd.DataFrame:
    if df_trans.empty:
        return pd.DataFrame()

    filas = []
    for ticker, grupo in df_trans.groupby("ticker"):
        compras = grupo[grupo["tipo"] == "COMPRA"]
        ventas = grupo[grupo["tipo"] == "VENTA"]

        cant_comprada = compras["cantidad"].sum() if not compras.empty else 0.0
        costo_comprado = compras["total"].sum() if not compras.empty else 0.0
        cant_vendida = ventas["cantidad"].sum() if not ventas.empty else 0.0
        ingreso_vendido = ventas["total"].sum() if not ventas.empty else 0.0

        cantidad_neta = cant_comprada - cant_vendida
        if cantidad_neta <= 1e-9:
            continue

        costo_promedio = (costo_comprado / cant_comprada) if cant_comprada > 0 else 0.0
        costo_base_actual = costo_promedio * cantidad_neta
        precio_actual = obtener_precio_actual_cached(ticker)

        if precio_actual is not None:
            valor_actual = precio_actual * cantidad_neta
            pnl_usd = valor_actual - costo_base_actual
            pnl_pct = ((pnl_usd / costo_base_actual) * 100) if costo_base_actual > 0 else 0.0
        else:
            valor_actual = costo_base_actual
            pnl_usd = 0.0
            pnl_pct = 0.0

        categoria_principal = grupo["categoria"].mode().iloc[0] if not grupo["categoria"].mode().empty else "Otros"

        filas.append(
            {
                "Ticker": ticker,
                "Categoría": categoria_principal,
                "Cantidad": round(cantidad_neta, 6),
                "Costo Prom. ($)": round(costo_promedio, 2),
                "Precio Actual ($)": round(precio_actual, 2) if precio_actual is not None else None,
                "Costo Base ($)": round(costo_base_actual, 2),
                "Valor Actual ($)": round(valor_actual, 2),
                "P&L ($)": round(pnl_usd, 2),
                "P&L (%)": round(pnl_pct, 2),
                "Realizado Venta ($)": round(ingreso_vendido, 2),
            }
        )

    if not filas:
        return pd.DataFrame()

    df_pos = pd.DataFrame(filas)
    return df_pos.sort_values(by="Valor Actual ($)", ascending=False).reset_index(drop=True)


def corregir_ticker_inteligente(texto_entrada: str) -> str:
    if not texto_entrada or not texto_entrada.strip():
        return ""
    texto_limpio = texto_entrada.strip().upper()
    mapa_comun = {
        "GOOGLLE": "GOOGL",
        "GOOGLE": "GOOGL",
        "NVIDIA": "NVDA",
        "NVIDIAM": "NVDA",
        "APPLE": "AAPL",
        "APLE": "AAPL",
        "TESLA": "TSLA",
        "AMAZON": "AMZN",
        "MICROSOFT": "MSFT",
        "BITCOIN": "BTC-USD",
        "BITCOING": "BTC-USD",
        "ETHEREUM": "ETH-USD",
    }
    if texto_limpio in mapa_comun:
        return mapa_comun[texto_limpio]
    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        prompt_corr = (
            f"El usuario escribió '{texto_entrada}'. Devuelve ÚNICAMENTE el ticker oficial de bolsa "
            f"correspondiente (ej: GOOGL, NVDA, AAPL, BTC-USD). No expliques nada, solo el ticker en mayúsculas."
        )
        res = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt_corr,
        )
        ticker_sugerido = re.sub(r"[^A-Z0-9\-\.]", "", (res.text or "").strip().upper())
        if ticker_sugerido:
            t_check = yf.Ticker(ticker_sugerido)
            if not t_check.history(period="1d").empty:
                return ticker_sugerido
    except Exception:
        pass
    return texto_limpio


# ==========================================
# 4. BARRA LATERAL
# ==========================================
logo_completo_path = "logo_completo.png"
if os.path.exists(logo_completo_path):
    st.sidebar.image(logo_completo_path, width="stretch")
else:
    st.sidebar.markdown("### ⚡ Alvria")

if st.sidebar.button("➕ New chat", width="stretch"):
    conn = get_conn()
    cursor = conn.cursor()
    fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        "INSERT INTO conversaciones (titulo, fecha) VALUES (?, ?)",
        ("Nueva Conversación", fecha_actual),
    )
    conn.commit()
    nuevo_id = cursor.lastrowid
    conn.close()
    st.session_state.chat_activo = nuevo_id
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.subheader("💬 Recent chats")

conn = get_conn()
cursor = conn.cursor()
cursor.execute("SELECT id, titulo, fecha FROM conversaciones ORDER BY id DESC")
lista_chats = cursor.fetchall()
conn.close()

bienvenida_amigable = (
    "✨ **Where should we start?**\n\n"
    "Hola, soy **Alvria**. Estoy lista para ayudarte con tus inversiones, estructurar metas financieras o resolver tus dudas de forma clara."
)

if not lista_chats:
    conn = get_conn()
    cursor = conn.cursor()
    fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        "INSERT INTO conversaciones (titulo, fecha) VALUES (?, ?)",
        ("Chat Principal", fecha_actual),
    )
    conn.commit()
    chat_inicial_id = cursor.lastrowid
    cursor.execute(
        "INSERT INTO mensajes (conversacion_id, role, content) VALUES (?, ?, ?)",
        (chat_inicial_id, "assistant", bienvenida_amigable),
    )
    conn.commit()
    conn.close()

    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT id, titulo, fecha FROM conversaciones ORDER BY id DESC")
    lista_chats = cursor.fetchall()
    conn.close()

if "chat_activo" not in st.session_state:
    st.session_state.chat_activo = lista_chats[0][0]

opciones_chats = {f"{chat[1]} (#{chat[0]})": chat[0] for chat in lista_chats}
ids_ordenados = list(opciones_chats.values())
nombres_ordenados = list(opciones_chats.keys())
idx_actual = ids_ordenados.index(st.session_state.chat_activo) if st.session_state.chat_activo in ids_ordenados else 0

chat_seleccionado_nombre = st.sidebar.selectbox(
    "Seleccionar conversación:",
    options=nombres_ordenados,
    index=idx_actual,
    label_visibility="collapsed",
)
st.session_state.chat_activo = opciones_chats[chat_seleccionado_nombre]

st.sidebar.markdown("---")
st.sidebar.subheader("⚙️ Configuración & Datos")
capital_input_str = st.sidebar.text_input("Capital Total ($ USD)", "0")
perfil_input = st.sidebar.selectbox("Perfil de Riesgo", ["Conservador", "Moderado", "Agresivo"])

try:
    capital_inicial = float(capital_input_str.replace(",", ""))
except ValueError:
    capital_inicial = 0.0

fed_rate = obtener_datos_fred_cached("FEDFUNDS")
treasury_10y = obtener_datos_fred_cached("GS10")
st.sidebar.caption(f"🌐 Tasa FED: {fed_rate}% | Bono 10Y: {treasury_10y}%")

# ==========================================
# 5. ÁREA PRINCIPAL Y KPIs
# ==========================================
conn = get_conn()
df_kpi = pd.read_sql_query("SELECT * FROM transacciones", conn)
conn.close()

total_inversion_calculado = 0.0
if not df_kpi.empty:
    total_inversion_calculado = df_kpi.apply(
        lambda row: row["total"] if row["tipo"] == "COMPRA" else -row["total"], axis=1
    ).sum()

efectivo_disponible = capital_inicial - total_inversion_calculado

# Recuadro horizontal único (celular)
st.markdown(
    f"""
    <div class="mobile-kpi-row">
        <div>Capital: <span>${capital_inicial:,.2f}</span></div>
        <div>Libre: <span>${efectivo_disponible:,.2f}</span></div>
        <div>Activos: <span>${total_inversion_calculado:,.2f}</span></div>
    </div>
    """,
    unsafe_allow_html=True,
)

# Tarjetas completas (PC)
st.markdown('<div id="desktop-kpis">', unsafe_allow_html=True)
col_kpi1, col_kpi2, col_kpi3 = st.columns(3)
with col_kpi1:
    st.metric(label="💰 Capital", value=f"${capital_inicial:,.2f}")
with col_kpi2:
    st.metric(label="💵 Libre", value=f"${efectivo_disponible:,.2f}")
with col_kpi3:
    st.metric(label="📊 Activos", value=f"${total_inversion_calculado:,.2f}")
st.markdown("</div>", unsafe_allow_html=True)

# ==========================================
# 6. PESTAÑAS DE NAVEGACIÓN
# ==========================================
tab_chat, tab_cartera, tab_mercado = st.tabs(["💬 Chat", "📊 Portafolio", "📈 Mercado"])

# --- 1. CHAT ---
with tab_chat:
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT role, content FROM mensajes WHERE conversacion_id = ? ORDER BY id ASC",
        (st.session_state.chat_activo,),
    )
    mensajes_db = cursor.fetchall()
    conn.close()

    for role, content in mensajes_db:
        with st.chat_message(role):
            st.markdown(content)

    user_prompt = st.chat_input("Type @ or ask Alvria anything...")
    if user_prompt:
        conn = get_conn()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO mensajes (conversacion_id, role, content) VALUES (?, ?, ?)",
            (st.session_state.chat_activo, "user", user_prompt),
        )
        cursor.execute(
            "SELECT titulo FROM conversaciones WHERE id = ?",
            (st.session_state.chat_activo,),
        )
        fila_titulo = cursor.fetchone()
        if fila_titulo and fila_titulo[0] == "Nueva Conversación":
            nuevo_titulo = user_prompt[:22] + "..." if len(user_prompt) > 22 else user_prompt
            cursor.execute(
                "UPDATE conversaciones SET titulo = ? WHERE id = ?",
                (nuevo_titulo, st.session_state.chat_activo),
            )
        conn.commit()
        conn.close()

        with st.chat_message("user"):
            st.markdown(user_prompt)

        with st.chat_message("assistant"):
            with st.spinner("Analizando..."):
                try:
                    client = genai.Client(api_key=GEMINI_API_KEY)
                    resumen_transacciones = (
                        df_kpi.to_string(index=False) if not df_kpi.empty else "Sin transacciones."
                    )
                    system_instruction = (
                        "Te llamas Alvria. Eres una IA financiera con motor cuantitativo avanzado, "
                        "pero con una interfaz humana, natural y amigable.\n\n"
                        "REGLAS INTELIGENTES DE COMPORTAMIENTO:\n"
                        "1. ADAPTACIÓN DE TONO Y TOLERANCIA A ERRATAS: Entiende la intención del usuario "
                        "aunque escriba nombres con faltas de ortografía (ej: 'googlle', 'nvidiam').\n"
                        "2. PLANIFICACIÓN DE METAS: Si menciona una meta (viaje, auto, ahorro), calcula montos "
                        "mensuales y activos sugeridos.\n"
                        "3. EVALUACIÓN DE RIESGO: Si pregunta sobre el riesgo de su dinero, usa un diagnóstico "
                        "visual con semáforo (🟢 RIESGO BAJO, 🟡 RIESGO MODERADO, 🔴 RIESGO ALTO).\n"
                        "4. MODO DIDÁCTICO: Si pide explicaciones sencillas, usa peras y manzanas sin lenguaje técnico.\n\n"
                        f"Datos del usuario: Capital Total: ${capital_inicial:,.2f} USD, "
                        f"Efectivo Libre: ${efectivo_disponible:,.2f} USD, Perfil: {perfil_input}.\n"
                        f"Datos Macroeconómicos: Tasa FED: {fed_rate}%, Bono 10Y: {treasury_10y}%.\n"
                        f"Movimientos del usuario:\n{resumen_transacciones}"
                    )
                    response = client.models.generate_content(
                        model=GEMINI_MODEL,
                        contents=user_prompt,
                        config={"system_instruction": system_instruction},
                    )
                    ai_response = response.text or "No se recibió respuesta del modelo."
                    st.markdown(ai_response)

                    conn = get_conn()
                    cursor = conn.cursor()
                    cursor.execute(
                        "INSERT INTO mensajes (conversacion_id, role, content) VALUES (?, ?, ?)",
                        (st.session_state.chat_activo, "assistant", ai_response),
                    )
                    conn.commit()
                    conn.close()
                except Exception as e:
                    st.error(f"Error: {e}")

# --- 2. PORTAFOLIO ---
with tab_cartera:
    st.subheader("📊 Gestión de Portafolio")

    with st.form("form_transaccion"):
        col_f1, col_f2 = st.columns(2)
        with col_f1:
            t_ticker_input = st.text_input("Ticker", value="", placeholder="Ej: AAPL, NVDA")
            t_categoria = st.selectbox(
                "Categoría", ["Tecnología", "Criptomonedas", "ETFs / Índices", "Otros"]
            )
        with col_f2:
            t_tipo = st.selectbox("Operación", ["COMPRA", "VENTA"])
            t_cantidad = st.number_input("Cantidad", min_value=0.01, value=1.0)
        t_precio = st.number_input("Precio por unidad ($ USD)", min_value=0.01, value=100.0)
        submitted = st.form_submit_button("➕ Registrar Inversión")

        if submitted:
            if not t_ticker_input.strip():
                st.warning("Ingresa un símbolo.")
            else:
                t_ticker = corregir_ticker_inteligente(t_ticker_input)
                total_operacion = t_cantidad * t_precio
                fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn = get_conn()
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO transacciones (fecha, ticker, categoria, tipo, cantidad, precio, total)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fecha_actual,
                        t_ticker,
                        t_categoria,
                        t_tipo,
                        t_cantidad,
                        t_precio,
                        total_operacion,
                    ),
                )
                conn.commit()
                conn.close()
                obtener_precio_actual_cached.clear()
                st.success(f"¡Registrado {t_ticker} con éxito!")
                st.rerun()

    conn = get_conn()
    df_transacciones = pd.read_sql_query("SELECT * FROM transacciones ORDER BY id DESC", conn)
    conn.close()

    if not df_transacciones.empty:
        with st.spinner("Actualizando cotizaciones en vivo..."):
            df_posiciones = calcular_posiciones_portafolio(df_transacciones)

        if not df_posiciones.empty:
            valor_mercado_total = df_posiciones["Valor Actual ($)"].sum()
            costo_base_total = df_posiciones["Costo Base ($)"].sum()
            pnl_total_usd = valor_mercado_total - costo_base_total
            pnl_total_pct = ((pnl_total_usd / costo_base_total) * 100) if costo_base_total > 0 else 0.0

            st.markdown("### 📌 Rendimiento en Tiempo Real")
            c1, c2, c3 = st.columns(3)
            c1.metric("Valor de Mercado", f"${valor_mercado_total:,.2f}")
            c2.metric("Costo Base", f"${costo_base_total:,.2f}")
            c3.metric(
                "Ganancia / Pérdida no realizada",
                f"${pnl_total_usd:,.2f}",
                delta=f"{pnl_total_pct:+.2f}%",
            )

            st.dataframe(df_posiciones, width="stretch", hide_index=True)

            # Gráfica de distribución por activo (+ efectivo libre si es positivo)
            labels_pie = df_posiciones["Ticker"].tolist()
            values_pie = df_posiciones["Valor Actual ($)"].tolist()
            if efectivo_disponible > 0:
                labels_pie.append("EFECTIVO LIBRE")
                values_pie.append(round(efectivo_disponible, 2))

            fig_pie = go.Figure(
                data=[
                    go.Pie(
                        labels=labels_pie,
                        values=values_pie,
                        hole=0.45,
                        textinfo="label+percent",
                    )
                ]
            )
            fig_pie.update_layout(
                title="Distribución del Portafolio",
                template="plotly_dark",
                height=340,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            st.plotly_chart(fig_pie, width="stretch")

        st.markdown("### Historial de Movimientos")
        st.dataframe(df_transacciones, width="stretch", hide_index=True)

        with st.expander("🗑️ Eliminar un movimiento"):
            opciones_borrar = {
                f"#{row['id']} | {row['fecha']} | {row['tipo']} {row['cantidad']} {row['ticker']} (${row['total']:,.2f})": int(
                    row["id"]
                )
                for _, row in df_transacciones.iterrows()
            }
            seleccion_borrar = st.selectbox(
                "Selecciona el movimiento a eliminar:",
                options=list(opciones_borrar.keys()),
            )
            if st.button("Eliminar movimiento seleccionado"):
                id_borrar = opciones_borrar[seleccion_borrar]
                conn = get_conn()
                cursor = conn.cursor()
                cursor.execute("DELETE FROM transacciones WHERE id = ?", (id_borrar,))
                conn.commit()
                conn.close()
                obtener_precio_actual_cached.clear()
                st.success(f"Movimiento #{id_borrar} eliminado.")
                st.rerun()

# --- 3. MERCADO ---
with tab_mercado:
    st.subheader("📈 Análisis de Mercado")
    ticker_input_plot = st.text_input(
        "Buscar Ticker", value="", placeholder="Escribe un activo (ej. nvda, tesla)"
    )
    if st.button("🔍 Consultar Activo"):
        if not ticker_input_plot.strip():
            st.warning("Escribe un símbolo válido.")
        else:
            try:
                with st.spinner("Buscando datos..."):
                    ticker_plot = corregir_ticker_inteligente(ticker_input_plot)
                    df_ticker = yf.Ticker(ticker_plot).history(period="3mo")
                    if not df_ticker.empty:
                        fig = go.Figure()
                        fig.add_trace(
                            go.Scatter(
                                x=df_ticker.index,
                                y=df_ticker["Close"],
                                line=dict(color="#2f81f7", width=2),
                                name=ticker_plot,
                            )
                        )
                        fig.update_layout(
                            template="plotly_dark",
                            height=400,
                            margin=dict(l=10, r=10, t=10, b=10),
                        )
                        st.plotly_chart(fig, width="stretch")
                    else:
                        st.warning("No se encontraron datos.")

                    noticias = obtener_noticias_finnhub_cached(ticker_plot)
                    if noticias:
                        st.markdown("### 📰 Noticias Recientes")
                        for n in noticias:
                            st.markdown(f"• [{n.get('headline')}]({n.get('url')})")
            except Exception as e:
                st.error(f"Error: {e}")
