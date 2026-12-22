"""Civil-time recurrence, preserving monthly anchors and deterministic DST behavior."""

from calendar import monthrange
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


def occurrence(definition, index):
    start = definition.start_at
    if definition.repeat == "none" and index:
        return None
    if definition.repeat == "monthly":
        month = start.year * 12 + start.month - 1 + index * definition.interval
        year, month = divmod(month, 12)
        if year > 9998:
            return None
        local = start.replace(year=year, month=month + 1, day=min(start.day, monthrange(year, month + 1)[1]))
    else:
        days = index * definition.interval * (7 if definition.repeat == "weekly" else 1)
        try:
            local = start + timedelta(days=days)
        except OverflowError:
            return None
    if definition.until_date and local.date() > definition.until_date:
        return None
    # fold=0 executes once during an overlap; gaps move forward by the DST gap.
    return local.replace(tzinfo=ZoneInfo(definition.timezone), fold=0).astimezone(UTC)


def occurrences(definition, start, end, limit=500):
    """Range [start, end); seek near range start rather than scanning years of history."""
    local = start.astimezone(ZoneInfo(definition.timezone)).replace(tzinfo=None)
    anchor = definition.start_at
    if definition.repeat == "none":
        index = 0
    elif definition.repeat == "monthly":
        index = max(
            0, ((local.year - anchor.year) * 12 + local.month - anchor.month) // definition.interval - 1
        )
    else:
        step = definition.interval * (7 if definition.repeat == "weekly" else 1)
        index = max(0, (local.date() - anchor.date()).days // step - 1)
    values = []
    while len(values) < limit:
        instant = occurrence(definition, index)
        if instant is None or instant >= end:
            break
        if instant >= start:
            values.append(instant)
        if definition.repeat == "none":
            break
        index += 1
    return values


def next_occurrence(definition, after=None):
    if after is None:
        return occurrence(definition, 0)
    return next(
        iter(
            occurrences(
                definition, after + timedelta(microseconds=1), datetime(9999, 1, 1, tzinfo=UTC), limit=1
            )
        ),
        None,
    )
