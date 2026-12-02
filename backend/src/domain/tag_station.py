"""Reconcile each donation point's paper-tag dialect with the approved vocabulary.

A donation point uses its own paper tag names (at most :data:`MAX_VOCAB`). The
central station issues the same number of approved words. Garments observed with
both label sets ("double-signed records") let us fit a one-to-one correspondence.
Every bijection that leaves the largest number of garments with identical label
sets on both sides is retained; downstream matching must hold under *all* of them.
"""
from itertools import permutations
import re

MAX_VOCAB = 8
_TAG_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class TagStationError(ValueError):
    """Raised when station vocabularies or records violate the contract."""


def _split_tags(raw):
    """Split a dot-delimited tag string, deduplicating and rejecting bad names."""
    if raw == "none" or raw == "":
        return frozenset()
    parts = raw.split(".")
    if "none" in parts or any(not _TAG_RE.fullmatch(part) for part in parts):
        raise TagStationError("Use dot-delimited tag names or the single value 'none'.")
    return frozenset(parts)


def validate_vocabulary(local_vocab, central_vocab):
    """Return the two vocabularies as sorted tuples after contract checks."""
    local = tuple(sorted(local_vocab))
    central = tuple(sorted(central_vocab))
    if not local:
        raise TagStationError("A tag station needs at least one paper tag.")
    if len(local) > MAX_VOCAB or len(central) > MAX_VOCAB:
        raise TagStationError(f"A station supports at most {MAX_VOCAB} tag names per side.")
    if len(set(local)) != len(local_vocab) or len(set(central)) != len(central_vocab):
        raise TagStationError("Tag names must be unique within each vocabulary.")
    if len(local) != len(central):
        raise TagStationError("The central station must issue the same number of approved words.")
    if any(not _TAG_RE.fullmatch(name) for name in local + central):
        raise TagStationError("Tag names must match [a-z][a-z0-9_]*.")
    return local, central


def parse_record(local_tags, central_tags, local_vocab, central_vocab):
    """Validate one double-signed garment against the station vocabularies."""
    local_seen = _split_tags(local_tags)
    central_seen = _split_tags(central_tags)
    unknown_local = local_seen - set(local_vocab)
    unknown_central = central_seen - set(central_vocab)
    if unknown_local:
        raise TagStationError(f"Local tag outside the station vocabulary: {sorted(unknown_local)}.")
    if unknown_central:
        raise TagStationError(f"Approved tag outside the issued vocabulary: {sorted(unknown_central)}.")
    return local_seen, central_seen


def _score(mapping, records):
    """Count garments whose two label sets become exactly identical."""
    total = 0
    for local_seen, central_seen in records:
        mapped = frozenset(mapping.get(tag) for tag in local_seen if tag in mapping)
        if mapped == central_seen:
            total += 1
    return total


def fit_mappings(records, local_vocab, central_vocab):
    """Return every best one-to-one mapping and the number of garments it matches.

    A mapping is a tuple of ``(local_tag, approved_tag)`` pairs. All bijections
    attaining the maximum number of exactly-matching double-signed garments are
    kept and returned in lexicographic order for deterministic output.
    """
    local, central = validate_vocabulary(local_vocab, central_vocab)
    best_score = -1
    best = []
    for order in permutations(central):
        mapping = dict(zip(local, order))
        score = _score(mapping, records)
        if score > best_score:
            best_score = score
            best = [tuple(sorted(mapping.items()))]
        elif score == best_score:
            best.append(tuple(sorted(mapping.items())))
    return {
        "matched_garments": best_score,
        "record_count": len(records),
        "mappings": sorted(set(best)),
    }


def _as_mapping(pairs):
    return dict(pairs)


def eligible_under_all(local_tags, required_central, fit):
    """True when the garment satisfies the required approved tags for every best mapping.

    ``local_tags`` is the garment's station tag set, ``required_central`` the
    requisition's required approved-tag set. A garment or request referencing a
    tag outside the station vocabularies is never eligible.
    """
    if not fit["mappings"]:
        return False
    required = frozenset(required_central)
    local = frozenset(local_tags)
    local_known = set()
    for pairs in fit["mappings"]:
        local_known.update(local_tag for local_tag, _ in pairs)
    central_known = set()
    for pairs in fit["mappings"]:
        central_known.update(approved for _, approved in pairs)
    if required - central_known or local - local_known:
        return False
    for pairs in fit["mappings"]:
        mapping = _as_mapping(pairs)
        mapped = frozenset(mapping[tag] for tag in local if tag in mapping)
        if not required <= mapped:
            return False
    return True
