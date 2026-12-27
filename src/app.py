"""
app.py - Streamlit dashboard (pure Python frontend) over the star schema.

    streamlit run src/app.py
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "quake.db"
ALERT_COLORS = {"HIGH": "#d62728", "ELEVATED": "#ff9f1c", "NORMAL": "#2a9d8f"}

st.set_page_config(page_title="Earthquake & Weather Alerts", page_icon="🌍", layout="wide")


def run_pipeline() -> None:
    for script in ("ingest.py", "load_raw.py", "transform_star.py"):
        subprocess.run([sys.executable, str(ROOT / "src" / script)], check=True, cwd=ROOT)


@st.cache_data(ttl=60)
def load_facts(mtime: float) -> pd.DataFrame:  # mtime busts the cache after each pipeline run
    con = sqlite3.connect(DB)
    df = pd.read_sql_query(
        """SELECT f.*, l.latitude, l.longitude, l.region, w.description AS weather, w.severity,
                  mc.class_name AS mag_class
           FROM fact_earthquake f
           JOIN dim_location l USING (location_key)
           JOIN dim_weather w USING (weather_key)
           JOIN dim_magnitude_class mc USING (mag_class_key)""",
        con, parse_dates=["event_time_utc"])
    con.close()
    return df


st.title("🌍 Earthquake & Weather Alerts")
st.caption("Live USGS earthquakes joined with Open-Meteo conditions at each epicentre.")

with st.sidebar:
    st.header("Data")
    if st.button("⟳ Fetch latest data", use_container_width=True):
        with st.spinner("Ingesting USGS + Open-Meteo, loading, transforming..."):
            try:
                run_pipeline()
                st.success("Pipeline finished")
            except subprocess.CalledProcessError as exc:
                st.error(f"Pipeline failed: {exc}")

if not DB.exists():
    st.info("No data yet. Click **Fetch latest data** in the sidebar, or run `python src/run_pipeline.py`.")
    st.stop()

df = load_facts(DB.stat().st_mtime)
if df.empty:
    st.warning("The database is empty.")
    st.stop()

with st.sidebar:
    st.header("Filters")
    lo, hi = float(df.magnitude.min()), float(df.magnitude.max())
    mag = st.slider("Magnitude", lo, hi, (lo, hi), 0.1) if lo < hi else (lo, hi)
    levels = st.multiselect("Compound alert", list(ALERT_COLORS), default=list(ALERT_COLORS))
    regions = st.multiselect("Region", sorted(df.region.unique()))

view = df[df.magnitude.between(*mag) & df.compound_alert.isin(levels)]
if regions:
    view = view[view.region.isin(regions)]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Earthquakes", len(view))
c2.metric("Max magnitude", f"{view.magnitude.max():.1f}" if len(view) else "-")
c3.metric("HIGH alerts", int((view.compound_alert == "HIGH").sum()))
c4.metric("Avg temp at epicentres", f"{view.temperature_c.mean():.1f} °C" if len(view) else "-")

tab_map, tab_alerts, tab_charts, tab_data = st.tabs(["🗺 Map", "🚨 Alerts", "📊 Analysis", "🗃 Data"])

with tab_map:
    if view.empty:
        st.info("No events match the filters.")
    else:
        fig = px.scatter_map(
            view, lat="latitude", lon="longitude", size=view.magnitude.clip(lower=1) ** 2, color="compound_alert",
            color_discrete_map=ALERT_COLORS, size_max=28, zoom=1, height=560,
            hover_name="region",
            hover_data={"magnitude": True, "depth_km": True, "weather": True, "temperature_c": True,
                        "wind_gusts_kmh": True, "precipitation_mm": True, "latitude": False, "longitude": False},
        )
        fig.update_layout(map_style="open-street-map", margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig, use_container_width=True)

with tab_alerts:
    alerts = view[view.compound_alert != "NORMAL"].sort_values(["compound_alert", "magnitude"], ascending=[True, False])
    st.caption("HIGH = M≥5 with severe weather / gusts ≥70 km/h / ≥10 mm rain. ELEVATED = M≥6, or M≥4 with notable weather.")
    st.dataframe(alerts[["event_time_utc", "compound_alert", "magnitude", "depth_km", "region", "weather",
                         "temperature_c", "wind_gusts_kmh", "precipitation_mm", "tsunami_flag"]],
                 use_container_width=True, hide_index=True)

with tab_charts:
    a, b = st.columns(2)
    a.plotly_chart(px.histogram(view, x="magnitude", nbins=20, color="compound_alert",
                                color_discrete_map=ALERT_COLORS, title="Magnitude distribution"), use_container_width=True)
    b.plotly_chart(px.scatter(view, x="depth_km", y="magnitude", color="severity", hover_name="region",
                              title="Depth vs magnitude (coloured by weather severity)"), use_container_width=True)
    top = view.groupby("region").size().nlargest(10).reset_index(name="events")
    a.plotly_chart(px.bar(top, x="events", y="region", orientation="h", title="Most active regions")
                   .update_yaxes(autorange="reversed"), use_container_width=True)
    b.plotly_chart(px.scatter(view, x="temperature_c", y="wind_gusts_kmh", size=view.magnitude.clip(lower=1),
                              color="compound_alert", color_discrete_map=ALERT_COLORS,
                              title="Weather at epicentre"), use_container_width=True)

with tab_data:
    st.dataframe(view.sort_values("event_time_utc", ascending=False), use_container_width=True, hide_index=True)
    st.download_button("Download CSV", view.to_csv(index=False), "earthquakes_weather.csv", "text/csv")
