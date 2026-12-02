#!/usr/bin/env python3
"""Group guarded primal solver logs into solves and extract cumulative CL samples.

One guarded solve can span several native ``solvePrimal`` invocations: the
Python boundary re-invokes the solver from its in-memory state while a CL stop
is not acceptable (post/primal_stopping.py). The native loop numbers its
iterations from 1 in every invocation, so a printed ``Time = n`` is not a
position in the solve. This module restores that position (the cumulative
iteration), keeps each solve's invocations together and never lets a
continuation chain absorb a different solve.

Pure parsing; no solver, mesh or file access.
"""

from __future__ import annotations

import json
import math
import re

from primal_stopping import CONTINUE_PREFIX, GUARD_PREFIX

LOOP_START = re.compile(r"(?m)^Starting time loop\s*$")
SOLVE_START = re.compile(r"(?m)^Running Primal Solver\s+(\d+)")
TIME_LINE = re.compile(r"^Time = (.*)$")
CL_LINE = re.compile(r"\bCL:\s*(\S+)\s+final:\s*(\S+)(?:\s+std:\s*(\S+)\s+slope:\s*(\S+))?")
CD_LINE = re.compile(r"^CD:\s*(\S+)")


def number(text):
    """Float of a printed token; NaN when it is missing or unparseable."""
    try:
        return float(str(text).rstrip(",;"))
    except (TypeError, ValueError):
        return float("nan")


def _json_after(text, prefix):
    matches = re.findall(r"(?m)^" + re.escape(prefix) + r"(.+)$", text)
    if not matches:
        return None
    try:
        record = json.loads(matches[-1])
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def invocation_samples(text):
    """(iteration, CL, relative std, relative slope, CD) per printed iteration of one invocation.

    The stop block repeats the final iteration's CL line; the later print wins.
    std/slope are the solver's own rolling statistics (NaN in logs that do not
    print them); CD is the drag printed in the same block (NaN when absent).
    Iteration is the invocation-local ``Time``.
    """
    rows, index = [], {}
    iteration = None
    nan = float("nan")
    for line in text.splitlines():
        match = TIME_LINE.match(line)
        if match:
            value = number(match.group(1))
            iteration = value if math.isfinite(value) else None
        for found in CL_LINE.finditer(line):
            row = (iteration, number(found.group(1)),
                   number(found.group(3)) if found.group(3) else nan,
                   number(found.group(4)) if found.group(4) else nan, nan)
            if iteration is not None and iteration in index:
                rows[index[iteration]] = row
            else:
                if iteration is not None:
                    index[iteration] = len(rows)
                rows.append(row)
        cd = CD_LINE.match(line)
        if cd and rows and rows[-1][0] == iteration:
            rows[-1] = rows[-1][:4] + (number(cd.group(1)),)
    return rows


def solve_groups(log_text):
    """Split a log into solves; each carries its invocations and cumulative samples.

    Every group has ``text`` (its invocations concatenated, as the report
    parsers expect), ``invocations`` (local last iteration, continuation
    record, sample count), ``solve_index`` (the ``Running Primal Solver n``
    counter when it is printed), ``complete`` (its last invocation ended
    without asking for a continuation) and ``samples``, a list of
    ``(cumulative_iteration, CL, std, slope, invocation, CD)`` with ``invocation``
    1-based and ``cumulative_iteration`` NaN when no offset can be established.
    ``offset_source`` is ``single_invocation``, ``continuation_records`` or
    ``segment_last_iterations`` (older logs without cumulative records).
    """
    segments = LOOP_START.split(log_text)
    if len(segments) == 1:
        # No loop marker (hand-made or truncated log): the whole text is one invocation.
        segments = ["", log_text]
    previous = segments[0]
    groups, current = [], None
    for text in segments[1:]:
        new_solves = SOLVE_START.findall(previous)
        # A chain continues only while the previous invocation asked for it and no
        # new solve was announced in between.
        if current is not None and current["open"] and not new_solves:
            current["segments"].append(text)
        else:
            if current is not None:
                groups.append(current)
            current = {"segments": [text], "open": False,
                       "solve_index": int(new_solves[-1]) if new_solves else None}
        tail = text.rsplit(GUARD_PREFIX, 1)[-1]
        current["open"] = CONTINUE_PREFIX in tail
        previous = text
    if current is not None:
        groups.append(current)

    result = []
    for group in groups:
        offset, invocations, samples, sources = 0.0, [], [], set()
        count = len(group["segments"])
        for number_, text in enumerate(group["segments"], 1):
            continuation = _json_after(text.rsplit(GUARD_PREFIX, 1)[-1], CONTINUE_PREFIX)
            local = invocation_samples(text)
            for iteration, cl, std, slope, cd in local:
                position = offset + iteration if iteration is not None else float("nan")
                samples.append((position, cl, std, slope, number_, cd))
            last_local = max((r[0] for r in local if r[0] is not None), default=0.0)
            invocations.append({"invocation": number_, "last_iteration": last_local,
                                "samples": len(local), "continuation": continuation})
            cumulative = continuation.get("cumulative_iterations") if continuation else None
            if isinstance(cumulative, (int, float)) and math.isfinite(cumulative):
                offset = float(cumulative)
                kind = "continuation_records"
            else:
                offset += last_local
                kind = "segment_last_iterations"
            if number_ < count:  # only the offsets that a later invocation actually uses
                sources.add(kind)
        if len(group["segments"]) == 1:
            source = "single_invocation"
        else:
            source = "continuation_records" if sources == {"continuation_records"} else "segment_last_iterations"
        result.append({
            "solve_index": group["solve_index"],
            "text": "\n".join(group["segments"]),
            "invocations": invocations,
            "complete": not group["open"],
            "offset_source": source,
            "samples": samples,
        })
    return result
