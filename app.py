from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from itertools import combinations
from textwrap import fill
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.patches import Arc, Rectangle
import streamlit as st

from smartfloor_engine import Room, generate_floorplan


st.set_page_config(
    page_title="SmartFloor | Generator Denah Rumah 2D",
    page_icon="🏡",
    layout="wide",
)

ROOM_CATALOG: dict[str, dict[str, Any]] = {
    "living": {"name": "Ruang Tamu", "kind": "publik", "area": 18.0},
    "dining": {"name": "Ruang Makan", "kind": "publik", "area": 9.0},
    "kitchen": {"name": "Dapur", "kind": "servis", "area": 9.0},
    "master": {"name": "Kamar Tidur Utama", "kind": "privat", "area": 14.0},
    "bedroom": {"name": "Kamar Tidur", "kind": "privat", "area": 10.0},
    "bathroom": {"name": "Kamar Mandi", "kind": "servis", "area": 4.0},
    "hall": {"name": "Koridor", "kind": "sirkulasi", "area": 5.0},
    "office": {"name": "Ruang Kerja", "kind": "privat", "area": 8.0},
    "laundry": {"name": "Area Cuci", "kind": "servis", "area": 4.0},
    "garage": {"name": "Garasi", "kind": "servis", "area": 18.0},
    "storage": {"name": "Gudang", "kind": "servis", "area": 3.0},
}

ROOM_COLORS = {
    "publik": "#CFE8F3",
    "privat": "#E7D8F5",
    "servis": "#F8E1C8",
    "sirkulasi": "#DDEBD5",
}


def build_rooms(config: dict[str, Any]) -> list[Room]:
    rooms: list[Room] = []

    def add(room_id: str, name: str, kind: str, area: float) -> None:
        rooms.append(Room(id=room_id, name=name, kind=kind, target_area=float(area)))

    if config["include_living"]:
        meta = ROOM_CATALOG["living"]
        add("living", meta["name"], meta["kind"], meta["area"])
    if config["include_dining"]:
        meta = ROOM_CATALOG["dining"]
        add("dining", meta["name"], meta["kind"], meta["area"])
    if config["include_kitchen"]:
        meta = ROOM_CATALOG["kitchen"]
        add("kitchen", meta["name"], meta["kind"], meta["area"])

    bedroom_count = config["bedroom_count"]
    if bedroom_count >= 1:
        meta = ROOM_CATALOG["master"]
        add("master_bedroom", meta["name"], meta["kind"], meta["area"])
        for index in range(2, bedroom_count + 1):
            meta = ROOM_CATALOG["bedroom"]
            add(f"bedroom_{index}", f"{meta['name']} {index}", meta["kind"], meta["area"])

    for index in range(1, config["bathroom_count"] + 1):
        meta = ROOM_CATALOG["bathroom"]
        suffix = f" {index}" if config["bathroom_count"] > 1 else ""
        add(f"bathroom_{index}", f"{meta['name']}{suffix}", meta["kind"], meta["area"])

    for key, enabled in (
        ("hall", config["include_hall"]),
        ("office", config["include_office"]),
        ("laundry", config["include_laundry"]),
        ("garage", config["include_garage"]),
        ("storage", config["include_storage"]),
    ):
        if enabled:
            meta = ROOM_CATALOG[key]
            add(key, meta["name"], meta["kind"], meta["area"])

    return rooms


def make_adjacency_options(rooms: list[Room]) -> tuple[list[str], dict[str, tuple[str, str]]]:
    by_id = {room.id: room for room in rooms}
    candidates = [
        ("living", "dining"),
        ("living", "garage"),
        ("dining", "kitchen"),
        ("living", "hall"),
        ("master_bedroom", "bathroom_1"),
        ("bedroom_2", "bathroom_1"),
        ("hall", "master_bedroom"),
        ("kitchen", "laundry"),
        ("kitchen", "storage"),
        ("laundry", "storage"),
        ("garage", "hall"),
        ("office", "hall"),
    ]
    options: list[str] = []
    mapping: dict[str, tuple[str, str]] = {}
    for first, second in candidates:
        if first in by_id and second in by_id:
            label = f"{by_id[first].name} ↔ {by_id[second].name}"
            options.append(label)
            mapping[label] = (first, second)

    # Add convenient options for any additional bedrooms and bathrooms.
    for room in rooms:
        if room.id.startswith("bedroom_") and "bathroom_1" in by_id:
            pair = (room.id, "bathroom_1")
            label = f"{by_id[pair[0]].name} ↔ {by_id[pair[1]].name}"
            if label not in mapping:
                options.append(label)
                mapping[label] = pair
    return options, mapping


def _shared_wall(first: dict[str, Any], second: dict[str, Any]):
    """Return shared wall orientation, coordinate, and overlap range."""
    tolerance = 1e-6
    x1, y1 = first["x"], first["y"]
    w1, h1 = first["width"], first["depth"]
    x2, y2 = second["x"], second["y"]
    w2, h2 = second["width"], second["depth"]

    if abs((x1 + w1) - x2) <= tolerance:
        low, high = max(y1, y2), min(y1 + h1, y2 + h2)
        if high - low > tolerance:
            return "vertical", x1 + w1, low, high
    if abs((x2 + w2) - x1) <= tolerance:
        low, high = max(y1, y2), min(y1 + h1, y2 + h2)
        if high - low > tolerance:
            return "vertical", x1, low, high
    if abs((y1 + h1) - y2) <= tolerance:
        low, high = max(x1, x2), min(x1 + w1, x2 + w2)
        if high - low > tolerance:
            return "horizontal", y1 + h1, low, high
    if abs((y2 + h2) - y1) <= tolerance:
        low, high = max(x1, x2), min(x1 + w1, x2 + w2)
        if high - low > tolerance:
            return "horizontal", y1, low, high
    return None


def _select_door_connections(rooms: list[dict[str, Any]], result: dict[str, Any]):
    """Select a small set of openings that keeps the room graph connected.

    Preferred adjacencies and corridor connections are drawn first. The
    remaining rooms are linked with a maximum-shared-wall spanning tree.
    """
    room_by_id = {room["id"]: room for room in rooms}
    preferred = {
        frozenset((pair["room_a"], pair["room_b"]))
        for pair in result.get("matched_pairs", [])
    }
    edges = []
    for first, second in combinations(rooms, 2):
        wall = _shared_wall(first, second)
        if wall is None:
            continue
        length = wall[3] - wall[2]
        if length < result.get("min_connection_width_m", 0.9):
            continue
        key = frozenset((first["id"], second["id"]))
        is_preferred = key in preferred
        touches_hall = first["id"] == "hall" or second["id"] == "hall"
        priority = 2 if is_preferred else 1 if touches_hall else 0
        edges.append((priority, length, first, second, wall))

    edges.sort(key=lambda item: (-item[0], -item[1]))
    parent = {room_id: room_id for room_id in room_by_id}

    def find(value: str) -> str:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    selected = []
    selected_keys = set()
    # Add preferred and corridor links even if they make a cycle.
    for priority, length, first, second, wall in edges:
        if priority > 0:
            key = frozenset((first["id"], second["id"]))
            if key not in selected_keys:
                selected.append(wall)
                selected_keys.add(key)
                root_a, root_b = find(first["id"]), find(second["id"])
                if root_a != root_b:
                    parent[root_b] = root_a

    # Complete the connection graph with the longest available shared edges.
    for priority, length, first, second, wall in edges:
        key = frozenset((first["id"], second["id"]))
        root_a, root_b = find(first["id"]), find(second["id"])
        if root_a != root_b:
            selected.append(wall)
            selected_keys.add(key)
            parent[root_b] = root_a

    return selected


def _draw_internal_door(ax, wall, min_opening: float = 0.9) -> None:
    """Draw a clean wall opening and a simple door-leaf marker."""
    if wall is None:
        return
    orientation, coordinate, low, high = wall
    shared_length = high - low
    if shared_length < min_opening:
        return
    door_width = min(0.90, shared_length * 0.52)
    # Put the opening closer to one end of the shared wall, away from room labels.
    start = low + (shared_length - door_width) * 0.04
    stop = start + door_width
    wall_color = "#34443A"

    if orientation == "vertical":
        ax.plot([coordinate, coordinate], [start, stop], color="white", linewidth=7.0,
                solid_capstyle="butt", zorder=7)
        ax.plot([coordinate, coordinate + door_width * 0.72], [start, start],
                color=wall_color, linewidth=1.6, zorder=8)
    else:
        ax.plot([start, stop], [coordinate, coordinate], color="white", linewidth=7.0,
                solid_capstyle="butt", zorder=7)
        ax.plot([start, start], [coordinate, coordinate + door_width * 0.72],
                color=wall_color, linewidth=1.6, zorder=8)


def draw_floorplan(result: dict[str, Any]):
    width = result["building_width"]
    depth = result["building_depth"]
    rooms = result["rooms"]

    figure_height = max(6.0, min(8.0, 6.0 * depth / max(width, 1.0)))
    fig, ax = plt.subplots(figsize=(5.5, figure_height))
    ax.set_facecolor("#FBFCF9")

    # Road and front-yard access are drawn first, behind the building.
    road_y = -2.8
    road_height = 1.25
    ax.add_patch(Rectangle((-0.5, road_y), width + 1.0, road_height,
                           facecolor="#E7EAEC", edgecolor="none", zorder=0))
    ax.plot([-0.25, width + 0.25], [road_y + road_height / 2] * 2,
            color="#FFFFFF", linewidth=1.5, linestyle=(0, (7, 5)), zorder=1)

    # Room fills and walls.
    for room in rooms:
        x, y = room["x"], room["y"]
        room_w, room_d = room["width"], room["depth"]
        color = ROOM_COLORS.get(room["kind"], "#EAEAEA")
        patch = Rectangle(
            (x, y), room_w, room_d,
            facecolor=color,
            edgecolor="#45564B",
            linewidth=1.8,
            zorder=2,
        )
        ax.add_patch(patch)

        wrap_width = max(7, min(16, int(room_w * 3.2)))
        label = fill(room["name"], width=wrap_width)
        min_side = min(room_w, room_d)
        font_size = 8.0 if min_side >= 2.8 else 5.5 if min_side < 2.2 else 6.0
        center_x, center_y = x + room_w / 2, y + room_d / 2
        ax.text(center_x, center_y + 0.14, label, ha="center", va="center",
                fontsize=font_size, fontweight="bold", color="#26352D", zorder=4)
        ax.text(center_x, center_y - 0.35, f"{room['actual_area']:.1f} m²",
                ha="center", va="center", fontsize=max(5.8, font_size - 1.2),
                color="#405047", zorder=4)

    # Draw a clear, minimal set of door symbols: selected preferences,
    # corridor links, and enough additional doors to keep all rooms connected.
    for wall in _select_door_connections(rooms, result):
        _draw_internal_door(ax, wall, min_opening=result.get("min_connection_width_m", 0.9))

    # Outer building wall.
    ax.add_patch(Rectangle((0, 0), width, depth, fill=False,
                           edgecolor="#26352D", linewidth=3.0, zorder=6))

    # Main pedestrian entrance: prefer the living room on the front facade.
    front_rooms = [room for room in rooms if room["y"] <= 1e-6]
    living_front = next((room for room in front_rooms if room["id"] == "living"), None)
    if living_front is None:
        living_front = next((room for room in front_rooms if room["id"] != "garage"), None)
    if living_front is not None:
        entrance_x = living_front["x"] + living_front["width"] * 0.55
        door_width = min(1.05, living_front["width"] * 0.35)
        left = entrance_x - door_width / 2
        ax.plot([left, left + door_width], [0, 0], color="white", linewidth=9,
                solid_capstyle="butt", zorder=9)
        ax.plot([left, left], [0, door_width], color="#34443A", linewidth=1.7, zorder=10)
        ax.add_patch(Arc((left, 0), 2 * door_width, 2 * door_width,
                         theta1=0, theta2=90, edgecolor="#34443A", linewidth=1.0, zorder=10))
        ax.plot([entrance_x, entrance_x], [-1.55, -0.12], color="#648B73",
                linestyle=(0, (3, 3)), linewidth=1.8, zorder=3)
        ax.text(entrance_x, -0.48, "PINTU UTAMA", ha="center", va="center",
                fontsize=7.5, fontweight="bold", color="#405047", zorder=10)

    # Vehicle access at the garage frontage.
    garage_front = next((room for room in front_rooms if room["id"] == "garage"), None)
    if garage_front is not None:
        garage_center = garage_front["x"] + garage_front["width"] / 2
        gate_width = min(2.8, garage_front["width"] * 0.62)
        gate_left = garage_center - gate_width / 2
        ax.plot([gate_left, gate_left + gate_width], [0, 0], color="white", linewidth=9,
                solid_capstyle="butt", zorder=9)
        ax.plot([gate_left, gate_left + gate_width], [0.22, 0.22], color="#64746A",
                linewidth=1.5, zorder=9)
        ax.plot([garage_center, garage_center], [-1.55, -0.15], color="#7D8A82",
                linestyle=(0, (3, 3)), linewidth=1.7, zorder=3)
        ax.text(garage_center, -0.48, "AKSES GARASI", ha="center", va="center",
                fontsize=7.2, fontweight="bold", color="#405047", zorder=10)

    # Draw a dashed circulation guide through the corridor, if selected.
    hall = next((room for room in rooms if room["id"] == "hall"), None)
    if hall is not None:
        if hall["width"] >= hall["depth"]:
            y_mid = hall["y"] + hall["depth"] / 2
            ax.annotate("", xy=(hall["x"] + hall["width"] - 0.25, y_mid),
                        xytext=(hall["x"] + 0.25, y_mid),
                        arrowprops={"arrowstyle": "->", "lw": 1.5,
                                    "linestyle": "--", "color": "#648B73"}, zorder=9)
        else:
            x_mid = hall["x"] + hall["width"] / 2
            ax.annotate("", xy=(x_mid, hall["y"] + hall["depth"] - 0.25),
                        xytext=(x_mid, hall["y"] + 0.25),
                        arrowprops={"arrowstyle": "->", "lw": 1.5,
                                    "linestyle": "--", "color": "#648B73"}, zorder=9)

    ax.text(width / 2, depth + 0.48, "AREA BELAKANG", ha="center", va="center",
            fontsize=9, fontweight="bold", color="#52665A")
    ax.text(width / 2, -3.28, "JALAN / AKSES DEPAN", ha="center", va="center",
            fontsize=9, fontweight="bold", color="#52665A")
    ax.set_xlim(-0.65, width + 0.65)
    ax.set_ylim(-3.65, depth + 1.15)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("Lebar bangunan (meter)", labelpad=8)
    ax.set_ylabel("Panjang bangunan (meter)")
    ax.set_title("SmartFloor – Denah Rumah 2D", fontsize=15, fontweight="bold", pad=14)
    ax.grid(True, linestyle="--", linewidth=0.35, alpha=0.18, zorder=1)
    fig.tight_layout()
    return fig

def build_export_json(config: dict[str, Any], result: dict[str, Any]) -> bytes:
    payload = {
        "project": "SmartFloor",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "inspiration": "Unified Vector Floorplan Generation via Markup Representation (CVPR 2026)",
        "method": result["method"],
        "building": {
            "width_m": result["building_width"],
            "depth_m": result["building_depth"],
            "area_m2": result["building_area"],
        },
        "rooms": result["rooms"],
        "preferred_adjacencies": result["matched_pairs"],
        "unsatisfied_adjacencies": result["unmatched_pairs"],
        "notes": [
            "SmartFloor is an educational conceptual layout generator.",
            "It does not validate building regulations, structural safety, ventilation, plumbing, fire escape, or architectural construction requirements.",
            "Door openings and front access are illustrative symbols; they are not construction drawings.",
            "The building footprint is partitioned into room rectangles; wall thickness, exact door hardware, window placement, and outdoor setbacks are not modelled.",
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


# Custom dashboard styling. Streamlit's deploy button is hidden for a cleaner local app.
st.markdown(
    """
    <style>
    .stApp { background: #F7F8F4; }
    [data-testid="stAppDeployButton"], .stDeployButton { display: none !important; }
    header[data-testid="stHeader"] { background: rgba(247,248,244,0.92); }
    .block-container { padding-top: 1.25rem; padding-bottom: 2.5rem; }
    [data-testid="stSidebar"] { background: #EAF0E9; }
    [data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
    [data-testid="stSidebar"] [data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(255,255,255,0.68);
        border: 1px solid #D8E3D8;
        border-radius: 14px;
        padding: 0.45rem 0.65rem;
    }
    .sf-page-head {
        display: flex; align-items: center; gap: 14px;
        padding: 0.25rem 0 1rem 0;
        border-bottom: 1px solid #E0E7DE;
        margin-bottom: 1rem;
    }
    .sf-logo {
        width: 48px; height: 48px; border-radius: 14px;
        background: #E2ECE2; display: flex; align-items: center;
        justify-content: center; font-size: 25px;
    }
    .sf-page-head h1 {
        font-size: 1.75rem; line-height: 1.15; margin: 0;
        color: #26352D; font-weight: 750;
    }
    .sf-page-head p { margin: 4px 0 0 0; color: #68776D; font-size: 0.9rem; }
    .sf-version {
        text-align: right; color: #6D7B70; font-size: 0.75rem;
        padding-top: 0.25rem;
    }
    .sf-sidebar-brand { padding: 0.2rem 0 0.75rem 0; }
    .sf-sidebar-brand strong { font-size: 1.1rem; color: #26352D; }
    .sf-sidebar-brand span { display:block; color:#738078; font-size:0.78rem; margin-top:3px; }
    .sf-card-title { color:#52665A; font-weight:700; font-size:0.92rem; margin:0 0 0.55rem 0; }
    .stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {
        border-radius: 10px; font-weight: 650; min-height: 42px;
    }
    [data-testid="stMetric"] {
        background: #FFFFFF; border: 1px solid #E1E8DF;
        border-radius: 13px; padding: 12px 14px;
    }
    [data-testid="stMetricLabel"] { color: #68776D; }
    [data-testid="stMetricValue"] { color: #26352D; font-size: 1.45rem; }
    div[data-testid="stDataFrame"] { border: 1px solid #E1E8DF; border-radius: 12px; overflow: hidden; }
    </style>
    """,
    unsafe_allow_html=True,
)

# Main application header, placed before metrics and results.
head_left, head_right = st.columns([5, 1])
with head_left:
    st.markdown(
        """
        <div class="sf-page-head">
            <div class="sf-logo">🏡</div>
            <div>
                <h1>SmartFloor</h1>
                <p>Design Your Dream Home, Smarter · 2D House Floorplan Generator</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
# with head_right:
#     st.markdown('<div class="sf-version">CONCEPT DESIGN<br>LOCAL APP</div>', unsafe_allow_html=True)

with st.sidebar:
    # st.markdown(
    #     '<div class="sf-sidebar-brand"><strong>🏡 SmartFloor</strong><span>Atur kebutuhan denah rumah</span></div>',
    #     unsafe_allow_html=True,
    # )

    with st.form("smartfloor_form"):
        # Card 1: building dimensions.
        with st.container(border=True):
            st.markdown('<div class="sf-card-title">1. Ukuran Bangunan</div>', unsafe_allow_html=True)
            col_a, col_b = st.columns(2)
            with col_a:
                building_width = st.number_input(
                    "Lebar (meter)", min_value=5.0, max_value=30.0,
                    value=12.0, step=0.5,
                )
            with col_b:
                building_depth = st.number_input(
                    "Panjang (meter)", min_value=5.0, max_value=30.0,
                    value=10.0, step=0.5,
                )

        # Card 2: room requirements, visually separated from dimensions.
        with st.container(border=True):
            st.markdown('<div class="sf-card-title">2. Pilih Ruangan</div>', unsafe_allow_html=True)
            bedroom_count = st.number_input(
                "Jumlah kamar tidur", min_value=1, max_value=6, value=3, step=1,
            )
            bathroom_count = st.number_input(
                "Jumlah kamar mandi", min_value=1, max_value=4, value=2, step=1,
            )
            room_col_a, room_col_b = st.columns(2)
            with room_col_a:
                include_living = st.checkbox("Ruang tamu", value=True)
                include_kitchen = st.checkbox("Dapur", value=True)
                include_office = st.checkbox("Ruang kerja", value=False)
                include_garage = st.checkbox("Garasi", value=False)
            with room_col_b:
                include_dining = st.checkbox("Ruang makan", value=True)
                include_hall = st.checkbox("Koridor", value=True)
                include_laundry = st.checkbox("Area cuci", value=False)
                include_storage = st.checkbox("Gudang", value=False)

        submitted = st.form_submit_button(
            "Buat Denah", type="primary", use_container_width=True,
        )

if submitted:
    config = {
        "bedroom_count": int(bedroom_count),
        "bathroom_count": int(bathroom_count),
        "include_living": include_living,
        "include_dining": include_dining,
        "include_kitchen": include_kitchen,
        "include_hall": include_hall,
        "include_office": include_office,
        "include_laundry": include_laundry,
        "include_garage": include_garage,
        "include_storage": include_storage,
    }
    rooms = build_rooms(config)
    if len(rooms) < 2:
        st.error("Pilih minimal dua ruangan agar denah dapat dibuat.")
        st.stop()
    if len(rooms) > 18:
        st.error("Versi ini dibatasi maksimal 18 ruangan agar tata letak dan label tetap terbaca.")
        st.stop()

    adjacency_options, adjacency_mapping = make_adjacency_options(rooms)
    st.session_state["pending_config"] = {
        "building_width": float(building_width),
        "building_depth": float(building_depth),
        "rooms": rooms,
        "adjacency_options": adjacency_options,
        "adjacency_mapping": adjacency_mapping,
    }
    st.session_state["show_adjacency"] = True
    st.session_state.pop("floorplan_result", None)
    st.session_state.pop("floorplan_config", None)
    st.session_state.pop("adjacency_select", None)

if st.session_state.get("show_adjacency") and "pending_config" in st.session_state:
    pending = st.session_state["pending_config"]
    with st.container(border=True):
        st.markdown("### 3. Atur Keterhubungan Ruangan")
        st.caption(
            "Pilih pasangan ruangan yang diharapkan berbatasan langsung. "
            "SmartFloor akan mencari layout dengan bukaan antar-ruangan yang cukup lebar."
        )
        default_preferences = {
            "Ruang Tamu ↔ Ruang Makan",
            "Ruang Tamu ↔ Garasi",
            "Ruang Makan ↔ Dapur",
            "Dapur ↔ Area Cuci",
            "Dapur ↔ Gudang",
            "Area Cuci ↔ Gudang",
        }
        selected_labels = st.multiselect(
            "Ruangan yang sebaiknya berdekatan",
            options=pending["adjacency_options"],
            default=[label for label in pending["adjacency_options"] if label in default_preferences],
            key="adjacency_select",
        )
        if st.button("Generate Layout Final", type="primary", use_container_width=True):
            preferred_pairs = [pending["adjacency_mapping"][label] for label in selected_labels]
            try:
                search_iterations = 6500 if len(pending["rooms"]) <= 12 else 3200
                with st.spinner("SmartFloor sedang mencari susunan ruangan terbaik..."):
                    result = generate_floorplan(
                        pending["rooms"],
                        pending["building_width"],
                        pending["building_depth"],
                        preferred_pairs=preferred_pairs,
                        search_iterations=search_iterations,
                    )
                st.session_state["floorplan_result"] = result
                st.session_state["floorplan_config"] = {
                    "building_width": pending["building_width"],
                    "building_depth": pending["building_depth"],
                    "selected_adjacencies": selected_labels,
                }
            except Exception as error:
                st.error(f"Denah gagal dibuat: {error}")

if "floorplan_result" not in st.session_state:
    if not st.session_state.get("show_adjacency"):
        st.info(
            "Mulai dari panel di sebelah kiri: atur ukuran bangunan dan pilih ruangan, "
            "lalu klik **Buat Denah**."
        )
    st.markdown("#### Tentang SmartFloor")
    st.write(
        "SmartFloor menyusun denah konseptual menggunakan algoritma pembagian "
        "persegi panjang, preferensi posisi depan–tengah–belakang, dan pencarian "
        "keterhubungan antar-ruangan."
    )
else:
    result = st.session_state["floorplan_result"]
    config = st.session_state.get("floorplan_config", {})
    st.markdown("## Hasil Denah")

    with st.container(border=True):
        metric_a, metric_b = st.columns(2)
        metric_a.metric("Luas bangunan", f"{result['building_area']:.1f} m²")
        metric_b.metric("Jumlah ruangan", len(result["rooms"]))
        metric_c, metric_d = st.columns(2)
        metric_c.metric("Preferensi terpenuhi", f"{result['matched_count']}/{result['preferred_count']}")
        metric_d.metric("Ukuran bangunan", f"{result['building_width']:g} × {result['building_depth']:g} m")

    with st.container(border=True):
        st.markdown("### Preview Denah 2D")
        st.caption("Sisi depan menghadap jalan. Celah pada dinding menunjukkan akses pintu antar-ruangan.")
        fig = draw_floorplan(result)
        col_left, col_center, col_right = st.columns([1, 3, 1])
        with col_center:
            st.pyplot(fig, use_container_width=True)
        png_buffer = io.BytesIO()
        fig.savefig(png_buffer, format="png", dpi=220, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        png_buffer.seek(0)

        json_bytes = build_export_json(config, result)
        dl_col1, dl_col2 = st.columns(2)
        with dl_col1:
            st.download_button(
                "⬇️ Download Denah (PNG)", data=png_buffer,
                file_name="smartfloor_denah.png", mime="image/png",
                use_container_width=True,
            )
        with dl_col2:
            st.download_button(
                "⬇️ Download Data Denah (JSON)", data=json_bytes,
                file_name="smartfloor_data.json", mime="application/json",
                use_container_width=True,
            )

    details_col, connection_col = st.columns([1.05, 0.95])
    with details_col:
        st.markdown("### Detail Ruangan")
        table_data = [
            {
                "Ruangan": room["name"],
                "Zona": {"front": "Depan", "middle": "Tengah", "back": "Belakang"}.get(room.get("zone", "middle"), "Tengah"),
                "Luas (m²)": round(room["actual_area"], 2),
                "Lebar (m)": round(room["width"], 2),
                "Panjang (m)": round(room["depth"], 2),
            }
            for room in result["rooms"]
        ]
        st.dataframe(table_data, use_container_width=True, hide_index=True)

    with connection_col:
        st.markdown("### Pemeriksaan Keterhubungan")
        if result["preferred_count"] == 0:
            st.info("Belum ada preferensi keterhubungan yang dipilih.")
        elif result["matched_count"] == result["preferred_count"]:
            st.success("Semua preferensi memiliki bukaan yang cukup untuk akses antar-ruangan.")
        else:
            st.warning(
                f"{result['matched_count']} dari {result['preferred_count']} preferensi terpenuhi. "
                "Pasangan yang belum terpenuhi membutuhkan sisi bersama minimal 0,9 meter."
            )

        room_names = {room["id"]: room["name"] for room in result["rooms"]}
        connection_rows = []
        for pair in result["matched_pairs"]:
            connection_rows.append({
                "Pasangan": f"{room_names[pair['room_a']]} ↔ {room_names[pair['room_b']]}",
                "Status": "Terpenuhi",
                "Sisi bersama (m)": round(pair["shared_edge_m"], 2),
            })
        for pair in result["unmatched_pairs"]:
            connection_rows.append({
                "Pasangan": f"{room_names[pair['room_a']]} ↔ {room_names[pair['room_b']]}",
                "Status": "Belum terpenuhi",
                "Sisi bersama (m)": round(pair["shared_edge_m"], 2),
            })
        if connection_rows:
            st.dataframe(connection_rows, use_container_width=True, hide_index=True)

    st.caption(
        "Catatan: SmartFloor merupakan prototipe edukasi untuk rancangan konseptual. "
        "Simbol jalan, pintu, dan jalur sirkulasi hanya ilustrasi. Hasil belum memeriksa "
        "ketebalan dinding, posisi jendela, ventilasi, struktur, instalasi, aturan bangunan, "
        "maupun kebutuhan keselamatan."
    )

