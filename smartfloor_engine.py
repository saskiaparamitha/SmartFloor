"""Core layout logic for SmartFloor.

This is a lightweight, rule-based floorplan generator for educational use.
It creates non-overlapping rectangular room regions inside a rectangular
building footprint, then searches room orders to satisfy as many requested
adjacency preferences as possible.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import log
import random
from typing import Iterable


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    kind: str
    target_area: float


def _aspect_penalty(width: float, depth: float) -> float:
    """Return a penalty that is smallest for a roughly square rectangle."""
    safe_width = max(width, 1e-6)
    safe_depth = max(depth, 1e-6)
    return abs(log(safe_width / safe_depth))


def _partition_in_order(
    ordered_rooms: list[Room],
    width: float,
    depth: float,
) -> dict[str, dict[str, float]]:
    """Recursively split a rectangle into room rectangles.

    The target areas determine the relative area of each room. At every
    recursive step, the cut direction and split point are selected to keep
    the two child regions reasonably proportioned.
    """
    if not ordered_rooms:
        return {}

    result: dict[str, dict[str, float]] = {}

    def recurse(items: list[Room], x: float, y: float, w: float, h: float) -> None:
        if len(items) == 1:
            result[items[0].id] = {"x": x, "y": y, "width": w, "depth": h}
            return

        total_weight = sum(max(room.target_area, 0.1) for room in items)
        best: tuple[float, int, str, float] | None = None

        # Evaluate both vertical and horizontal cuts and every valid split.
        for axis in ("vertical", "horizontal"):
            for split_at in range(1, len(items)):
                first_weight = sum(max(room.target_area, 0.1) for room in items[:split_at])
                ratio = first_weight / total_weight
                ratio = min(max(ratio, 0.12), 0.88)

                if axis == "vertical":
                    first_w, first_h = w * ratio, h
                    second_w, second_h = w * (1.0 - ratio), h
                else:
                    first_w, first_h = w, h * ratio
                    second_w, second_h = w, h * (1.0 - ratio)

                # Slightly prefer balanced groups when geometric scores tie.
                group_balance_penalty = abs(split_at - (len(items) / 2.0)) * 0.025
                geometry_penalty = (
                    _aspect_penalty(first_w, first_h)
                    + _aspect_penalty(second_w, second_h)
                )
                score = geometry_penalty + group_balance_penalty
                candidate = (score, split_at, axis, ratio)
                if best is None or candidate[0] < best[0]:
                    best = candidate

        assert best is not None
        _, split_at, axis, ratio = best
        first_items = items[:split_at]
        second_items = items[split_at:]

        if axis == "vertical":
            first_w = w * ratio
            recurse(first_items, x, y, first_w, h)
            recurse(second_items, x + first_w, y, w - first_w, h)
        else:
            first_h = h * ratio
            recurse(first_items, x, y, w, first_h)
            recurse(second_items, x, y + first_h, w, h - first_h)

    recurse(ordered_rooms, 0.0, 0.0, float(width), float(depth))
    return result



def _room_zone(room: Room) -> str:
    """Return the intended house zone for a room.

    Coordinates use y=0 as the front/main-access side and increasing y toward
    the rear of the building.
    """
    if room.id in {"living", "garage"}:
        return "front"
    if room.id in {"kitchen", "laundry", "storage"}:
        return "back"
    return "middle"


def _partition_by_zones(
    ordered_rooms: list[Room],
    width: float,
    depth: float,
) -> dict[str, dict[str, float]]:
    """Partition the footprint into front, middle, and rear bands.

    Room target areas determine each band's depth. Rooms are then partitioned
    inside their own band, ensuring that front-oriented and service rooms stay
    in the intended part of the house.
    """
    zone_order = ("front", "middle", "back")
    grouped = {zone: [] for zone in zone_order}
    for room in ordered_rooms:
        grouped[_room_zone(room)].append(room)

    total_weight = sum(max(room.target_area, 0.1) for room in ordered_rooms)
    result: dict[str, dict[str, float]] = {}
    current_y = 0.0

    for zone in zone_order:
        zone_rooms = grouped[zone]
        if not zone_rooms:
            continue

        zone_weight = sum(max(room.target_area, 0.1) for room in zone_rooms)
        zone_depth = depth * zone_weight / total_weight
        zone_rectangles = _partition_in_order(zone_rooms, width, zone_depth)

        for room_id, rect in zone_rectangles.items():
            result[room_id] = {
                "x": rect["x"],
                "y": rect["y"] + current_y,
                "width": rect["width"],
                "depth": rect["depth"],
            }

        current_y += zone_depth

    # Correct tiny floating-point drift so the stacked zones end exactly at
    # the rear boundary of the building.
    if result and abs(current_y - depth) > 1e-9:
        drift = depth - current_y
        for rect in result.values():
            if abs((rect["y"] + rect["depth"]) - current_y) <= 1e-8:
                rect["depth"] += drift

    return result

def _shared_edge_length(
    first: dict[str, float],
    second: dict[str, float],
    tolerance: float = 1e-6,
) -> float:
    """Return shared edge length, or zero if rectangles do not touch by an edge."""
    x1, y1 = first["x"], first["y"]
    w1, h1 = first["width"], first["depth"]
    x2, y2 = second["x"], second["y"]
    w2, h2 = second["width"], second["depth"]

    vertical_touch = abs((x1 + w1) - x2) <= tolerance or abs((x2 + w2) - x1) <= tolerance
    if vertical_touch:
        overlap = min(y1 + h1, y2 + h2) - max(y1, y2)
        if overlap > tolerance:
            return overlap

    horizontal_touch = abs((y1 + h1) - y2) <= tolerance or abs((y2 + h2) - y1) <= tolerance
    if horizontal_touch:
        overlap = min(x1 + w1, x2 + w2) - max(x1, x2)
        if overlap > tolerance:
            return overlap

    return 0.0


def _evaluate_layout(
    rooms: list[Room],
    rectangles: dict[str, dict[str, float]],
    preferred_pairs: list[tuple[str, str]],
    building_depth: float,
) -> tuple[float, list[tuple[str, str, float]]]:
    """Score a layout using usable adjacency, room proportions, and soft zoning.

    A pair is considered connected only when it shares at least 0.9 m of wall,
    which is a more practical opening width than a tiny point-like contact.
    """
    matched: list[tuple[str, str, float]] = []
    edge_lengths: list[float] = []
    for first_id, second_id in preferred_pairs:
        if first_id in rectangles and second_id in rectangles:
            shared = _shared_edge_length(rectangles[first_id], rectangles[second_id])
            edge_lengths.append(shared)
            if shared >= 0.9:
                matched.append((first_id, second_id, shared))

    shape_penalty = sum(
        _aspect_penalty(rect["width"], rect["depth"])
        for rect in rectangles.values()
    )

    # Zoning is a preference, not a rigid band. This makes it possible for a
    # room such as the dining room to connect to both the living room and kitchen.
    zone_penalty = 0.0
    safe_depth = max(float(building_depth), 1e-6)
    for room in rooms:
        rect = rectangles[room.id]
        center_y = (rect["y"] + rect["depth"] / 2.0) / safe_depth
        zone = _room_zone(room)
        if zone == "front":
            zone_penalty += max(0.0, center_y - 0.28) ** 2
        elif zone == "back":
            zone_penalty += max(0.0, 0.72 - center_y) ** 2
        else:
            zone_penalty += abs(center_y - 0.50) * 0.18

    usable_edge_score = sum(min(length, 5.0) for length in edge_lengths)
    # First maximize the number of useful connections, then favor wider doors,
    # sensible room proportions, and the intended front/middle/back placement.
    score = (
        len(matched) * 1000.0
        + usable_edge_score * 15.0
        - zone_penalty * 350.0
        - shape_penalty * 2.0
    )
    return score, matched


def _adjacency_guided_order(rooms: list[Room], pairs: list[tuple[str, str]]) -> list[Room]:
    """Build a simple order that places connected room pairs near one another."""
    if not rooms:
        return []
    adjacency: dict[str, set[str]] = {room.id: set() for room in rooms}
    for first, second in pairs:
        if first in adjacency and second in adjacency:
            adjacency[first].add(second)
            adjacency[second].add(first)

    remaining = {room.id: room for room in rooms}
    first_id = max(remaining, key=lambda key: (len(adjacency[key]), -list(remaining).index(key)))
    ordered = [remaining.pop(first_id)]
    while remaining:
        last_id = ordered[-1].id
        candidates = [key for key in remaining if key in adjacency[last_id]]
        if not candidates:
            candidates = list(remaining)
        next_id = max(candidates, key=lambda key: (len(adjacency[key]), -list(remaining).index(key)))
        ordered.append(remaining.pop(next_id))
    return ordered


def generate_floorplan(
    rooms: Iterable[Room],
    width: float,
    depth: float,
    preferred_pairs: Iterable[tuple[str, str]] = (),
    search_iterations: int = 4500,
    seed: int = 42,
) -> dict:
    """Generate a flexible floorplan using deterministic order search.

    The full building footprint is recursively partitioned. Front/middle/back
    room zones are treated as soft positional preferences instead of rigid
    horizontal bands, allowing useful connections such as living-dining-kitchen.
    """
    room_list = list(rooms)
    pair_list = list(preferred_pairs)
    if not room_list:
        raise ValueError("Tambahkan minimal satu ruangan.")
    if width <= 0 or depth <= 0:
        raise ValueError("Ukuran bangunan harus lebih dari nol.")
    if any(room.target_area <= 0 for room in room_list):
        raise ValueError("Luas target setiap ruangan harus lebih dari nol.")

    # Ignore invalid or duplicate preferences safely.
    valid_ids = {room.id for room in room_list}
    clean_pairs: list[tuple[str, str]] = []
    seen_pairs: set[frozenset[str]] = set()
    for first, second in pair_list:
        if first not in valid_ids or second not in valid_ids or first == second:
            continue
        signature = frozenset((first, second))
        if signature not in seen_pairs:
            seen_pairs.add(signature)
            clean_pairs.append((first, second))
    pair_list = clean_pairs

    best_result: dict | None = None
    best_score = float("-inf")
    rng = random.Random(seed)

    # Include a few deterministic starting orders, then explore random orders.
    candidates: list[list[Room]] = [
        room_list[:],
        list(reversed(room_list)),
        _adjacency_guided_order(room_list, pair_list),
        sorted(room_list, key=lambda room: (0 if _room_zone(room) == "front" else 1 if _room_zone(room) == "middle" else 2, room.id)),
        sorted(room_list, key=lambda room: (0 if _room_zone(room) == "back" else 1 if _room_zone(room) == "middle" else 2, room.id)),
    ]

    for _ in range(max(0, search_iterations)):
        shuffled = room_list[:]
        rng.shuffle(shuffled)
        candidates.append(shuffled)

    seen_orders: set[tuple[str, ...]] = set()
    for order in candidates:
        signature = tuple(room.id for room in order)
        if signature in seen_orders:
            continue
        seen_orders.add(signature)

        rectangles = _partition_in_order(order, width, depth)
        score, matched = _evaluate_layout(room_list, rectangles, pair_list, depth)
        if score > best_score:
            best_score = score
            best_result = {
                "rectangles": rectangles,
                "matched_pairs": matched,
                "score": score,
                "room_order": list(signature),
            }

    assert best_result is not None
    matched_pairs = best_result["matched_pairs"]
    matched_keys = {(first, second) for first, second, _ in matched_pairs}
    matched_keys |= {(second, first) for first, second, _ in matched_pairs}
    final_rectangles = best_result["rectangles"]

    unmatched = []
    for first, second in pair_list:
        if (first, second) not in matched_keys:
            shared = _shared_edge_length(final_rectangles[first], final_rectangles[second])
            unmatched.append((first, second, shared))

    room_outputs = []
    for room in room_list:
        rect = final_rectangles[room.id]
        room_outputs.append(
            {
                "id": room.id,
                "name": room.name,
                "kind": room.kind,
                "zone": _room_zone(room),
                "target_area": room.target_area,
                "x": rect["x"],
                "y": rect["y"],
                "width": rect["width"],
                "depth": rect["depth"],
                "actual_area": rect["width"] * rect["depth"],
            }
        )

    return {
        "building_width": float(width),
        "building_depth": float(depth),
        "building_area": float(width) * float(depth),
        "rooms": room_outputs,
        "preferred_count": len(pair_list),
        "matched_count": len(matched_pairs),
        "matched_pairs": [
            {"room_a": first, "room_b": second, "shared_edge_m": length}
            for first, second, length in matched_pairs
        ],
        "unmatched_pairs": [
            {"room_a": first, "room_b": second, "shared_edge_m": length}
            for first, second, length in unmatched
        ],
        "method": "Global recursive rectangular partitioning with soft front-middle-back zoning and adjacency-aware search",
        "min_connection_width_m": 0.9,
        "zone_policy": "soft_preference",
    }

