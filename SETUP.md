# Setup & workflow (non-engineer friendly)

You don't need to be an engineer to run or change this. Here's the whole loop.

## One-time setup

1. **Install Python 3.10+** if you don't have it (python.org, or `brew install python`).
2. Open the project folder in **Cursor**.
3. In Cursor's terminal (Terminal → New Terminal), run:

   ```bash
   pip install -r requirements.txt
   ```

That installs pandas, numpy, openpyxl and Streamlit.

## The two ways to run it

**A. The app (easiest — a webpage on your own machine):**

```bash
streamlit run app.py
```

A browser tab opens. Upload HH files, edit the site register inline, read results,
download CSVs. Nothing leaves your computer.

**B. The script (for batch / automation):**

Put HH CSVs in `hh_data/`, fill in `sites.csv`, then:

```bash
python ppa_modeller.py
```

Both use the **same calculation engine** (`ppa_modeller.py`), so the numbers are identical.
The app just calls the engine's functions.

## Updating rates next April

```bash
python extract_duos_tariffs.py "2027_28 DNO statement of charges (LC14).xlsx"
```

This regenerates `duos_tariffs.csv` and writes `band_blocks_dump.txt`. Eyeball the band
dump and update `dno_rates.py` if any DNO changed its time bands.

## Changing things with Cursor (no coding required)

Open the file you want to change, select the relevant bit, press **Cmd/Ctrl-K**, and
describe the change in plain English, e.g.:

> "Add a column to the portfolio table showing the annual £ DUoS cost."

Cursor writes the Python. Review what it suggests, accept, and re-run. If something breaks,
paste the error back to Cursor and ask it to fix it.

## Version control (GitHub)

This folder is a git repo. To save a snapshot of your changes:

```bash
git add -A
git commit -m "describe what you changed"
git push                      # after you've connected a GitHub remote (see below)
```

To connect to GitHub the first time: create an empty repo on github.com, then:

```bash
git remote add origin https://github.com/<you>/<repo>.git
git branch -M main
git push -u origin main
```

## What is NOT committed (on purpose)

`hh_data/*.csv` (client meter data) and `*.xlsx` (the statement) are git-ignored — they're
data, not code, and shouldn't live in a shared repo. The code and the rulebook
(`dno_rates.py`, `duos_tariffs.csv`) are versioned.

## File map

```
app.py                    Streamlit UI  (run B above)
ppa_modeller.py           the engine    (calculations live here)
extract_duos_tariffs.py   rebuilds duos_tariffs.csv from a statement workbook
dno_rates.py              band windows, GB levies, commodity block  ← you edit
duos_tariffs.csv          DUoS rates, extracted verbatim            ← regenerated
sites.csv                 your site register                        ← you edit
hh_data/                  drop HH exports here
output/                   generated results (script mode)
```
