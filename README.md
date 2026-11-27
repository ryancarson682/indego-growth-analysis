# Indego Bike Share – Growth Analysis

Perpay Strategic Analytics Data Challenge · Ryan Carson

## Run it
Download the quarterly trip zips (2015 Q2–2017 Q2) and `indego_stations.csv` from [Indego's data page](https://www.rideindego.com/about/data/) into a `data/` folder (not included in this repo). Then:
```
pip install -r requirements.txt
python scripts/indego_growth_analysis.py
```
The script reads the trip zips and `indego_stations.csv` from `data/`, prints the results, and saves the tables to `outputs/`. Settings (trip-length cap, folders) are at the top of the script.

## Assumptions
- **Revenue follows trip duration** (given in the prompt), so total trip-minutes is the revenue proxy.
- **Short trips are commuters; long trips are leisure.** Members (monthly and annual passes) are treated as commuters, and casual riders (walk-up and day pass) as leisure riders.
- **Capacity = stations and bikes with at least one trip** in a quarter. Indego's actual fleet records aren't public.
- **"Core" = within 1.5 straight-line miles of City Hall.**

## Method
- **Q1, growth rate:** year-over-year change in trip-minutes (same quarter vs. a year earlier, which removes seasonality), plus trailing-12-month growth.
- **Q2, too fast or too slow:** usage growth vs. capacity growth, measured as minutes per station and per bike. Falling means capacity is outpacing demand; rising means demand is outpacing capacity. A ramp-up check compares new stations with the 2015 launch stations.
- **Q3, where to grow:** members vs. casual riders (trip length, growth, share of minutes), core vs. outer station performance, and where casual riders start their trips.

## Data issues handled
- **Duration units:** Indego's site says minutes, but 8 of the 9 files are in seconds. The script detects the unit for each file.
- **Long trips:** trips over 3 hours (likely bikes that weren't docked) are capped at 180 minutes. Uncapped results are printed for comparison.
- **Format changes:** column names and date formats differ between files, so the script standardizes them.
- **Virtual Station (3000):** excluded, since it isn't a physical dock.
- **Broken download links:** the 2015 links used `http` and the 2017 Q2 link pointed to the wrong folder. The files were retrieved with corrected links.

## Limitations
- The data shows completed trips only, so demand lost to empty docks can't be measured.
- Q2 2015 is a partial launch quarter.
