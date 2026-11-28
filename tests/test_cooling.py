"""Render the cooling blueprint's templates outside Home Assistant.

Mirrors the heating test harness; the goal is to validate the is_checkout_today
decision and the final condition that gates the turn_off action. HA's
functions, filters and tests are faked; this is not a run in Home Assistant.
Run: python3 tests/test_cooling.py
"""
import ast
import datetime as dt
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import jinja2
import yaml

BP = Path(__file__).resolve().parent.parent / "blueprints/automation/airbloomer/booking_cooling.yaml"
TZ = ZoneInfo("Europe/Rome")


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda l, n: ("!input", l.construct_scalar(n)))
DOC = yaml.load(BP.read_text(), Loader=Loader)
DEFAULTS = {k: v.get("default") for s in DOC["blueprint"]["input"].values() for k, v in s["input"].items()}


def parse(text):
    t = text.strip()
    if t in ("True", "False"):
        return t == "True"
    if t == "None":
        return None
    try:
        return ast.literal_eval(t)
    except Exception:
        return t


def make_env(now, states):
    env = jinja2.Environment(extensions=["jinja2.ext.loopcontrols"])

    def st(entity):
        return states.get(entity, "unknown")

    env.globals.update(now=lambda: now, timedelta=dt.timedelta, states=st)
    env.filters.update(states=st)
    env.tests.update(
        list=lambda v: isinstance(v, list),
    )
    return env


def is_today(now, events, *, inputs=None, states=None, cal_ok_override=None):
    inputs = {
        **DEFAULTS,
        "climate_entities": ["climate.ac"],
        "calendars": ["calendar.c"],
        **(inputs or {}),
    }
    states = {"climate.ac": "cool", "calendar.c": "off", **(states or {})}
    env = make_env(now.replace(tzinfo=TZ), states)
    ctx = {}
    for k, v in DOC["variables"].items():
        if isinstance(v, tuple):
            ctx[k] = inputs[v[1]]
        else:
            ctx[k] = parse(env.from_string(str(v)).render(**ctx))
    ctx["cal"] = {"calendar.c": {"events": events}}
    for step in DOC["actions"]:
        if "variables" in step:
            for k, v in step["variables"].items():
                ctx[k] = parse(env.from_string(str(v)).render(**ctx))
    if cal_ok_override is not None:
        ctx["cal_ok"] = cal_ok_override
    return bool(ctx["cal_ok"]) and bool(ctx["is_checkout_today"])


def T(*a):
    return dt.datetime(*a)


def stay(start, end, title="Guest"):
    return {"summary": title, "start": start, "end": end}


BLOCK = "Airbnb (Not available)"

CASES = [
    # Default: a reservation ending today triggers off.
    ("default: checkout today fires", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-10")], {}, True),
    # Nothing on the calendar.
    ("default: no events, no off", T(2026, 7, 10, 11, 0), [], {}, False),
    # Stay started yesterday, ends tomorrow: no off (guests still here).
    ("default: still occupied", T(2026, 7, 10, 11, 0),
     [stay("2026-07-08", "2026-07-12")], {}, False),
    # Another reservation ends tomorrow: no off today.
    ("default: checkout tomorrow does not fire today", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-11")], {}, False),
    # Block ending today: with default (cool_blocks=false), NOT a checkout.
    ("default: block ending today is skipped", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-10", BLOCK)], {}, False),
    # Block ending today, cool_blocks=true: counted.
    ("cool_blocks on: block ending today fires", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-10", BLOCK)],
     {"inputs": {"cool_blocks": True}}, True),
    # Guest booking + unrelated past block ending today.
    ("default: guest ending today beats irrelevant past block", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-10"), stay("2026-07-01", "2026-07-02", BLOCK)],
     {}, True),
    # Multi-day event where end is "today 00:00 local" (date-only end = next date)
    ("default: date-only event ending today's date", T(2026, 7, 10, 11, 0),
     [stay("2026-07-05", "2026-07-10")], {}, True),
]


def main():
    failed = 0
    for name, now, events, kw, want in CASES:
        try:
            got = is_today(now, events, inputs=kw.get("inputs"), states=kw.get("states"))
        except Exception as e:
            got = f"error: {type(e).__name__}: {e}"
        ok = got == want
        failed += not ok
        print(("ok  " if ok else "FAIL"), name, "->", got, "" if ok else f"(want {want})")
    print(f"{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
