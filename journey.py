import math
import datetime
import difflib
import os
import re
import sqlite3
import streamlit as st

st.title("OneMind Journey Planner")
st.warning("DEMO DATA: routes, fares, timings and access details are not real.")

# from, to, mode, ride min, fare, walk metres, step-free, every N min, first hour, last hour
data = [
    ("MIT Campus", "Railway Station", "Bus", 25, 15, 300, False, 20, 6, 22),
    ("MIT Campus", "Railway Station", "Auto", 14, 80, 20, False, 5, 0, 24),
    ("MIT Campus", "Kranti Chowk", "E-Bus", 20, 20, 150, True, 30, 6, 22),
    ("Railway Station", "Kranti Chowk", "E-Bus", 10, 15, 100, True, 30, 6, 22),
    ("Railway Station", "Central Bus Stand", "Bus", 12, 10, 250, False, 15, 5, 23),
    ("Kranti Chowk", "Central Bus Stand", "E-Bus", 10, 10, 120, True, 20, 6, 22),
    ("Kranti Chowk", "CIDCO", "E-Bus", 18, 20, 100, True, 20, 6, 22),
    ("Kranti Chowk", "Bibi Ka Maqbara", "E-Bus", 22, 20, 100, True, 20, 7, 20),
    ("Central Bus Stand", "Bibi Ka Maqbara", "Bus", 15, 15, 350, False, 25, 7, 20),
    ("Central Bus Stand", "CIDCO", "Shared Auto", 20, 25, 150, False, 8, 6, 23),
    ("CIDCO", "Bibi Ka Maqbara", "Auto", 18, 100, 20, False, 6, 0, 24),
]

# BACKEND: store routes in a SQLite database and fetch them with SQL
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onemind.db")

def fetch_routes():
    con = sqlite3.connect(DB)
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS routes (start TEXT, stop TEXT, mode TEXT,
                minutes INT, fare INT, walk INT, step_free INT, every INT, opens INT, closes INT,
                UNIQUE (start, stop, mode))""")
            con.executemany("INSERT OR REPLACE INTO routes VALUES (?,?,?,?,?,?,?,?,?,?)", data)
        return con.execute("SELECT * FROM routes WHERE minutes > 0 AND fare >= 0 AND opens < closes").fetchall()
    finally:
        con.close()

# Commuter reports are saved in the database and used in recommendations
def run_sql(query, values=()):
    con = sqlite3.connect(DB)
    try:
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS reports (service TEXT, issue TEXT, made TEXT)")
            return con.execute(query, values).fetchall()
    finally:
        con.close()

def service_name(r):
    return f"{r[2]}: {r[0]} → {r[1]}"

try:
    rows = fetch_routes()
    run_sql("DELETE FROM reports WHERE made < datetime('now', '-2 hours')")  # expire old reports
    reports = run_sql("SELECT DISTINCT service, issue FROM reports")  # repeats count once
except sqlite3.Error as problem:
    st.error(f"Could not load route data: {problem}")
    st.stop()
if not rows:
    st.error("No valid route data found.")
    st.stop()
legs = rows + [(r[1], r[0]) + r[2:] for r in rows]
places = sorted({r[0] for r in legs})

# Small Naive Bayes text classifier, trained on sample words
examples = {
    "General": "adult office work worker professional",
    "Student": "young youth student college cheap budget money fare save",
    "Elderly": "old elderly elder senior grandmother grandfather grandma grandpa knee walk walking",
    "Wheelchair user": "wheelchair disabled disability ramp stairs",
    "In a hurry": "fast quick urgent hurry late exam",
}
vocab = set(" ".join(examples.values()).split())

def predict(text):
    words = [w for w in text.lower().split() if w in vocab]
    if not words:
        return None
    def score(k):
        d = examples[k].split()
        return sum(math.log((d.count(w) + 1) / (len(d) + len(vocab))) for w in words)
    return max(examples, key=score)

# INPUT CHECK: return (category, error message)
def understand(text):
    clean = text.lower().strip()
    if not clean:
        return None, None
    if len(clean) > 100:
        return None, "Your text is too long. Use fewer than 100 characters."
    if re.search(r"[^a-z\s.,'?-]", clean):
        return None, "Use English letters only. Numbers and symbols are not accepted."
    words = re.findall(r"[a-z]+", clean)
    for w in words:
        close = difflib.get_close_matches(w, sorted(vocab), n=1, cutoff=0.8)
        if w not in vocab and close:
            return None, f"Spelling error: '{w}'. Did you mean '{close[0]}'?"
    found = [k for k in examples if set(words) & set(examples[k].split())]
    if not found:
        return None, "Sorry, I did not understand this."
    if len(found) > 1:
        return None, f"Your text matches more than one category: {', '.join(found)}."
    return predict(clean), None

start = st.selectbox("From", places, index=places.index("MIT Campus"))
end = st.selectbox("To", places, index=places.index("Bibi Ka Maqbara"))
st.write("**Leaving at**")
hour_col, minute_col, period_col = st.columns(3)
hour = hour_col.number_input("Hour", min_value=1, max_value=12, value=9, step=1)
minute = minute_col.number_input("Minute", min_value=0, max_value=59, value=0, step=1, format="%02d")
period = period_col.radio("AM / PM", ["AM", "PM"], horizontal=True)
if hour is None or minute is None:
    st.error("Enter both hour (1-12) and minute (0-59).")
    st.stop()
leave = datetime.time(int(hour) % 12 + (12 if period == "PM" else 0), int(minute))
st.caption(f"Selected time: {leave.strftime('%I:%M %p')}")
off = st.multiselect("Unavailable today (test a disruption)", ["Bus", "E-Bus", "Auto", "Shared Auto"])
text = st.text_input("Who is travelling? (e.g. adult, young, elderly, disabled)")
guess, error = understand(text)
if error:
    st.error(f"{error} Please correct the text, or select a category below.")
if guess:
    st.info(f"AI understood: {guess}")
options = list(examples)
default = options.index(guess) if guess else (None if error else 0)
who = st.selectbox("Traveller", options, index=default, placeholder="Select a category")

def find(here, seen, path):
    if here == end:
        yield path
    elif len(path) < 3:
        for r in legs:
            if r[0] == here and r[1] not in seen and r[2] not in off:
                yield from find(r[1], seen + [r[1]], path + [r])

def clock_text(minutes):
    return datetime.time(int(minutes // 60) % 24, int(minutes % 60)).strftime("%I:%M %p")

def issues_for(r):
    reverse = f"{r[2]}: {r[1]} → {r[0]}"
    return [issue for service, issue in reports
            if service == service_name(r) or (service == reverse and issue == "Not accessible")]

def plan(path, begin):
    clock = begin
    found = []
    for r in path:
        issues = issues_for(r)
        found += issues
        clock += r[5] / (45 if who in ("Elderly", "Wheelchair user") else 75)
        clock += r[7] / 2  # average waiting time
        if "Delayed" in issues:
            clock += 10  # assumed delay in minutes
        if not r[8] * 60 <= clock <= r[9] * 60:
            return None  # service not running
        clock += r[3]
    crowd = 20 if who in ("Elderly", "Wheelchair user") else 10
    return {"path": path, "time": round(clock - begin), "fare": sum(r[4] for r in path),
            "walk": sum(r[5] for r in path), "changes": len(path) - 1, "arrive": clock_text(clock),
            "reports": found, "score_time": round(clock - begin) + crowd * found.count("Overcrowded")}

def search(begin):
    journeys = [j for j in (plan(p, begin) for p in find(start, [start], [])) if j]
    if who == "Wheelchair user":
        journeys = [j for j in journeys if all(r[6] for r in j["path"]) and "Not accessible" not in j["reports"]]
    return journeys

rules = {
    "General": (lambda j: j["score_time"] + j["fare"] + 5 * j["changes"], "best balance of time, fare and changes"),
    "Student": (lambda j: (j["fare"], j["score_time"]), "lowest fare"),
    "Elderly": (lambda j: j["score_time"] + j["walk"] / 10 + 20 * j["changes"], "comfort: little walking and few changes"),
    "Wheelchair user": (lambda j: j["score_time"], "all legs step-free"),
    "In a hurry": (lambda j: j["score_time"], "shortest total time"),
}

if st.button("Find journeys"):
    if who is None:
        st.error("Correct your text or select a Traveller category first.")
    elif start == end:
        st.error("Choose two different places.")
    else:
        begin = leave.hour * 60 + leave.minute
        score, reason = rules[who]
        journeys = sorted(search(begin), key=score)[:3]
        if not journeys:
            st.error("No suitable journey at this time.")
            later = next((t for t in range(begin + 30, 1440, 30) if search(t)), None)
            if later is None:
                st.info("No later option today. Try an earlier time or check unavailable transport.")
            else:
                st.info(f"Estimate: try leaving at {clock_text(later)}. Based on service hours, not a timetable.")
        else:
            st.success(f"Recommended for {who}: {reason}")
            st.table([{"Option": i + 1, "Arrive by": j["arrive"], "Minutes": j["time"], "Fare (Rs)": j["fare"],
                       "Walk (m)": j["walk"], "Changes": j["changes"], "Reports": len(j["reports"])}
                      for i, j in enumerate(journeys)])
            for i, j in enumerate(journeys):
                with st.expander(f"Option {i + 1} steps", expanded=(i == 0)):
                    for r in j["path"]:
                        access = "step-free" if r[6] else "not step-free"
                        st.write(f"{service_name(r)} | every {r[7]} min | {access}")
                    if j["reports"]:
                        st.warning("Commuter reports (unverified): " + ", ".join(j["reports"]))
            st.caption("Time includes walking and average waiting.")

st.subheader("Report a problem")
service = st.selectbox("Service", [service_name(r) for r in legs])
issue = st.selectbox("Issue", ["Delayed", "Overcrowded", "Not accessible"])
if st.button("Submit report"):
    run_sql("INSERT INTO reports VALUES (?, ?, datetime('now'))", (service, issue))
    st.success("Report saved. Click Find journeys again to see the effect.")
if st.button("Clear demo reports"):
    run_sql("DELETE FROM reports")
    st.success("All reports cleared.")