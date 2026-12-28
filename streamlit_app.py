"""Akcijų prekybos dashboardas. Paleidimas: streamlit run streamlit_app.py"""
from __future__ import annotations

import datetime as dt
import time
from html import escape

import pandas as pd
import streamlit as st

import charts
import data
import vertinimas
from signals import add_indicators, compute_signals

st.set_page_config(page_title="Akcijų prekybos dashboardas", page_icon="📈", layout="wide")
st.markdown("""<style>
.pick{border:1px solid #2b3a5c;border-top:3px solid #5b8cff;border-radius:10px;padding:14px;background:#161d2b;margin-bottom:12px}
.pick .m{color:#8b9ab0;font-size:.8rem}.pick .t{font-size:1.8rem;font-weight:600;line-height:1.2}
.pick .w{color:#e0a83a;font-size:.78rem;margin-top:8px}
.pick dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:8px 0 0;font-size:.82rem}
.pick dt{color:#8b9ab0;font-weight:400}.pick dd{margin:0;text-align:right}
</style>""", unsafe_allow_html=True)


REFRESH_SECONDS = 15 * 60  # kas kiek atidarytas puslapis pats atsinaujina
CHECK_SECONDS = 60


@st.cache_resource
def memory() -> dict:
    """Visiems lankytojams bendra atmintis: paskutinės pavykusios kainos ir neseniai nepavykusios užklausos."""
    return {"prices": None, "failures": {}}


def pause_after_failure(name: str, seconds: int, fetch):
    """Po klaidos tos pačios užklausos kurį laiką nekartoja, kad atsinaujinantis puslapis nešvaistytų limito."""
    failures = memory()["failures"]
    if name in failures and time.time() - failures[name][0] < seconds:
        raise data.DataError(failures[name][1])
    try:
        result = fetch()
    except data.DataError as e:
        failures[name] = (time.time(), str(e))
        raise
    failures.pop(name, None)
    return result


@st.cache_data(ttl=1800, show_spinner="Kraunamos naujausios kainos…")
def get_prices(tickers: tuple[str, ...]) -> tuple[pd.DataFrame, dt.datetime]:
    frame = pause_after_failure("prices", 300, lambda: data.fetch_prices([*tickers, data.MARKET, data.VIX]))
    memory()["prices"] = (frame, dt.datetime.now(data.VILNIUS))
    return memory()["prices"]


@st.cache_data(show_spinner=False)
def get_signals(prices: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    return compute_signals(prices.groupby("ticker", sort=False).tail(100), universe)


# Įmonių finansai keičiasi kas ketvirtį, todėl užtenka juos atnaujinti du kartus per dieną.
@st.cache_data(ttl=43200, show_spinner="Kraunami įmonių finansai…")
def get_fundamentals(tickers: tuple[str, ...]) -> tuple[pd.DataFrame, dict[str, float]]:
    def fetch():
        frame = data.fetch_fundamentals(list(tickers))
        return frame, data.fetch_fx([c for c in frame.currency.unique() if c])
    return pause_after_failure(f"finansai {len(tickers)} {tickers[0]}", 900, fetch)


@st.cache_data(ttl=43200, show_spinner=False)
def get_rates(currencies: tuple[str, ...]) -> dict[str, float]:
    return data.fetch_fx(list(currencies))


@st.cache_data(ttl=86400, show_spinner=False)
def get_earnings() -> pd.DataFrame:
    return pause_after_failure("rezultatai", 21600, lambda: data.fetch_earnings(api_key()))


@st.cache_data(show_spinner=False)
def get_evaluation(prices, fund, universe, fx, price_currency=None) -> pd.DataFrame:
    return vertinimas.evaluate(prices, fund, universe, fx, price_currency)


@st.cache_data(ttl=1800, show_spinner="Kraunama akcija…")
def get_stock(ticker: str) -> tuple[pd.DataFrame, str]:
    return data.fetch_stock(ticker)


@st.cache_data(ttl=3600, show_spinner="Ieškoma…")
def get_search(query: str) -> list[dict]:
    return data.search_stocks(query)


@st.cache_data(ttl=900, show_spinner="Kraunamos naujienos…")
def get_news(query: str) -> list[dict]:
    return data.fetch_news(query)


# Nemokamas Alpha Vantage raktas: 25 užklausos per dieną, 1 per sekundę. Todėl atsakymai laikomi 6–12 val.
# Raktas į funkcijas neperduodamas kaip argumentas, kad nepatektų į podėlį.
@st.cache_data(ttl=21600, show_spinner="Kraunami rinkos judėjimai…")
def get_movers() -> pd.DataFrame:
    return pause_after_failure("movers", 3600, lambda: data.fetch_movers(api_key()))


@st.cache_data(ttl=43200, show_spinner="Kraunami Kongreso narių sandoriai…")
def get_congress(symbol: str) -> pd.DataFrame:
    return pause_after_failure(f"congress {symbol}", 3600, lambda: data.fetch_congress(symbol, api_key()))


@st.cache_data(ttl=43200, show_spinner="Kraunami vadovų sandoriai…")
def get_insiders(symbol: str) -> pd.DataFrame:
    def fetch() -> pd.DataFrame:
        time.sleep(1.2)
        return data.fetch_insiders(symbol, api_key())
    return pause_after_failure(f"insiders {symbol}", 3600, fetch)


def api_key() -> str:
    try:
        return st.secrets.get("ALPHAVANTAGE_API_KEY", "")
    except FileNotFoundError:
        return ""


def need_key() -> None:
    """Paaiškina, kaip gauti ir įrašyti nemokamą raktą."""
    st.info("""**Šiai daliai reikia nemokamo Alpha Vantage rakto.** Be jo programa duomenų gauti negali.

1. Atidarykite [Alpha Vantage puslapį](https://www.alphavantage.co/support/#api-key), įrašykite el. paštą ir gausite raktą. Jei seną pametėte, tiesiog pasiimkite naują.
2. Streamlit Cloud prie šios programos atidarykite **Settings → Secrets**.
3. Įrašykite `ALPHAVANTAGE_API_KEY = "jūsų raktas"` ir išsaugokite. Rakto niekam nesiųskite ir nekelkite į GitHub.""")


universe = data.load_universe()
try:
    prices, loaded_at = get_prices(tuple(universe.ticker))
    fresh = True
except data.DataError:
    prices, loaded_at = memory()["prices"] or (data.load_price_snapshot(), None)
    fresh = False
signals = get_signals(prices, universe)
try:
    fund, fx = get_fundamentals(tuple(universe.ticker))
    fund_fresh = True
except data.DataError:
    fund, fund_fresh = data.load_fundamentals_snapshot(), False
    fx = get_rates(tuple(fund.currency.unique()))
ranking = get_evaluation(prices, fund, universe, fx)
earnings_frame, earnings_live = data.load_earnings_snapshot(), False
if api_key():
    try:
        earnings_frame, earnings_live = get_earnings(), True
    except data.DataError:
        pass
earnings = dict(zip(earnings_frame.ticker, earnings_frame.date))
today = dt.datetime.now(data.NEW_YORK).date()
last_date = prices[prices.ticker == data.MARKET].date.max() if (prices.ticker == data.MARKET).any() else signals.date.max()
names = dict(zip(universe.ticker, universe.name))
label = lambda t: f"{t} – {names[t]}"
known = lambda v: v is not None and not pd.isna(v)
show_number = lambda v, pattern="{:.0f}", missing="nėra duomenų": pattern.format(v) if known(v) else missing
pct = lambda v: show_number(v, "{:+.1f} %")
tint = lambda v: "" if not known(v) else charts.UP if v > 0 else charts.DOWN


def pe_text(r) -> str:
    return "nuostolis" if r.loss else show_number(r.pe, "{:.1f}")


def dividend_text(r, money: str = "$") -> str:
    if not known(r.div_year):
        return "nėra duomenų"
    if not r.div_year:
        return "nemoka"
    extra = f" + vienkartinė {r.div_special:,.2f} {money}" if known(r.div_special) and r.div_special > 0 else ""
    return f"{r.div_year:,.2f} {money} per metus ({r.div_yield:.1f} %){extra}"


def warnings_for(r) -> list[str]:
    """Trumpi įspėjimai, kuriuos verta pamatyti prieš balą."""
    out = []
    left = vertinimas.days_to(earnings.get(r.ticker), today)
    if left is not None and left <= 14:
        out.append(f"Ketvirčio ataskaita numatoma {earnings[r.ticker]} (už {left} d.): kaina gali staigiai šokti, stop gali nesuveikti laiku")
    if r.above200 is not None and known(r.above200) and not r.above200:
        out.append("Kaina žemiau 200 d. vidurkio")
    if r.one_off:
        out.append("Grynąjį pelną padidino ne pagrindinė veikla, todėl P/E gali klaidinti")
    if r.stale:
        out.append(f"Naujausio ketvirčio skaičių Yahoo dar neįkėlė, finansai iki {r.period}")
    if known(r.volatility) and r.volatility > 60:
        out.append(f"Labai svyruojanti akcija ({r.volatility:.0f} % per metus)")
    return out


def load_trades(symbol: str) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """Kongreso narių ir įmonės vadovų sandoriai. Kiekvienai naujai akcijai – 2 užklausos, todėl kviečiama tik paprašius."""
    congress = insiders = None
    try:
        congress = get_congress(symbol)
    except data.DataError as e:
        st.warning(f"Kongreso sandoriai neįkelti. {e}")
    try:
        insiders = get_insiders(symbol)
    except data.DataError as e:
        st.warning(f"Vadovų sandoriai neįkelti. {e}")
    return congress, insiders


def show_news(items: list[dict]) -> None:
    for n in items:
        safe_title = "".join("\\" + ch if ch in "\\`*_{}[]()#$<>|~:!" else ch for ch in n["title"])
        safe_url = n["url"].replace("(", "%28").replace(")", "%29").replace(" ", "%20")
        st.markdown(f"[{safe_title}]({safe_url})")
        st.caption(f"{n['time']:%Y-%m-%d %H:%M} · {n['source']}" + (f" · {', '.join(n['tickers'][:6])}" if n["tickers"] else ""))


head, button = st.columns([5, 1], vertical_alignment="center")
head.title("Akcijų prekybos dashboardas")
if button.button("Atnaujinti kainas", width="stretch"):
    memory()["failures"].pop("prices", None)
    get_prices.clear()
    st.rerun()
st.markdown(f"Paskutinė prekybos diena: **{last_date}**." + (f" Kainos įkeltos {loaded_at:%m-%d %H:%M} Vilniaus laiku." if loaded_at else "")
            + " Puslapis atsinaujina pats kas 15 min.")
if not fresh:
    st.error(f"Yahoo Finance dabar neatsako, todėl rodomos anksčiau išsaugotos {last_date} kainos. Puslapis pats bandys dar kartą.")
if not fund_fresh:
    st.error("Naujausių įmonių finansų įkelti nepavyko, todėl rodomi anksčiau išsaugoti. Puslapis pats bandys dar kartą.")
st.warning("**Balas neprognozuoja kainos, ir tai ne finansinė rekomendacija.** Istorijoje nei senasis balas, nei naujojo stiprumo dalis "
           "patikimai nelenkė rinkos, o kokybės ir kainos dalių patikrinti nebuvo kaip. Naudokite balą kaip trumpąjį sąrašą tolesnei analizei. Skaičiai – skirtuke „Ar balas veikia?“.")

background = vertinimas.market_background(prices, universe)
st.subheader("Rinkos fonas")
c1, c2, c3 = st.columns(3)
c1.metric("S&P 500 (SPY) prieš 200 d. vidurkį", pct(background["spy_gap"]),
          help="Virš vidurkio rinka laikoma kylančia. Mūsų patikrinime pirkimas tik kylančioje rinkoje mažino ir nuosmukius, ir grąžą.")
c2.metric("VIX – laukiamas svyravimas", show_number(background["vix"], "{:.1f}"), help="Iki 20 – ramu, 20–30 – neramu, virš 30 – įtempta.")
c3.metric("Akcijų virš 200 d. vidurkio", show_number(background["breadth"], "{:.0f} %"), help="Kiek iš sąrašo akcijų pačios kyla.")
if known(background["spy_gap"]) and known(background["vix"]):
    if background["spy_gap"] < 0 or background["vix"] > 30:
        st.markdown("**Atsargiai:** rinka silpna arba labai nerami. Mažesnės pozicijos čia protingesnės.")
    elif background["spy_gap"] < 2 or background["vix"] > 20:
        st.markdown("**Neutralu:** rinka arti ribos tarp kilimo ir kritimo, todėl vaizdas gali greitai pasikeisti.")
    else:
        st.markdown("**Palanku:** rinka kyla ir yra rami. Tai nereiškia, kad kils kiekviena akcija.")

st.subheader("Aukščiausi balai šiandien")
best = ranking.dropna(subset=["total"])
if best.empty:
    st.info("Bendram balui dabar trūksta duomenų.")
for col, r in zip(st.columns(5), best.head(5).itertuples()):
    facts = [("Bendras balas", f"{r.total:.0f} / 100", ""), ("Stiprumas", show_number(r.strength), ""), ("Įmonės kokybė", show_number(r.quality), ""),
             ("Kaina (pigumas)", show_number(r.value), ""), ("Ramumas (rizika)", show_number(r.risk), ""),
             ("12 mėn. prieš S&P 500", pct(r.vs_market12), tint(r.vs_market12)), ("P/E", pe_text(r), ""), ("Dividendai", "nemoka" if r.div_yield == 0 else show_number(r.div_yield, "{:.1f} %"), ""), ("Akcijos kaina", f"{r.price:,.2f} $", ""),
             ("Stop (2 × ATR)", f"{max(r.price - 2 * r.atr, 0):,.2f} $", "")]
    col.markdown(f'<div class="pick"><div class="m">{r.place:.0f} vieta · {escape(r.sector)}</div><div class="t">{escape(r.ticker)}</div>'
                 f'<div class="m">{escape(r.name)}</div><dl>'
                 + "".join(f'<dt>{escape(k)}</dt><dd style="color:{c or "inherit"}">{escape(v)}</dd>' for k, v, c in facts) + "</dl>"
                 + "".join(f'<div class="w">⚠ {escape(w)}</div>' for w in warnings_for(r)) + "</div>", unsafe_allow_html=True)

tab_market, tab_stock, tab_trades, tab_proof, tab_news, tab_about = st.tabs(
    ["Rinkos žemėlapis ir balai", "Akcijos grafikas ir paieška", "Politikai ir vadovai (insideriai)", "Ar balas veikia?", "Naujienos", "Kaip skaičiuojama"])

with tab_market:
    sector = st.selectbox("Sektorius", ["Visi sektoriai", *sorted(universe.sector.unique())])
    shown = signals if sector == "Visi sektoriai" else signals[signals.sector == sector]
    st.subheader("Rinkos žemėlapis")
    st.caption("Spalva rodo paskutinės dienos pokytį, langelio dydis – tos dienos apyvartą doleriais.")
    st.plotly_chart(charts.heatmap(shown), width="stretch", config={"displayModeBar": False})
    num = st.column_config.NumberColumn
    rated = ranking if sector == "Visi sektoriai" else ranking[ranking.sector == sector]
    rated = rated.assign(earnings=[earnings.get(t) for t in rated.ticker])
    st.subheader(f"Vertinimas ({len(rated)})")
    st.caption("Balai nuo 0 iki 100 rodo vietą tarp sąrašo akcijų: 50 – vidurys. Bendras balas yra stiprumo, kokybės ir kainos vidurkis. "
               "Rizika į jį neįeina: ji lemia, kiek pirkti.")
    bar = lambda name, **kw: st.column_config.ProgressColumn(name, min_value=0, max_value=100, format="%.0f", **kw)
    st.dataframe(rated[["place", "ticker", "name", "sector", "total", "strength", "quality", "value", "risk", "div_year", "div_yield", "vs_market3", "vs_market6", "vs_market12",
                        "growth", "margin", "debt_years", "pe", "volatility", "earnings", "price"]].replace(float("inf"), None),
                 hide_index=True, width="stretch", height=460, column_config={
        "place": num("Vieta", format="%d"), "ticker": "Akcija", "name": "Pavadinimas", "sector": "Sektorius", "total": bar("Bendras balas"),
        "strength": bar("Stiprumas"), "quality": bar("Kokybė"), "value": bar("Kaina", help="100 – pigiausia, palyginti su sektoriumi"),
        "risk": bar("Ramumas", help="100 – ramiausia akcija"), "vs_market3": num("3 mėn. prieš S&P, %", format="%+.1f"),
        "vs_market6": num("6 mėn. prieš S&P, %", format="%+.1f"), "vs_market12": num("12 mėn. prieš S&P, %", format="%+.1f"),
        "growth": num("Pajamų augimas, %", format="%+.1f"), "margin": num("Marža, %", format="%.1f"),
        "debt_years": num("Skola / metų pelnas", format="%.1f"), "pe": num("P/E", format="%.1f"),
        "div_year": num("Dividendai per metus, $", format="%.2f", help="Vienai akcijai. 0 – dividendų nemoka."),
        "div_yield": num("Dividendai, %", format="%.2f", help="Metų dividendai, palyginti su akcijos kaina, prieš mokesčius"),
        "volatility": num("Svyravimas per metus, %", format="%.0f"), "earnings": "Kita ataskaita", "price": num("Kaina, $", format="%.2f")})
    st.subheader(f"Trumpalaikiai grafiko signalai ({len(shown)})")
    st.caption("Tai ankstesnis balas su žvakių modeliais. Istorijoje jis naudos nedavė, todėl į bendrą balą neįeina.")
    table = shown[["rank", "ticker", "name", "sector", "score", "pattern", "chg1", "relvol", "cmf20", "up_share", "chg5", "chg_period",
                   "above20", "above50", "close"]]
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
    st.caption("Įrašykite įmonės pavadinimą arba simbolį. Rasite ir akcijas, kurių nėra šiame sąraše, taip pat iš kitų šalių biržų.")
    query = st.text_input("Ieškoti akcijos", placeholder="Pavyzdžiui: Ferrari, RACE, Ignitis", key="query").strip()
    found = []
    if query:
        try:
            found = get_search(query)
        except data.DataError as e:
            st.warning(str(e))
        else:
            if not found:
                st.info("Nieko neradau. Pabandykite anglišką įmonės pavadinimą arba biržos simbolį.")
    left, right = st.columns([2, 1])
    if found:
        by_ticker = {f["ticker"]: f for f in found}
        ticker = left.selectbox("Rastos akcijos", list(by_ticker), key=f"found {query}",
                                format_func=lambda t: f"{t} – {by_ticker[t]['name']} ({by_ticker[t]['exchange']})")
        chosen = by_ticker[ticker]
    else:
        # Pasirinkimas laikomas atmintyje, kad atsinaujinus puslapiui ir pasikeitus pirmai vietai jis nedingtų.
        st.session_state.setdefault("ticker", best.ticker.iloc[0] if len(best) else universe.ticker.iloc[0])
        ticker = left.selectbox("Arba pasirinkite iš sąrašo", list(universe.ticker), key="ticker", format_func=label)
        chosen = None
    days = right.segmented_control("Laikotarpis, dienomis", [30, 60, 120, 250], default=60) or 60

    bars, money, listed = prices[prices.ticker == ticker], "$", ticker in names
    table, stock_fund = ranking, fund
    if not listed:
        # Akcija laikinai pridedama prie sąrašo ir vertinama lygiai taip pat, kaip kitos.
        try:
            bars, currency = get_stock(ticker)
            money = "$" if currency == "USD" else currency
            try:
                own_fund, own_fx = get_fundamentals((ticker,))
            except data.DataError:
                own_fund, own_fx = pd.DataFrame(columns=data.FUND_COLUMNS), {}
            wider = pd.concat([universe, pd.DataFrame([{k: chosen[k] for k in ("ticker", "name", "sector")}])], ignore_index=True)
            rates = {**fx, **own_fx, **get_rates((currency,))}
            stock_fund = pd.concat([fund, own_fund], ignore_index=True) if len(own_fund) else fund
            table = get_evaluation(pd.concat([prices[prices.ticker != ticker], bars], ignore_index=True), stock_fund, wider, rates, {ticker: currency})
        except data.DataError as e:
            bars = prices.iloc[:0]
            st.warning(str(e))
    layers = {"sma20": "20 d. vidurkis", "sma50": "50 d. vidurkis", "bb": "Bollinger juostos", "vol": "Apyvarta", "rsi": "RSI", "macd": "MACD"}
    show = st.pills("Rodyti grafike", list(layers), selection_mode="multi", default=["sma20", "sma50", "vol", "rsi"], format_func=layers.get)

    congress = insiders = None
    if api_key() and st.toggle("Žymėti grafike politikų ir vadovų sandorius", help="Vienai akcijai sunaudoja 2 iš 25 nemokamų dienos užklausų"):
        congress, insiders = load_trades(ticker)
    marks = []
    if congress is not None:
        marks += [{"date": r["Sandorio data"], "buy": r["Veiksmas"] == "pirko", "text": f"{escape(r['Politikas'])} (Kongresas) {r['Veiksmas']}: {r['Suma, $']} $"}
                  for r in congress.to_dict("records") if r["Veiksmas"] in ("pirko", "pardavė")]
    if insiders is not None:
        marks += [{"date": r["Data"], "buy": r["Veiksmas"] == "pirko", "text": f"{escape(r['Asmuo'])} (vadovas) {r['Veiksmas']}: {r['Akcijų']:,.0f} akc."}
                  for r in insiders.to_dict("records") if r["Veiksmas"] in ("pirko", "pardavė")]
    if bars.empty:
        st.info("Šios akcijos kainų dabar gauti nepavyko.")
    else:
        st.plotly_chart(charts.candles(add_indicators(bars), ticker, days, set(show), marks), width="stretch", config={"displayModeBar": False})
    st.caption("Žalia žvakė – diena baigta aukščiau nei prasidėjo, raudona – žemiau. RSI virš 70 rodo perpirktą, žemiau 30 – perparduotą akciją.")
    row = next(table[table.ticker == ticker].itertuples(), None)
    if row is not None and not bars.empty:
        title = names[ticker] if listed else chosen["name"]
        st.subheader(f"{ticker} – {title}: vertinimas")
        if not listed:
            st.caption("Šios akcijos sąraše nėra. Balai rodo, kur ji atsidurtų tarp mūsų 102 didelių JAV įmonių."
                       + (" Tai fondas, todėl įmonės finansų jis neturi." if chosen["fund"] else "")
                       + ("" if currency == "USD" else f" Grąža skaičiuojama {currency}, o S&P 500 – doleriais."))
        for col, (name, value) in zip(st.columns(5), (("Bendras balas", row.total), ("Stiprumas", row.strength), ("Kokybė", row.quality),
                                                      ("Kaina (pigumas)", row.value), ("Ramumas (rizika)", row.risk))):
            col.metric(name, show_number(value, "{:.0f} / 100", "nėra"))
        if known(row.total):
            st.markdown(f"Pagal bendrą balą – **{row.place:.0f} vieta iš {int(table.total.notna().sum())}**.")
        else:
            lacking = [n for n, v in (("stiprumui (reikia 12 mėn. kainų)", row.strength), ("kokybei", row.quality), ("kainai", row.value)) if not known(v)]
            other_currency = not listed and known(row.growth) and not known(row.value)
            st.info(f"Bendro balo nėra, nes trūksta duomenų: {', '.join(lacking)}."
                    + (" Įmonė ataskaitas skelbia kita valiuta, nei prekiaujama akcija, todėl kainos patikimai palyginti negaliu. "
                       "Pabandykite iš rastų akcijų pasirinkti įmonės pagrindinę biržą." if other_currency else ""))
        for w in warnings_for(row):
            st.markdown(f"⚠ {w}")
        left, middle, right = st.columns(3)
        facts = lambda rows: pd.DataFrame(rows, columns=["Rodiklis", "Reikšmė"])
        left.markdown("**Stiprumas**")
        left.dataframe(facts([(f"{m} mėn. {what}", pct(getattr(row, f"{field}{m}"))) for m in (3, 6, 12)
                              for what, field in (("grąža", "ret"), ("prieš S&P 500", "vs_market"), ("prieš sektorių", "vs_sector"))]),
                       hide_index=True, width="stretch")
        debt = "nesvarbu bankams" if row.sector == vertinimas.FINANCE else (
            "yra skolos, bet veikla nuostolinga" if row.debt_years == float("inf") else show_number(row.debt_years, "{:.1f} m. veiklos pelno"))
        middle.markdown("**Įmonė ir jos kaina**")
        middle.dataframe(facts([("Pajamų augimas per metus", pct(row.growth)),
                                ("Grynoji marža" if row.sector == vertinimas.FINANCE else "Veiklos marža", show_number(row.margin, "{:.1f} %")),
                                ("Grynoji skola", debt), ("P/E", pe_text(row)), ("Veiklos pelno pajamingumas", show_number(row.core_yield, "{:.1f} %")),
                                ("Laisvų pinigų pajamingumas", show_number(row.fcf_yield, "{:.1f} %")), ("Dividendai vienai akcijai", dividend_text(row, money)),
                                ("Paskutinė išmoka", f"{row.div_last:,.2f} {money}, {row.div_date}" if known(row.div_last) else "–"),
                                ("Išmokų per paskutinius metus", f"{row.div_count:.0f}" if known(row.div_last) else "–"), ("Finansai iki", row.period if known(row.period) else "nėra duomenų"),
                                ("Kita ataskaita", earnings.get(ticker) or "data nežinoma")]), hide_index=True, width="stretch", height="content")
        middle.caption("Dividendų suma – prieš mokesčius, pagal jau paskirtas išmokas. Išmokos data – diena, nuo kurios nusipirkus akciją tos išmokos nebegausite.")
        right.markdown("**Rizikos planas**")
        account = right.number_input(f"Sąskaitos dydis, {money}", min_value=0.0, value=10000.0, step=500.0)
        risk_pct = right.number_input("Rizika vienam sandoriui, %", min_value=0.1, max_value=10.0, value=1.0, step=0.5)
        if known(row.atr) and row.atr > 0:
            plan = vertinimas.risk_plan(row.price, row.atr, account, risk_pct)
            right.dataframe(facts([("Kaina", f"{row.price:,.2f} {money}"), ("Įprastas dienos svyravimas (ATR)", f"{row.atr:,.2f} {money}"),
                                   ("Siūlomas stop", f"{plan['stop']:,.2f} {money} (−{plan['stop_pct']:.1f} %)"), ("Kiek akcijų", f"{plan['shares']}"),
                                   ("Pozicijos vertė", f"{plan['cost']:,.0f} {money}"), ("Nuostolis suveikus stop", f"{plan['loss']:,.0f} {money}")]),
                            hide_index=True, width="stretch")
            notes = ["Šokus kainai per naktį, nuostolis gali būti didesnis."]
            if plan["capped"]:
                notes.insert(0, "Kiekį riboja taisyklė: viena akcija – ne daugiau kaip 20 % sąskaitos.")
            if plan["shares"] == 0:
                notes.insert(0, "Tokiai rizikai net viena akcija per brangi.")
            right.caption(" ".join(notes))
    st.subheader("Naujienos apie šią akciją")
    try:
        own_news = [n for n in get_news(ticker) if ticker in n["tickers"]][:6]
    except data.DataError as e:
        st.warning(str(e))
    else:
        if not own_news:
            st.write("Naujienų nerasta.")
        show_news(own_news)

with tab_trades:
    st.subheader("Ką perka ir parduoda politikai ir įmonių vadovai")
    if not api_key():
        need_key()
    else:
        symbol = st.selectbox("Kurios akcijos sandoriai", list(universe.ticker), key="trade_ticker", format_func=lambda t: label(t) if t in names else t,
                              accept_new_options=True,
                              help="Galite įrašyti ir JAV akcijos simbolį, kurio sąraše nėra")
        if st.toggle("Rodyti sandorius", key="trades_on", help="Vienai akcijai sunaudoja 2 iš 25 nemokamų dienos užklausų. Atsakymai saugomi 12 val."):
            congress, insiders = load_trades(symbol.strip().upper())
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
        else:
            st.caption("Įjunkite jungiklį. Vienai akcijai reikia 2 užklausų, o nemokamas raktas leidžia 25 per dieną.")

with tab_proof:
    checks, lines = pd.read_csv(data.DATA_DIR / "patikra.csv", dtype={"list": str}), pd.read_csv(data.DATA_DIR / "patikra_kreives.csv")
    st.subheader("Trumpai: nė vienas patikrintas balas patikimai nelenkė rinkos")
    st.markdown(f"""
Patikrinta, kaip nuo 2018 m. iki {checks.until.iloc[0]} būtų sekęsi 5 aukščiausio balo akcijoms. Perkama kitos dienos atidarymo kaina, įskaičiuotos išlaidos (0,2 %) ir dividendai.

- **Senasis balas** (žvakės ir 20–50 d. signalai) nebuvo geresnis už tiesiog visų sąrašo akcijų pirkimą.
- **Stiprumas** šiandienos sąraše atrodo puikiai, bet tai klaidina: į sąrašą patenka įmonės, kurios *jau* labai išaugo.
- **Sąžiningesnis bandymas** su įmonėmis, kurios buvo didžiausios 2017 m.: ten stiprumas atsiliko nuo rinkos.
- **Kokybė ir kaina** taip nepatikrintos: nemokamo šaltinio su tuo metu žinomais įmonių skaičiais neradau.
""")
    st.markdown("**100 $, investuoti 2018 m. pradžioje, 2017 m. didžiausių įmonių sąraše**")
    st.plotly_chart(charts.growth(lines, {"SPY": ("S&P 500 (SPY)", charts.BLUE), "2017 visos": ("Visos sąrašo akcijos", charts.UP),
                                          "2017 stiprumas": ("5 stipriausios", charts.AMBER), "2017 senas": ("5 pagal senąjį balą", charts.PURPLE)}),
                    width="stretch", config={"displayModeBar": False})
    st.markdown("**Vidutinė 5 akcijų grąža**")
    verdict = lambda t: "geriau" if t > 2 else "blogiau" if t < -2 else "skirtumas gali būti atsitiktinis"
    st.dataframe(pd.DataFrame({
        "Akcijų sąrašas": checks["list"].map({"dabartinis": "Šiandienos (pagražintas)", "2017": "2017 m. (sąžiningesnis)"}),
        "Balas": checks.score.map({"senas": "Senasis", "stiprumas": "Stiprumas"}), "Laikyta prekybos dienų": checks.days, "5 geriausios, %": checks.top5,
        "Visos sąrašo, %": checks.average, "S&P 500, %": checks.spy, "Prieš visas sąrašo": checks.t.map(verdict)}),
        hide_index=True, width="stretch")
    st.caption("2017 m. sąrašas yra apytikslis: kelių vėliau nupirktų ar iš biržos išėjusių įmonių kainų nebėra. Praeities rezultatai ateities negarantuoja.")

    st.subheader("Pasiūlymų žurnalas")
    st.caption("Kasdien po biržos uždarymo įrašomos 5 aukščiausio balo akcijos. Įrašai vėliau nekeičiami, todėl tai tikriausias balo patikrinimas. "
               "Išvadas verta daryti po kelių mėnesių.")
    log = vertinimas.journal_results(data.load_journal(), prices)
    measured = log.dropna(subset=["difference"])
    if len(measured):
        a, b, c = st.columns(3)
        a.metric("Vidutinė 5 akcijų grąža", pct(measured.picks.mean()))
        b.metric("S&P 500 per tą patį laiką", pct(measured.market.mean()))
        c.metric("Dienų, kai pasiūlymai lenkia S&P 500", f"{(measured.difference > 0).sum()} iš {len(measured)}")
    st.dataframe(log, hide_index=True, width="stretch", column_config={
        "date": "Diena", "tickers": "5 akcijos", "days": "Praėjo prekybos dienų", "picks": num("Grąža iki dabar, %", format="%+.1f"),
        "market": num("S&P 500, %", format="%+.1f"), "difference": num("Skirtumas, %", format="%+.1f")})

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
    show_news(news)

with tab_about:
    st.markdown("""
**Bendras balas** yra trijų dalių vidurkis. Kiekviena dalis rodo vietą nuo 0 iki 100, palyginti su kitomis sąrašo akcijomis. Svoriai lygūs, nes istorija neparodė geresnio derinio.

- **Stiprumas:** 3, 6 ir 12 mėn. grąža (su dividendais), palyginta su visomis akcijomis ir su savo sektoriumi.
- **Kokybė:** paskutinio ketvirčio pajamų ir pelno pokytis per metus, marža, grynoji skola. Lyginama su to paties sektoriaus įmonėmis.
- **Kaina:** veiklos pelnas po mokesčių ir laisvi pinigai, padalyti iš įmonės vertės. Todėl vienkartinės pajamos balo nepakelia, nors P/E ir sumažina.
- **Ramumas** (rizika) į bendrą balą neįeina: metinis svyravimas ir didžiausias kritimas per metus.

Sektoriuose, kuriuose mažiau nei 5 įmonės, lyginama su visu sąrašu. Finansų įmonėms skola ir laisvi pinigai nevertinami. Berkshire bendro balo neturi, nes Yahoo duomenys apie jos akcijų skaičių netinka.

**Rizikos planas.** Stop yra 2 įprasti dienos svyravimai (ATR, 14 d.) žemiau kainos. Akcijų kiekis toks, kad suveikus stop prarastumėte ne daugiau, nei nurodėte, ir viena akcija neviršytų 20 % sąskaitos.

**Dividendai** – paskutinių metų išmokos vienai akcijai prieš mokesčius. Į balą jie neįeina atskirai, bet grąža skaičiuojama kartu su jais. Įmonė gali išmokas bet kada pakeisti.

**Rezultatų datos** yra iš Alpha Vantage. Dalis jų numatomos, ne patvirtintos, o kai kurių įmonių nėra, todėl prieš pirkdami pasitikrinkite įmonės svetainėje.

**Senasis grafiko balas** (tik informacija) = 2 × žvakės kryptis + 10 × CMF20 ± 1 (virš ar žemiau 20 d. vidurkio) ± 1 (virš ar žemiau 50 d. vidurkio)
± 1 (apyvarta daugiau nei 1,5 karto didesnė už įprastą kylant ar krentant).

**Žvakių modeliai** tikrinami pagal paskutines 1–3 dienas: ryto ir vakaro žvaigždė, trys balti kareiviai, trys juodos varnos,
bulių ir meškų apžioja, plaktukas, krentanti žvaigždė, doji.

**Prekybos disbalansas** yra apytikslis. Tikri biržos pavedimų duomenys mokami, todėl naudojami CMF20 ir kylančių dienų apyvartos dalis.

**Šaltiniai.** Kainos, naujienos ir įmonių finansai: Yahoo Finance. Rinkos judėjimai, Kongreso narių ir vadovų sandoriai: Alpha Vantage.
Atidarytas puslapis pats atsinaujina kas 15 min.: naujienos kas 15 min., kainos kas 30 min., rinkos judėjimai kas 6 val.,
sandoriai ir finansai kas 12 val., rezultatų datos kartą per dieną. Rodomos tik pasibaigusios prekybos dienos, todėl nauja diena paprastai atsiranda po 23:10 Vilniaus laiku.

Akcijų sąrašas yra faile `universe.csv`.
""")


st.session_state["drawn_at"] = time.time()


@st.fragment(run_every=CHECK_SECONDS)
def auto_refresh() -> None:
    """Kas minutę patikrina, ar puslapis paseno. Skirtukas ir filtrai lieka tokie patys."""
    if time.time() - st.session_state["drawn_at"] >= REFRESH_SECONDS:
        st.rerun()


auto_refresh()
