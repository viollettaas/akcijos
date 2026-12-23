# Akcijų prekybos dashboardas

Streamlit programėlė: 102 didžiausių JAV akcijų balai, japoniškos žvakės, prekybos disbalansas, naujienos,
Kongreso narių ir įmonių vadovų sandoriai. Tai informacija, ne finansinė rekomendacija.

## Paleidimas per Streamlit Community Cloud

1. Prisijunkite prie <https://share.streamlit.io> su GitHub paskyra.
2. Spauskite **Create app** ir pasirinkite šią repozitoriją, šaką `main`, failą `streamlit_app.py`.
3. **Advanced settings → Secrets** įrašykite `ALPHAVANTAGE_API_KEY = "jūsų raktas"`.
   Be rakto veikia viskas, išskyrus rinkos judėjimus ir žinomų žmonių sandorius.
4. Spauskite **Deploy**.

Rakto niekada nekelkite į GitHub.

## Paleidimas savo kompiuteryje

```
pip install -r requirements.txt
streamlit run streamlit_app.py
```

## Failai

- `streamlit_app.py` – puslapis
- `akcijos_lib/data.py` – duomenų šaltiniai
- `akcijos_lib/signals.py` – žvakių modeliai, balas, indikatoriai
- `akcijos_lib/charts.py` – grafikai
- `data/universe.csv` – akcijų sąrašas; jį galima keisti
- `data/prices.csv` – atsarginės kainos, rodomos tik kai Yahoo Finance neatsako
- `tests/` – testai (`pip install pytest`, tada `python -m pytest`)
