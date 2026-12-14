"""JSON for conversation state. Plain JSON turns tuples into lists and cannot hold sets, dates or dicts keyed by
tuples, all of which the flows use, so those are written with a small tag and restored exactly."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime

from didbaan.util import S

TAG = "__t"


def _enc(o):
    if isinstance(o, S):
        return {TAG: "S", "v": str(o)}
    if isinstance(o, tuple):
        return {TAG: "tuple", "v": [_enc(x) for x in o]}
    if isinstance(o, (set, frozenset)):
        return {TAG: "set", "v": [_enc(x) for x in sorted(o, key=repr)]}
    if isinstance(o, datetime):
        return {TAG: "datetime", "v": o.isoformat()}
    if isinstance(o, date):
        return {TAG: "date", "v": o.isoformat()}
    if isinstance(o, bytes):
        return {TAG: "bytes", "v": o.hex()}
    if isinstance(o, Counter):
        return {TAG: "counter", "v": [[_enc(k), v] for k, v in o.items()]}
    if isinstance(o, defaultdict) and o.default_factory is Counter:
        return {TAG: "ddcounter", "v": [[_enc(k), _enc(v)] for k, v in o.items()]}
    if isinstance(o, dict):
        if all(isinstance(k, str) and k != TAG for k in o):
            return {k: _enc(v) for k, v in o.items()}
        return {TAG: "dict", "v": [[_enc(k), _enc(v)] for k, v in o.items()]}
    if isinstance(o, list):
        return [_enc(x) for x in o]
    return o


def _dec(o):
    if isinstance(o, list):
        return [_dec(x) for x in o]
    if isinstance(o, dict):
        t = o.get(TAG)
        if t is None:
            return {k: _dec(v) for k, v in o.items()}
        v = o["v"]
        if t == "S":
            return S(v)
        if t == "tuple":
            return tuple(_dec(x) for x in v)
        if t == "set":
            return {_dec(x) for x in v}
        if t == "datetime":
            return datetime.fromisoformat(v)
        if t == "date":
            return date.fromisoformat(v)
        if t == "bytes":
            return bytes.fromhex(v)
        if t == "counter":
            return Counter({_dec(k): x for k, x in v})
        if t == "ddcounter":
            d = defaultdict(Counter)
            for k, x in v:
                d[_dec(k)] = _dec(x)
            return d
        if t == "dict":
            return {_dec(k): _dec(x) for k, x in v}
        raise ValueError(f"unknown tag {t}")
    return o


def dumps(data) -> str:
    return json.dumps(_enc(data), ensure_ascii=False, separators=(",", ":"))


def loads(text: str):
    return _dec(json.loads(text))
