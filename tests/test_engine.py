import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smartfloor_engine import Room, generate_floorplan, _shared_edge_length


class SmartFloorEngineTests(unittest.TestCase):
    def sample_rooms(self):
        return [
            Room("living", "Ruang Tamu", "publik", 18),
            Room("dining", "Ruang Makan", "publik", 9),
            Room("kitchen", "Dapur", "servis", 9),
            Room("bed", "Kamar Tidur", "privat", 12),
        ]

    def test_generated_rooms_fill_building_area(self):
        result = generate_floorplan(
            self.sample_rooms(), 12, 10, [("living", "dining")], search_iterations=30
        )
        total = sum(room["actual_area"] for room in result["rooms"])
        self.assertTrue(math.isclose(total, 120.0, rel_tol=1e-8, abs_tol=1e-8))

    def test_all_rooms_are_inside_building_bounds(self):
        result = generate_floorplan(self.sample_rooms(), 12, 10, search_iterations=20)
        for room in result["rooms"]:
            self.assertGreaterEqual(room["x"], -1e-8)
            self.assertGreaterEqual(room["y"], -1e-8)
            self.assertLessEqual(room["x"] + room["width"], 12 + 1e-8)
            self.assertLessEqual(room["y"] + room["depth"], 10 + 1e-8)
            self.assertGreater(room["width"], 0)
            self.assertGreater(room["depth"], 0)

    def test_rooms_do_not_overlap_with_positive_area(self):
        result = generate_floorplan(self.sample_rooms(), 12, 10, search_iterations=20)
        rooms = result["rooms"]
        for index, first in enumerate(rooms):
            for second in rooms[index + 1:]:
                overlap_w = min(
                    first["x"] + first["width"], second["x"] + second["width"]
                ) - max(first["x"], second["x"])
                overlap_h = min(
                    first["y"] + first["depth"], second["y"] + second["depth"]
                ) - max(first["y"], second["y"])
                self.assertFalse(overlap_w > 1e-7 and overlap_h > 1e-7)

    def test_shared_edge_detection(self):
        first = {"x": 0.0, "y": 0.0, "width": 4.0, "depth": 5.0}
        second = {"x": 4.0, "y": 0.0, "width": 3.0, "depth": 5.0}
        self.assertTrue(math.isclose(_shared_edge_length(first, second), 5.0))

    def test_front_and_back_rooms_follow_house_zones(self):
        rooms = [
            Room("living", "Ruang Tamu", "publik", 18),
            Room("garage", "Garasi", "servis", 18),
            Room("dining", "Ruang Makan", "publik", 9),
            Room("bed", "Kamar Tidur", "privat", 12),
            Room("kitchen", "Dapur", "servis", 9),
            Room("laundry", "Area Cuci", "servis", 4),
            Room("storage", "Gudang", "servis", 3),
        ]
        result = generate_floorplan(rooms, 10, 15, search_iterations=30)
        by_id = {room["id"]: room for room in result["rooms"]}

        front_ids = ("living", "garage")
        back_ids = ("kitchen", "laundry", "storage")
        self.assertTrue(all(by_id[room_id]["zone"] == "front" for room_id in front_ids))
        self.assertTrue(all(by_id[room_id]["zone"] == "back" for room_id in back_ids))

        total_target = sum(room.target_area for room in rooms)
        front_target = sum(room.target_area for room in rooms if room.id in front_ids)
        back_target = sum(room.target_area for room in rooms if room.id in back_ids)
        front_band_end = 15 * front_target / total_target
        back_band_start = 15 * (1 - back_target / total_target)

        for room_id in front_ids:
            room = by_id[room_id]
            self.assertLessEqual(room["y"] + room["depth"], front_band_end + 1e-7)
        for room_id in back_ids:
            room = by_id[room_id]
            self.assertGreaterEqual(room["y"], back_band_start - 1e-7)

    def test_invalid_dimensions_raise_error(self):
        with self.assertRaises(ValueError):
            generate_floorplan(self.sample_rooms(), 0, 10)


if __name__ == "__main__":
    unittest.main()
