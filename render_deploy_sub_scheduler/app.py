
from flask import Flask, render_template, request, redirect, url_for, flash
import pandas as pd
from datetime import datetime
from pathlib import Path
import random

app = Flask(__name__)
app.secret_key = "sub-secret-v2"
DATA_DIR = Path(__file__).parent / "data"

def normalize_list(s):
    if pd.isna(s) or not str(s).strip():
        return set()
    return set([x.strip() for x in str(s).split(";") if x.strip()])

def load_core():
    teachers = pd.read_csv(DATA_DIR / "teachers.csv", dtype=str).fillna("")
    if "max_daily_subs" in teachers.columns:
        teachers["max_daily_subs"] = teachers["max_daily_subs"].apply(lambda x: int(x) if str(x).strip().isdigit() else 2)
    else:
        teachers["max_daily_subs"] = 2
    if "priority" in teachers.columns:
        teachers["priority"] = teachers["priority"].apply(lambda x: int(x) if str(x).strip().isdigit() else 2)
    else:
        teachers["priority"] = 2
    teachers["subjects_set"] = teachers["subjects"].apply(normalize_list)
    teachers["can_cover_set"] = teachers["can_cover"].apply(normalize_list)

    timetable = pd.read_csv(DATA_DIR / "timetable.csv")
    presence_path = DATA_DIR / "presence.csv"
    presence = pd.read_csv(presence_path, dtype=str).fillna("") if presence_path.exists() else pd.DataFrame(columns=["date","teacher_id","present"])

    constraints_path = DATA_DIR / "constraints.csv"
    constraints = pd.read_csv(constraints_path) if constraints_path.exists() else None

    availability = pd.read_csv(DATA_DIR / "availability.csv", dtype=str).fillna("")
    availability["period"] = availability["period"].astype(int)
    availability["day_of_week"] = availability["day_of_week"].astype(int)

    return teachers, timetable, presence, constraints, availability

def weekday_from_date(date_str):
    return datetime.strptime(date_str, "%Y-%m-%d").weekday()  # Mon=0

def build_busy_index(tt_day):
    busy = {}
    for _, r in tt_day.iterrows():
        busy.setdefault(str(r["teacher_id"]), set()).add(int(r["period"]))
    return busy

def unavailable_from_constraints(constraints, dow):
    blocked = set()
    if constraints is None:
        return blocked
    for _, r in constraints.iterrows():
        try:
            if int(r["day_of_week"]) == dow:
                blocked.add((str(r["teacher_id"]), int(r["period"])))
        except:
            continue
    return blocked

def choose_sub(teachers, presence_today, busy_idx, blocked_set, period, subject, counters, availability_set):
    candidates = []
    for _, t in teachers.iterrows():
        tid = str(t.teacher_id)
        # gate with persistent availability set for that (dow, period)
        if availability_set is not None and tid not in availability_set:
            continue
        if presence_today.get(tid, "Y") != "Y":
            continue
        if period in busy_idx.get(tid, set()):
            continue
        if (tid, period) in blocked_set:
            continue
        if counters.get(tid, 0) >= int(t.max_daily_subs):
            continue
        cover = t.can_cover_set
        can_exact = subject in cover
        can_any = "כללי" in cover or "Any" in cover
        if not (can_exact or can_any):
            continue
        subs_today = counters.get(tid, 0)
        priority = int(t.priority)
        consecutive_penalty = 0
        if (period-1) in busy_idx.get(tid, set()): consecutive_penalty += 5
        if (period+1) in busy_idx.get(tid, set()): consecutive_penalty += 5
        score = subs_today*100 + priority*10 + consecutive_penalty + random.random()
        candidates.append((score, tid, can_exact, can_any))
    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], -(1 if x[2] else 0), -(1 if x[3] else 0)))
    return candidates[0][1]

@app.route("/", methods=["GET", "POST"])
def availability_editor():
    teachers, timetable, presence, constraints, availability = load_core()
    teachers_list = teachers[["teacher_id","teacher_name"]].to_dict(orient="records")
    max_period = max(availability["period"].max(), 8)
    days = [
        {"idx":0, "name":"שני"},
        {"idx":1, "name":"שלישי"},
        {"idx":2, "name":"רביעי"},
        {"idx":3, "name":"חמישי"},
        {"idx":4, "name":"שישי"},
    ]
    periods = list(range(1, max_period+1))

    if request.method == "POST":
        # Save availability matrix
        rows = []
        for d in days:
            dow = d["idx"]
            for p in periods:
                key = f"cell_{dow}_{p}"
                tids = request.form.get(key, "")
                rows.append({"day_of_week": dow, "period": p, "available_teacher_ids": tids})
        out_df = pd.DataFrame(rows)
        out_df.to_csv(DATA_DIR / "availability.csv", index=False, encoding="utf-8-sig")
        flash("הזמינות נשמרה בהצלחה.", "success")
        return redirect(url_for("availability_editor"))

    # Build current selections map
    avail_map = {}
    for _, r in availability.iterrows():
        tids = [x.strip() for x in str(r["available_teacher_ids"]).split(",") if x.strip()]
        avail_map[(int(r["day_of_week"]), int(r["period"]))] = tids

    return render_template("availability.html",
                           teachers=teachers_list,
                           days=days, periods=periods,
                           avail_map=avail_map)

@app.route("/plan", methods=["GET", "POST"])
def plan():
    teachers, timetable, presence, constraints, availability = load_core()
    teachers_list = teachers.to_dict(orient="records")

    if request.method == "POST":
        date_str = request.form.get("date")
        absent = request.form.getlist("absent")
        dow = weekday_from_date(date_str)
        tt_day = timetable[timetable["day_of_week"] == dow].copy().sort_values(["period","class_name"])

        # presence map
        pres_map = {}
        pres_day = presence[presence["date"] == date_str]
        for _, r in pres_day.iterrows():
            pres_map[str(r["teacher_id"])] = r["present"].strip().upper()

        busy_idx = build_busy_index(tt_day)
        blocked_set = unavailable_from_constraints(constraints, dow)

        # availability set per period from persistent table
        availability = availability.copy()
        availability = availability[availability["day_of_week"] == dow]
        avail_dict = {}
        for _, r in availability.iterrows():
            tids = [x.strip() for x in str(r["available_teacher_ids"]).split(",") if x.strip()]
            avail_dict[int(r["period"])] = set(tids)

        counters = {}
        assignments = []
        to_cover = tt_day[tt_day["teacher_id"].isin(absent)]

        for _, r in to_cover.iterrows():
            p = int(r["period"]); subj = str(r["subject"]); cls = str(r["class_name"]); room = str(r.get("room","")); miss = str(r["teacher_id"])
            avail_set = avail_dict.get(p, set())
            sub_tid = choose_sub(teachers, pres_map, busy_idx, blocked_set, p, subj, counters, avail_set)
            if sub_tid is None:
                assignments.append([date_str,p,cls,subj,room,miss,"","", "לא נמצא מורה מחליף"])
                continue
            counters[sub_tid] = counters.get(sub_tid,0) + 1
            busy_idx.setdefault(sub_tid,set()).add(p)
            sub_name = teachers[teachers["teacher_id"]==sub_tid].iloc[0]["teacher_name"]
            assignments.append([date_str,p,cls,subj,room,miss,sub_tid,sub_name,""])

        out_df = pd.DataFrame(assignments, columns=["date","period","class_name","subject","room","absent_teacher_id","sub_teacher_id","sub_teacher_name","note"])
        return render_template("result.html", date=date_str, table=out_df.to_dict(orient="records"))

    return render_template("plan.html", teachers=teachers_list)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=7861, debug=True)
