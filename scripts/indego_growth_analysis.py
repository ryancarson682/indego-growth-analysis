"""
Indego Bike Share - Growth Analysis
Perpay Strategic Analytics Data Challenge
Author: Ryan Carson

Answers:
  Q1. How fast is the program growing?   -> YoY and trailing-12-month (TTM) growth in total trip-minutes
  Q2. Is it growing too fast or too slow? -> usage growth vs. capacity growth (minutes per station / per bike),
                                             plus a ramp-up check of new stations vs. the launch stations
  Q3. Where should growth go next?       -> members vs. casual riders (who grows, who brings the most minutes),
                                             why the average trip is shorter, core vs. outer station performance,
                                             and where casual riders' minutes come from

Key assumption (from the prompt): revenue is driven by trip duration,
so TOTAL TRIP-MINUTES is our stand-in for revenue.

Run from the project folder:
    python scripts/indego_growth_analysis.py
"""

import zipfile
from pathlib import Path

import pandas as pd

# --------------------------------------------------------------------------------------
# SETTINGS
# --------------------------------------------------------------------------------------
PROJECT_DIR = Path(__file__).resolve().parent.parent  # the Perpay folder (one level above /scripts)
DATA_DIR = PROJECT_DIR / "data"                       # trip zips + indego_stations.csv
OUTPUT_DIR = PROJECT_DIR / "outputs"                  # result tables get saved here

CAP_MINUTES = 180        # trips longer than 3 hours are likely undocked bikes -> count them as 180 min
VIRTUAL_STATION = 3000   # Indego's "Virtual Station" (events/valet), not a real dock -> excluded from station counts
CASUAL_PLANS = {"Walk-up", "Day Pass", "One Day Pass"}  # pay-as-you-go riders; everyone else is a member
CITY_HALL = (39.9524, -75.1636)   # center of Philadelphia, used to measure how far each station is from the core
CORE_RADIUS_MILES = 1.5           # stations within this distance of City Hall count as "core"


# --------------------------------------------------------------------------------------
# 1. LOAD + CLEAN
# --------------------------------------------------------------------------------------
def read_trip_file(path):
    """Read one quarterly trip file (a .zip with one CSV inside) and clean it up."""
    # Open the zip and read the CSV inside it (no need to unzip by hand)
    with zipfile.ZipFile(path) as z:
        csv_name = next(n for n in z.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX"))
        with z.open(csv_name) as f:
            df = pd.read_csv(f, dtype={"bike_id": str})

    # Indego renamed some columns between releases -> use one name for each
    df = df.rename(columns={"start_station_id": "start_station", "end_station_id": "end_station"})

    # Date formats also changed (4/23/15 7:44 vs 2017-04-01 00:04:00) -> "mixed" handles both
    df["start_time"] = pd.to_datetime(df["start_time"], format="mixed")
    df["end_time"] = pd.to_datetime(df["end_time"], format="mixed")

    # DATA ISSUE: the site says `duration` is in minutes, but most files are actually in SECONDS.
    # Check: compare `duration` to the clock time (end - start). If it's ~60x bigger, it's seconds.
    clock_minutes = (df["end_time"] - df["start_time"]).dt.total_seconds() / 60
    ratio = (df["duration"] / clock_minutes[clock_minutes > 0]).median()
    in_seconds = ratio > 30
    df["minutes"] = df["duration"] / 60 if in_seconds else df["duration"]

    print(f"  loaded {path.name:<40} {len(df):>8,} trips   duration unit: {'seconds' if in_seconds else 'minutes'}")
    return df


def load_trips():
    """Load every trip zip in the data folder into one table."""
    files = sorted(DATA_DIR.glob("*.zip"))
    print(f"Loading trip files from {DATA_DIR}")
    df = pd.concat([read_trip_file(p) for p in files], ignore_index=True)

    # Label each trip with its quarter, e.g. 2017Q2
    df["quarter"] = df["start_time"].dt.to_period("Q")

    # Cap very long trips (see CAP_MINUTES above) and report how much that matters
    long = df["minutes"] > CAP_MINUTES
    print(f"\nTrips over {CAP_MINUTES} min: {long.mean():.1%} of trips but "
          f"{df.loc[long, 'minutes'].sum() / df['minutes'].sum():.1%} of all minutes -> capped at {CAP_MINUTES} min")
    df["minutes_capped"] = df["minutes"].clip(upper=CAP_MINUTES)
    return df


def load_stations():
    """Load the station table and label each station by the year it opened."""
    s = pd.read_csv(DATA_DIR / "indego_stations.csv")
    s["go_live"] = pd.to_datetime(s["Go live date"])
    s["cohort"] = s["go_live"].dt.year.astype(str) + " stations"   # e.g. "2016 stations"
    return s.rename(columns={"Station ID": "station_id"})[["station_id", "Station Name", "go_live", "cohort"]]


# --------------------------------------------------------------------------------------
# 2. Q1 GROWTH + Q2 CAPACITY
# --------------------------------------------------------------------------------------
def quarterly_metrics(df):
    """One row per quarter: usage (trips, minutes) and capacity (active stations, active bikes)."""
    # Usage + bikes: totals per quarter
    q = df.groupby("quarter").agg(
        trips=("trip_id", "size"),
        minutes=("minutes_capped", "sum"),
        minutes_uncapped=("minutes", "sum"),
        active_bikes=("bike_id", "nunique"),          # bikes used at least once that quarter
    )

    # Active stations = any real station where a trip started OR ended that quarter
    starts = df[["quarter", "start_station"]].rename(columns={"start_station": "station"})
    ends = df[["quarter", "end_station"]].rename(columns={"end_station": "station"})
    stations = pd.concat([starts, ends])
    stations = stations[stations["station"] != VIRTUAL_STATION]
    q["active_stations"] = stations.groupby("quarter")["station"].nunique()

    # Yield: how many minutes each station / bike produces
    q["min_per_trip"] = q["minutes"] / q["trips"]
    q["min_per_station"] = q["minutes"] / q["active_stations"]
    q["min_per_bike"] = q["minutes"] / q["active_bikes"]

    # YoY: compare each quarter to the SAME quarter last year (4 rows up) -> removes seasonality
    for col in ["minutes", "trips", "min_per_trip", "active_stations", "active_bikes",
                "min_per_station", "min_per_bike"]:
        q[f"{col}_yoy_%"] = (q[col] / q[col].shift(4) - 1) * 100

    # TTM: add up the last 4 quarters, then compare to the same 4-quarter window a year earlier
    q["ttm_minutes"] = q["minutes"].rolling(4).sum()
    q["ttm_yoy_%"] = (q["ttm_minutes"] / q["ttm_minutes"].shift(4) - 1) * 100
    q["ttm_minutes_uncapped"] = q["minutes_uncapped"].rolling(4).sum()
    q["ttm_uncapped_yoy_%"] = (q["ttm_minutes_uncapped"] / q["ttm_minutes_uncapped"].shift(4) - 1) * 100
    return q


# --------------------------------------------------------------------------------------
# 3. Q2 RAMP-UP CHECK
# --------------------------------------------------------------------------------------
def station_cohorts(df, stations):
    """Minutes per station, grouped by the year each station opened."""
    d = df[df["start_station"] != VIRTUAL_STATION].merge(
        stations, left_on="start_station", right_on="station_id", how="left"
    )
    g = d.groupby(["quarter", "cohort"]).agg(
        minutes=("minutes_capped", "sum"), stations=("start_station", "nunique")
    )
    g["min_per_station"] = g["minutes"] / g["stations"]
    return g["min_per_station"].unstack("cohort").round(0)   # one column per opening year


# --------------------------------------------------------------------------------------
# 4. Q3 DRIVERS: MEMBERS vs. CASUAL
# --------------------------------------------------------------------------------------
def rider_mix(df):
    """Trips, minutes per trip, and share of trips / minutes for members vs. casual riders, by quarter."""
    d = df.assign(rider=df["passholder_type"].map(lambda p: "casual" if p in CASUAL_PLANS else "member"))
    g = d.groupby(["quarter", "rider"]).agg(trips=("trip_id", "size"), minutes=("minutes_capped", "sum"))
    g["min_per_trip"] = g["minutes"] / g["trips"]
    g["trip_share_%"] = g["trips"] / g.groupby(level="quarter")["trips"].transform("sum") * 100
    g["minute_share_%"] = g["minutes"] / g.groupby(level="quarter")["minutes"].transform("sum") * 100
    return g


def explain_trip_length_change(mix, now, year_ago):
    """Why did the average trip get shorter? Split the change into two causes:
       (a) riders' own trips changed length, and (b) the member/casual mix shifted."""
    a, b = mix.loc[year_ago], mix.loc[now]
    avg_then = a["minutes"].sum() / a["trips"].sum()
    avg_now = b["minutes"].sum() / b["trips"].sum()

    # "What if": this year's trip lengths, but last year's member/casual mix
    avg_now_old_mix = (a["trip_share_%"] / 100 * b["min_per_trip"]).sum()

    total = avg_now - avg_then
    own_trips = avg_now_old_mix - avg_then     # change from riders' own trip lengths
    mix_shift = avg_now - avg_now_old_mix      # change from the mix shifting
    print(f"\nAvg trip {year_ago}: {avg_then:.2f} min -> {now}: {avg_now:.2f} min  ({total:+.2f} min)")
    print(f"  riders' own trips changed:  {own_trips:+.2f} min ({own_trips / total:.0%} of change)")
    print(f"  member/casual mix shifted:  {mix_shift:+.2f} min ({mix_shift / total:.0%} of change)")


def add_location(stations, df):
    """Add each station's coordinates (from the trip files) and its distance from City Hall."""
    lat = pd.to_numeric(df["start_lat"], errors="coerce")   # some rows store missing coords as text ("\N") or 0
    lon = pd.to_numeric(df["start_lon"], errors="coerce")
    coords = pd.DataFrame({"station_id": df["start_station"], "lat": lat, "lon": lon})
    coords = coords[coords["lat"] != 0].groupby("station_id")[["lat", "lon"]].median()

    s = stations.merge(coords, left_on="station_id", right_index=True, how="left")
    # Straight-line miles (1 degree latitude ~ 69 mi; 1 degree longitude ~ 53 mi at Philly's latitude)
    s["miles_from_city_hall"] = ((s["lat"] - CITY_HALL[0]) * 69) ** 2 + ((s["lon"] - CITY_HALL[1]) * 53) ** 2
    s["miles_from_city_hall"] = s["miles_from_city_hall"] ** 0.5
    s["area"] = s["miles_from_city_hall"].map(lambda m: "core" if m <= CORE_RADIUS_MILES else "outer")
    return s


def station_minutes(df, quarter):
    """Total minutes and casual minutes started at each station in one quarter."""
    d = df[(df["quarter"] == quarter) & (df["start_station"] != VIRTUAL_STATION)]
    casual = d["passholder_type"].isin(CASUAL_PLANS)
    return pd.DataFrame({
        "minutes": d.groupby("start_station")["minutes_capped"].sum(),
        "casual_minutes": d[casual].groupby("start_station")["minutes_capped"].sum(),
    }).fillna(0)


def core_vs_outer(stations, per_station):
    """Average minutes per station by opening year and area: do new stations do better near the core?"""
    s = stations.merge(per_station, left_on="station_id", right_index=True)
    s = s[s["cohort"] != "2017 stations"]   # 2017 stations opened weeks ago - too new to judge
    return s.groupby(["cohort", "area"]).agg(
        stations=("station_id", "size"), avg_minutes_per_station=("minutes", "mean")
    ).round(0)


def casual_hotspots(stations, per_station, top_n=10):
    """Where do casual riders (the high-minute trips) start? Top stations by casual minutes."""
    s = stations.merge(per_station, left_on="station_id", right_index=True)
    s["casual_share_%"] = s["casual_minutes"] / s["minutes"] * 100
    top = s.nlargest(top_n, "casual_minutes")
    share_of_all = top["casual_minutes"].sum() / s["casual_minutes"].sum() * 100
    cols = ["Station Name", "cohort", "area", "miles_from_city_hall", "casual_minutes", "casual_share_%"]
    return top[cols].round(1), share_of_all


# --------------------------------------------------------------------------------------
# MAIN: run everything in order
# --------------------------------------------------------------------------------------
def main():
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    pd.set_option("display.float_format", "{:,.1f}".format)

    # Load + clean
    df = load_trips()
    stations = load_stations()

    # Build the tables
    q = quarterly_metrics(df)
    cohorts = station_cohorts(df, stations)
    mix = rider_mix(df)
    latest = q.index.max()   # most recent quarter (2017Q2)
    year_ago = latest - 4    # same quarter last year (2016Q2)

    # ---- Q1 ----
    print("\n=== Q1: GROWTH (revenue proxy = total trip-minutes) ===")
    print(q[["trips", "minutes", "min_per_trip", "minutes_yoy_%", "trips_yoy_%", "min_per_trip_yoy_%",
             "ttm_minutes", "ttm_yoy_%", "ttm_uncapped_yoy_%"]])

    # ---- Q2 ----
    print("\n=== Q2: USAGE vs. CAPACITY ===")
    print(q[["active_stations", "active_bikes", "active_stations_yoy_%", "active_bikes_yoy_%",
             "min_per_station_yoy_%", "min_per_bike_yoy_%"]])

    print("\n=== Q2: MINUTES PER STATION BY GO-LIVE YEAR (ramp-up check) ===")
    print(cohorts)
    launch = cohorts.columns[0]   # the 2015 launch stations are the benchmark
    vs_launch = cohorts.div(cohorts[launch], axis=0) * 100
    print(f"\nAs % of {launch} (100% = fully ramped up to match the launch stations):")
    print(vs_launch.drop(columns=launch).map(lambda v: f"{v:.0f}%" if pd.notna(v) else ""))

    # ---- Q3 drivers ----
    print("\n=== Q3 DRIVERS: MEMBERS vs. CASUAL (latest quarter vs. a year earlier) ===")
    print(mix.loc[[year_ago, latest]])
    explain_trip_length_change(mix, latest, year_ago)

    stations = add_location(stations, df)
    per_station = station_minutes(df, latest)
    location = core_vs_outer(stations, per_station)
    hotspots, hotspot_share = casual_hotspots(stations, per_station)

    print(f"\n=== Q3: CORE (<= {CORE_RADIUS_MILES} mi from City Hall) vs. OUTER STATIONS, {latest} ===")
    print(location)

    print(f"\n=== Q3: TOP CASUAL-RIDER STATIONS, {latest} "
          f"(top 10 = {hotspot_share:.0f}% of all casual minutes) ===")
    print(hotspots.to_string(index=False))

    # ---- Summary ----
    r = q.loc[latest]
    print(f"\nSUMMARY ({latest}):"
          f"\n  Current growth (YoY minutes):  {r['minutes_yoy_%']:+.1f}%"
          f"\n  Recent growth (TTM minutes):   {r['ttm_yoy_%']:+.1f}%   (uncapped: {r['ttm_uncapped_yoy_%']:+.1f}%)"
          f"\n  Trips vs minutes per trip:     {r['trips_yoy_%']:+.1f}% trips, {r['min_per_trip_yoy_%']:+.1f}% min/trip"
          f"\n  Capacity growth:               {r['active_stations_yoy_%']:+.1f}% stations, {r['active_bikes_yoy_%']:+.1f}% bikes"
          f"\n  Yield (min per station):       {r['min_per_station_yoy_%']:+.1f}%")

    # Save every table for the slides
    OUTPUT_DIR.mkdir(exist_ok=True)
    q.to_csv(OUTPUT_DIR / "quarterly_metrics.csv")
    cohorts.to_csv(OUTPUT_DIR / "station_cohorts.csv")
    vs_launch.to_csv(OUTPUT_DIR / "station_cohorts_vs_launch.csv")
    mix.to_csv(OUTPUT_DIR / "rider_mix.csv")
    location.to_csv(OUTPUT_DIR / "core_vs_outer.csv")
    hotspots.to_csv(OUTPUT_DIR / "casual_hotspots.csv", index=False)
    print(f"\nSaved tables to {OUTPUT_DIR}")


# When this file is run directly, start at main()
if __name__ == "__main__":
    main()
