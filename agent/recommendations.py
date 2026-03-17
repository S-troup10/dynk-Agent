"""
DYNK Agent - Recommendations & Learning Engine
Analyses local purchase history to surface proactive suggestions.

Patterns detected:
  - time_of_day: "orders lunch around 12:30 on weekdays"
  - day_of_week: "orders groceries on Sundays"
  - retailer_habit: "usually orders from DoorDash on Friday evenings"
  - reorder_cycle: "reorders coffee beans every ~14 days"
  - category_preference: "prefers Amazon for electronics, Instacart for groceries"
"""

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Optional

from agent import memory

logger = logging.getLogger("dynk.recommendations")

# How confident a pattern must be before we suggest it
CONFIDENCE_THRESHOLD = 0.55

# Window in minutes around a usual order time to consider "on schedule"
TIME_WINDOW_MINUTES = 45


# ── Pattern Detection ─────────────────────────────────────────────────────────

def analyse_purchase_history() -> list[dict]:
    """
    Run all pattern detectors over purchase history.
    Returns a list of detected patterns with confidence scores.
    Persists new/updated patterns to memory.
    """
    purchases = memory.get_purchase_history(limit=200)
    if len(purchases) < 3:
        return []  # Not enough data yet

    detected = []
    detected += _detect_time_patterns(purchases)
    detected += _detect_reorder_cycles(purchases)
    detected += _detect_retailer_preferences(purchases)
    detected += _detect_day_of_week_patterns(purchases)

    # Persist to DB
    for pattern in detected:
        memory.save_pattern(
            pattern_type=pattern["type"],
            pattern_data=pattern["data"],
            confidence=pattern["confidence"],
        )

    return detected


def _parse_ts(ts_str: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts_str)
    except Exception:
        return None


def _detect_time_patterns(purchases: list[dict]) -> list[dict]:
    """
    Detect consistent ordering times. E.g. "orders food around noon on weekdays".
    Groups by retailer category and looks for clustering in hour-of-day.
    """
    patterns = []
    food_retailers = {"doordash", "uber eats", "ubereats"}
    grocery_retailers = {"instacart"}

    for category, keywords in [("food", food_retailers), ("grocery", grocery_retailers), ("product", None)]:
        times = []
        for p in purchases:
            retailer = p.get("retailer", "").lower()
            if keywords and not any(k in retailer for k in keywords):
                if category != "product":
                    continue
            ts = _parse_ts(p.get("timestamp", ""))
            if ts:
                times.append(ts.hour + ts.minute / 60)

        if len(times) < 3:
            continue

        avg_time = sum(times) / len(times)
        variance = sum((t - avg_time) ** 2 for t in times) / len(times)

        # Low variance = consistent ordering time
        if variance < 2.0:
            hour = int(avg_time)
            minute = int((avg_time - hour) * 60)
            time_label = _format_time(hour, minute)
            period = _time_period(hour)
            confidence = max(0.5, min(0.95, 1.0 - variance / 4.0))

            patterns.append({
                "type": "time_of_day",
                "data": {
                    "category": category,
                    "avg_hour": avg_time,
                    "time_label": time_label,
                    "period": period,
                    "sample_count": len(times),
                },
                "confidence": round(confidence, 2),
                "summary": f"You usually order {category} around {time_label}",
            })

    return patterns


def _detect_day_of_week_patterns(purchases: list[dict]) -> list[dict]:
    """Detect which days of the week have consistent ordering."""
    patterns = []
    day_counts = Counter()
    total = 0

    for p in purchases:
        ts = _parse_ts(p.get("timestamp", ""))
        if ts:
            day_counts[ts.weekday()] += 1
            total += 1

    if total < 5:
        return []

    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    for day_idx, count in day_counts.items():
        freq = count / (total / 7)  # Relative to average
        if freq > 1.5 and count >= 3:
            confidence = min(0.9, 0.5 + freq * 0.15)
            patterns.append({
                "type": "day_of_week",
                "data": {
                    "day": days[day_idx],
                    "day_index": day_idx,
                    "relative_frequency": round(freq, 2),
                    "count": count,
                },
                "confidence": round(confidence, 2),
                "summary": f"You order more on {days[day_idx]}s",
            })

    return patterns


def _detect_reorder_cycles(purchases: list[dict]) -> list[dict]:
    """
    Detect items that get reordered on a cycle.
    Groups by item name similarity and measures gap between orders.
    """
    patterns = []

    # Group by retailer+rough item name
    groups = defaultdict(list)
    for p in purchases:
        key = f"{p.get('retailer','').lower()}::{_normalise_item(p.get('item', ''))}"
        ts = _parse_ts(p.get("timestamp", ""))
        if ts:
            groups[key].append(ts)

    for key, timestamps in groups.items():
        if len(timestamps) < 2:
            continue
        timestamps.sort()
        gaps = [(timestamps[i+1] - timestamps[i]).days for i in range(len(timestamps)-1)]
        if not gaps:
            continue
        avg_gap = sum(gaps) / len(gaps)
        variance = sum((g - avg_gap) ** 2 for g in gaps) / len(gaps)

        # Only flag if cycle is somewhat consistent (low variance relative to gap)
        if avg_gap > 1 and variance < (avg_gap * 0.8) ** 2:
            last_order = timestamps[-1]
            next_expected = last_order + timedelta(days=avg_gap)
            days_until = (next_expected - datetime.utcnow()).days
            confidence = min(0.9, 0.5 + len(timestamps) * 0.1)
            retailer, item = key.split("::", 1)

            patterns.append({
                "type": "reorder_cycle",
                "data": {
                    "item": item,
                    "retailer": retailer,
                    "avg_gap_days": round(avg_gap, 1),
                    "last_order": last_order.isoformat(),
                    "next_expected": next_expected.isoformat(),
                    "days_until_reorder": days_until,
                },
                "confidence": round(confidence, 2),
                "summary": f"You reorder {item} every ~{round(avg_gap)} days",
            })

    return patterns


def _detect_retailer_preferences(purchases: list[dict]) -> list[dict]:
    """Detect which retailers the user favours for different categories."""
    patterns = []
    food_keywords = {"food", "pizza", "burger", "sushi", "restaurant", "lunch", "dinner"}
    grocery_keywords = {"milk", "eggs", "bread", "produce", "grocery", "groceries"}

    retailer_by_category = defaultdict(list)
    for p in purchases:
        item = p.get("item", "").lower()
        retailer = p.get("retailer", "")
        if any(k in item for k in food_keywords):
            retailer_by_category["food"].append(retailer)
        elif any(k in item for k in grocery_keywords):
            retailer_by_category["grocery"].append(retailer)
        else:
            retailer_by_category["product"].append(retailer)

    for category, retailers in retailer_by_category.items():
        if len(retailers) < 3:
            continue
        top = Counter(retailers).most_common(1)[0]
        top_retailer, count = top
        freq = count / len(retailers)
        if freq > 0.5:
            patterns.append({
                "type": "retailer_preference",
                "data": {
                    "category": category,
                    "preferred_retailer": top_retailer,
                    "frequency": round(freq, 2),
                },
                "confidence": round(min(0.9, freq), 2),
                "summary": f"You prefer {top_retailer} for {category}",
            })

    return patterns


# ── Proactive Suggestions ─────────────────────────────────────────────────────

def get_proactive_suggestions(current_time: Optional[datetime] = None) -> list[dict]:
    """
    Given the current time (defaults to now), return actionable suggestions
    based on detected patterns that are relevant right now.
    """
    now = current_time or datetime.utcnow()
    patterns = memory.get_patterns()
    suggestions = []

    for p in patterns:
        if p.get("confidence", 0) < CONFIDENCE_THRESHOLD:
            continue
        data = p.get("pattern_data", {})
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except Exception:
                continue

        ptype = p.get("pattern_type", "")

        if ptype == "time_of_day":
            suggestion = _check_time_suggestion(data, now)
            if suggestion:
                suggestions.append(suggestion)

        elif ptype == "reorder_cycle":
            suggestion = _check_reorder_suggestion(data)
            if suggestion:
                suggestions.append(suggestion)

        elif ptype == "day_of_week":
            suggestion = _check_day_suggestion(data, now)
            if suggestion:
                suggestions.append(suggestion)

    # Deduplicate and cap at 3
    seen = set()
    unique = []
    for s in suggestions:
        key = s.get("query", s.get("message", ""))
        if key not in seen:
            seen.add(key)
            unique.append(s)

    return unique[:3]


def _check_time_suggestion(data: dict, now: datetime) -> Optional[dict]:
    avg_hour = data.get("avg_hour", -1)
    if avg_hour < 0:
        return None
    current_hour = now.hour + now.minute / 60
    diff = abs(current_hour - avg_hour)
    window = TIME_WINDOW_MINUTES / 60

    if diff > window:
        return None

    category = data.get("category", "food")
    time_label = data.get("time_label", "now")
    return {
        "type": "time_suggestion",
        "message": f"It's around {time_label} — want me to order your usual {category}?",
        "query": f"order {category}",
        "icon": "🕐",
    }


def _check_reorder_suggestion(data: dict) -> Optional[dict]:
    days_until = data.get("days_until_reorder", 999)
    if days_until > 2 or days_until < -7:
        return None
    item = data.get("item", "item")
    retailer = data.get("retailer", "")
    retailer_str = f" from {retailer}" if retailer else ""
    if days_until <= 0:
        msg = f"You're due to reorder {item}{retailer_str} — want me to find it?"
    else:
        msg = f"You usually reorder {item}{retailer_str} soon — want me to search?"
    return {
        "type": "reorder_suggestion",
        "message": msg,
        "query": f"find {item}",
        "icon": "🔄",
    }


def _check_day_suggestion(data: dict, now: datetime) -> Optional[dict]:
    if data.get("day_index") != now.weekday():
        return None
    day = data.get("day", "today")
    return {
        "type": "day_suggestion",
        "message": f"It's {day} — you usually order more today. Anything I can find for you?",
        "query": None,
        "icon": "📅",
    }


def get_context_for_llm() -> str:
    """
    Returns a brief text block injected into the LLM context so it knows
    about the user's habits when giving advice.
    """
    patterns = memory.get_patterns()
    if not patterns:
        return ""

    lines = ["User habits detected from local purchase history:"]
    for p in patterns[:5]:
        if p.get("confidence", 0) < CONFIDENCE_THRESHOLD:
            continue
        data = p.get("pattern_data", {})
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except Exception:
                continue
        ptype = p.get("pattern_type", "")

        if ptype == "time_of_day":
            lines.append(f"- Orders {data.get('category')} around {data.get('time_label')}")
        elif ptype == "reorder_cycle":
            lines.append(f"- Reorders {data.get('item')} every ~{data.get('avg_gap_days')} days")
        elif ptype == "retailer_preference":
            lines.append(f"- Prefers {data.get('preferred_retailer')} for {data.get('category')}")
        elif ptype == "day_of_week":
            lines.append(f"- Orders more on {data.get('day')}s")

    return "\n".join(lines) if len(lines) > 1 else ""


# ── Helpers ────────────────────────────────────────────────────────────────────

def _format_time(hour: int, minute: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h = hour if hour <= 12 else hour - 12
    if h == 0:
        h = 12
    return f"{h}:{minute:02d} {suffix}"


def _time_period(hour: int) -> str:
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "lunch"
    if 14 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def _normalise_item(item: str) -> str:
    """Reduce item name to a simpler key for grouping reorders."""
    stop_words = {"the", "a", "an", "premium", "standard", "pro", "edition", "model", "-", "—"}
    words = [w.lower() for w in item.split() if w.lower() not in stop_words]
    return " ".join(words[:3])  # First 3 meaningful words
