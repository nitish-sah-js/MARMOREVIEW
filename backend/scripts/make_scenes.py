"""Render the synthetic "furnished" sample rooms (samples/rooms/scene_*.jpg).

They are ray-cast with tests/synthetic.py `Scene` (flat-coloured boxes, not real
photos): useful to exercise the scan end to end and for timing, but no substitute for
real furnished-room photos.

    cd backend && .venv/Scripts/python scripts/make_scenes.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from tests.synthetic import Scene  # noqa: E402

OUT = BACKEND.parent / "samples" / "rooms"

SCENES = {
    # Living room: back + left wall, ceiling, sofa, cabinet, rug.
    "scene_living.jpg": dict(f=1200.0, size=(1600, 1200), pitch_deg=12, yaw_deg=25, side_wall_x=-2200.0,
                             ceiling_y=-1300.0, obj=(-2100.0, -1300.0, 3200.0, 4400.0, 600.0),
                             rug=(-700.0, 700.0, 2200.0, 3200.0)),
    # Kitchen: counter in front of the back wall, side wall, ceiling, a stool.
    "scene_kitchen.jpg": dict(f=1200.0, size=(1600, 1200), pitch_deg=10, yaw_deg=30, side_wall_x=-2000.0,
                              ceiling_y=-1300.0, counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0),
                              obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0)),
    # Phone portrait: looking down at the floor, rug and a chest of drawers.
    "scene_portrait.jpg": dict(f=1250.0, size=(1200, 1600), pitch_deg=22, roll_deg=2, yaw_deg=-15,
                               side_wall_x=1800.0, wall_z=4200.0, obj=(900.0, 1700.0, 3000.0, 3600.0, 500.0),
                               rug=(-600.0, 400.0, 1800.0, 2800.0)),
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, kw in SCENES.items():
        cv2.imwrite(str(OUT / name), Scene(**kw).image, [cv2.IMWRITE_JPEG_QUALITY, 92])
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
