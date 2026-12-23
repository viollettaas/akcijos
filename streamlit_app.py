"""Akcijų prekybos dashboardas. Paleidimas: streamlit run streamlit_app.py"""
from __future__ import annotations

import datetime as dt
import time
from html import escape

import pandas as pd
import streamlit as st

from akcijos_lib import charts, data
from akcijos_lib.signals import add_indicators, compute_signals

st.set_page_config(page_title="Akcijų prekybos dashboardas", page_icon="📈", layout="wide")
st.markdown("""<style>
.pick{border:1px solid #2b3a5c;border-top:3px solid #5b8cff;border-radius:10px;padding:14px;background:#161d2b;margin-bottom:12px}
.pick .m{color:#8b9ab0;font-size:.8rem}.pick .t{font-size:1.8rem;font-weight:600;line-height:1.2}
.pick dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:8px 0 0;font-size:.82rem}
.pick dt{color:#8b9ab0;font-weight:400}.pick dd{margin:0;text-align:right}
</style>""", unsafe_allow_html=True)


@st.cache_data(ttl=1800, show_spinner="Kraunamos naujausios kainos…")
def get_prices(tickers: tuple[str, ...]) -> tuple[pd.DataFrame, dt.datetime]:
    return data.fetch_prices(list(tickers)), dt.datetime.now(data.VILNIUS)


@st.cache_data(show_spinner=False)
def get_signals(prices: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    return compute_signals(prices, universe)


@st.cache_data(ttl=900, show_spinner="Kraunamos naujienos…")
def get_news(query: str) -> list[dict]:
    return data.fetch_news(query)


# Nemokamas Alpha Vantage raktas: 25 užklausos per dieną, 1 per sekundę. Todėl atsakymai laikomi 12 val.
# Raktas į funkcijas neperduodamas kaip argumentas, kad nepatektų į podėlį.
@st.cache_data(ttl=43200, show_spinner="Kraunami rinkos judėjimai…")
def get_movers() -> pd.DataFrame:
    return data.fetch_movers(api_key())


@st.cache_data(ttl=43200, show_spinner="Kraunami Kongreso narių sandoriai…")
def get_congress(symbol: str) -> pd.DataFrame:
    return data.fetch_congress(symbol, api_key())


@st.cache_data(ttl=43200, show_spinner="Kraunami vadovų sandoriai…")
def get_insiders(symbol: str) -> pd.DataFrame:
    time.sleep(1.2)
    return data.fetch_insiders(symbol, api_key())


def api_key() -> str:
    try:
        return st.secrets.get("ALPHAVANTAGE_API_KEY", "")
    except FileNotFoundError:
        return ""


def need_key() -> None:
    st.info("Šiai daliai reikia nemokamo Alpha Vantage rakto. Streamlit Cloud atidarykite App settings → Secrets ir įrašykite "
            '`ALPHAVANTAGE_API_KEY = "jūsų raktas"`.')


universe = data.load_universe()
try:
    prices, loaded_at = get_prices(tuple(universe.ticker))
except data.DataError:
    prices, loaded_at = data.load_price_snapshot(), None
signals = get_signals(prices, universe)
top, low = signals.iloc[0], signals.iloc[-1]
last_date = signals.date.max()
names = dict(zip(universe.ticker, universe.name))
label = lambda t: f"{t} – {names[t]}"

head, button = st.columns([5, 1], vertical_alignment="center")
head.title("Akcijų prekybos dashboardas")
if button.button("Atnaujinti kainas", width="stretch"):
    get_prices.clear()
    st.rerun()
st.markdown(f"Paskutinė prekybos diena: **{last_date}**. Aukščiausią balą turi **{top.ticker}** ({top.score:.2f}), "
            f"žemiausią **{low.ticker}** ({low.score:.2f})." + (f" Kainos įkeltos {loaded_at:%H:%M} Vilniaus laiku." if loaded_at else ""))
if loaded_at is None:
    st.error(f"Yahoo Finance dabar neatsako, todėl rodomos senesnės, kartu su programa išsaugotos {last_date} kainos. "
             "Pabandykite vėliau mygtuku „Atnaujinti kainas“.")
st.warning("**Tai ne finansinė rekomendacija.** Pasiūlymai apskaičiuoti mechaniškai pagal techninius signalus ir yra tik informacija.")

st.subheader("Patraukliausios akcijos šiandien")
for col, r in zip(st.columns(5), signals.head(5).itertuples()):
    tint = lambda v: charts.UP if v > 0 else charts.DOWN
    facts = [("Balas", f"{r.score:.2f}", ""), ("Žvakė", r.pattern, ""), ("Paskutinė diena", f"{r.chg1:+.1f} %", tint(r.chg1)),
             ("Santykinė apyvarta", f"{r.relvol:.2f}×", ""), ("Pinigų srautas (CMF20)", f"{r.cmf20:+.3f}", tint(r.cmf20)),
             (f"Per {r.period_days} d.", f"{r.chg_period:+.1f} %", tint(r.chg_period)), ("Kaina", f"{r.close:,.2f} $", "")]
    col.markdown(f'<div class="pick"><div class="m">{r.rank} vieta · {escape(r.sector)}</div><div class="t">{escape(r.ticker)}</div>'
                 f'<div class="m">{escape(r.name)}</div><dl>'
                 + "".join(f'<dt>{k}</dt><dd style="color:{c or "inherit"}">{escape(v)}</dd>' for k, v, c in facts)
                 + "</dl></div>", unsafe_allow_html=True)

tab_market, tab_stock, tab_news, tab_about = st.tabs(["Rinka ir signalai", "Akcija: žvakės ir sandoriai", "Naujienos", "Kaip skaičiuojama"])

with tab_market:
    sector = st.selectbox("Sektorius", ["Visi sektoriai", *sorted(universe.sector.unique())])
    shown = signals if sector == "Visi sektoriai" else signals[signals.sector == sector]
    st.subheader("Rinkos žemėlapis")
    st.caption("Spalva rodo paskutinės dienos pokytį, langelio dydis – tos dienos apyvartą doleriais.")
    st.plotly_chart(charts.heatmap(shown), width="stretch", config={"displayModeBar": False})
    st.subheader(f"Visi signalai ({len(shown)})")
    table = shown[["rank", "ticker", "name", "sector", "score", "pattern", "chg1", "relvol", "cmf20", "up_share", "chg5", "chg_period",
                   "above20", "above50", "close"]]
    num = st.column_config.NumberColumn
    st.dataframe(table, hide_index=True, width="stretch", height=460, column_config={
        "rank": "Vieta", "ticker": "Akcija", "name": "Pavadinimas", "sector": "Sektorius", "score": num("Balas", format="%.2f"),
        "pattern": "Žvakių modelis", "chg1": num("Paskutinė diena, %", format="%+.1f"),
        "relvol": num("Santykinė apyvarta", format="%.2f×", help="Paskutinės dienos apyvarta, palyginti su 20 d. vidurkiu"),
        "cmf20": num("CMF20", format="%+.3f", help="Chaikin pinigų srautas nuo −1 iki +1: apytikslis pirkimo ir pardavimo disbalansas"),
        "up_share": num("Kylančių dienų apyvarta, %", format="%.1f", help="Kiek paskutinių 10 dienų apyvartos teko kylančioms dienoms"),
        "chg5": num("5 d., %", format="%+.1f"), "chg_period": num("Visas laikotarpis, %", format="%+.1f"),
        "above20": "Virš 20 d. vid.", "above50": "Virš 50 d. vid.", "close": num("Kaina, $", format="%.2f")})
    st.subheader("Visos JAV rinkos judėjimai")
    if not api_key():
        need_key()
    else:
        try:
            st.dataframe(get_movers(), hide_index=True, width="stretch", column_config={
                "Kaina, $": num(format="%.2f"), "Pokytis, %": num(format="%+.1f"), "Apyvarta": num(format="compact")})
        except data.DataError as e:
            st.warning(str(e))

with tab_stock:
    left, right = st.columns([2, 1])
    options = list(universe.ticker[universe.ticker.isin(signals.ticker)])
    ticker = left.selectbox("Akcija", options, index=options.index(top.ticker), format_func=label)
    days = right.segmented_control("Laikotarpis, dienomis", [30, 60, 100], default=60) or 60
    layers = {"sma20": "20 d. vidurkis", "sma50": "50 d. vidurkis", "bb": "Bollinger juostos", "vol": "Apyvarta", "rsi": "RSI", "macd": "MACD"}
    show = st.pills("Rodyti grafike", list(layers), selection_mode="multi", default=["sma20", "sma50", "vol", "rsi"], format_func=layers.get)

    congress = insiders = None
    # Užklausos taupomos: sandoriai kraunami tik paprašius.
    want_trades = bool(api_key()) and st.toggle("Rodyti politikų ir vadovų sandorius", help="Vienai akcijai sunaudoja 2 iš 25 nemokamų dienos užklausų")
    if want_trades:
        try:
            congress = get_congress(ticker)
        except data.DataError as e:
            st.warning(f"Kongreso sandoriai neįkelti. {e}")
        try:
            insiders = get_insiders(ticker)
        except data.DataError as e:
            st.warning(f"Vadovų sandoriai neįkelti. {e}")
    marks = []
    if congress is not None:
        marks += [{"date": r["Sandorio data"], "buy": r["Veiksmas"] == "pirko", "text": f"{escape(r['Politikas'])} (Kongresas) {r['Veiksmas']}: {r['Suma, $']} $"}
                  for r in congress.to_dict("records") if r["Veiksmas"] in ("pirko", "pardavė")]
    if insiders is not None:
        marks += [{"date": r["Data"], "buy": r["Veiksmas"] == "pirko", "text": f"{escape(r['Asmuo'])} (vadovas) {r['Veiksmas']}: {r['Akcijų']:,.0f} akc."}
                  for r in insiders.to_dict("records") if r["Veiksmas"] in ("pirko", "pardavė")]
    bars = add_indicators(prices[prices.ticker == ticker])
    st.plotly_chart(charts.candles(bars, ticker, days, set(show), marks), width="stretch", config={"displayModeBar": False})
    st.caption("Žalia žvakė – diena baigta aukščiau nei prasidėjo, raudona – žemiau. RSI virš 70 rodo perpirktą, žemiau 30 – perparduotą akciją.")
    st.subheader("Žinomų žmonių sandoriai")
    if not api_key():
        need_key()
    elif not want_trades:
        st.caption("Įjunkite jungiklį virš grafiko, kad matytumėte Kongreso narių ir įmonės vadovų sandorius.")
    for title, note, frame in (("JAV Kongreso nariai", "Privalo paskelbti per 45 dienas, todėl duomenys vėluoja.", congress),
                               ("Įmonės vadovai ir dideli akcininkai", "Naujausi 30 sandorių. Grafike žymimi tik tikri pirkimai ir pardavimai, be atlygio akcijomis ir mokesčių.", insiders)):
        if frame is not None:
            st.markdown(f"**{title}**")
            st.caption(note)
            if frame.empty:
                st.write("Sandorių nėra.")
            else:
                st.dataframe(frame, hide_index=True, width="stretch", column_config={
                    "Akcijų": num(format="localized"), "Kaina, $": num(format="%.2f")})

with tab_news:
    choice = st.selectbox("Apie ką", ["", *universe.ticker], format_func=lambda t: label(t) if t else "Visa rinka")
    try:
        news = get_news(choice or "^GSPC")
    except data.DataError as e:
        news = []
        st.warning(str(e))
    else:
        if not news:
            st.write("Naujienų nerasta.")
    for n in news:
        safe_title = "".join("\\" + ch if ch in "\\`*_{}[]()#$<>|~:!" else ch for ch in n["title"])
        safe_url = n["url"].replace("(", "%28").replace(")", "%29").replace(" ", "%20")
        st.markdown(f"[{safe_title}]({safe_url})")
        st.caption(f"{n['time']:%Y-%m-%d %H:%M} · {n['source']}" + (f" · {', '.join(n['tickers'][:6])}" if n["tickers"] else ""))

with tab_about:
    st.markdown("""
**Balas** = 2 × žvakės kryptis + 10 × CMF20 ± 1 (virš ar žemiau 20 d. vidurkio) ± 1 (virš ar žemiau 50 d. vidurkio)
± 1 (apyvarta daugiau nei 1,5 karto didesnė už įprastą kylant ar krentant).

**Žvakių modeliai** tikrinami pagal paskutines 1–3 dienas: ryto ir vakaro žvaigždė, trys balti kareiviai, trys juodos varnos,
bulių ir meškų apžioja, plaktukas, krentanti žvaigždė, doji.

**Prekybos disbalansas** yra apytikslis. Tikri biržos pavedimų duomenys mokami, todėl naudojami CMF20 ir kylančių dienų apyvartos dalis.

**Šaltiniai.** Kainos ir naujienos: Yahoo Finance. Rinkos judėjimai, Kongreso narių ir vadovų sandoriai: Alpha Vantage.
Kainos atnaujinamos atidarius puslapį, ne dažniau kaip kas 30 min. Dar nesibaigusi prekybos diena nerodoma.

Akcijų sąrašas yra faile `data/universe.csv`.
""")
