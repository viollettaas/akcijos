# Akcijų prekybos dashboardas

Streamlit programėlė: 102 didžiausių JAV akcijų stiprumas, kokybė, kaina ir rizika, bet kurios akcijos paieška, naujienos,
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
- `data.py` – duomenų šaltiniai
- `vertinimas.py` – bendras balas, rizikos planas, rinkos fonas
- `signals.py`, `charts.py` – žvakių signalai ir grafikai
- `patikra.py` – balų patikrinimas istorijoje; rezultatai `patikra.csv` ir `patikra_kreives.csv`
- `irasyti_zurnala.py` – kasdien papildo `zurnalas.csv` (paleidžia GitHub Actions)
- `universe.csv` – akcijų sąrašas; jį galima keisti
- `prices.csv`, `finansai.csv`, `rezultatu_datos.csv` – atsarginiai duomenys, kai šaltinis neatsako
- `test_app.py` – testai (`pip install pytest`, tada `python -m pytest`)
