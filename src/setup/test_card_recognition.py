"""Capture one Pi camera frame, save it, and decode its four regions."""

import argparse
from pathlib import Path

import cv2

from src.cv.card_recognition import (
    CONFIG_PATH,
    capture_frame,
    decode_frame,
    load_config,
    open_camera,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("card_test_capture.jpg"),
        help="where to save the unannotated camera frame",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    camera = open_camera(config)
    try:
        frame = capture_frame(camera, config)
    finally:
        try:
            camera.stop()
        finally:
            camera.close()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(args.output), frame):
        raise OSError(f"Could not save camera frame to {args.output}")

    reading = decode_frame(frame, config)
    brightness = [round(value, 1) for value in reading.brightness]
    print(f"Saved frame: {args.output.resolve()}")
    print(f"Square brightness: {brightness}")
    print(f"Binary: {reading.binary}")
    print(f"Card value: {reading.value if reading.value is not None else 'invalid'}")
    print(f"Decode time: {reading.decode_ms:.3f} ms")
    if reading.value is None:
        raise SystemExit(
            "No valid card was recognized. Check the saved frame, regions, "
            "and thresholds in src/regions.json."
        )


if __name__ == "__main__":
    main()
