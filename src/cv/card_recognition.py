"""Fast four-region optical card reader for Raspberry Pi / Picamera2."""
import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2

CONFIG_PATH = Path(__file__).resolve().parents[1] / 'regions.json'
DEFAULT_IMAGE_PATH = Path(__file__).resolve().parents[2] / 'images' / 'eight.jpg'
REGION_NAMES = ('top_left', 'top_right', 'bottom_left', 'bottom_right')


def frame_size(config):
    c = config['camera']
    return c['width'], c['height']


def validate_region(region, width, height):
    if not isinstance(region, dict):
        raise ValueError(
            'Missing region. Run python3 -m src.setup.test_vision first.'
        )
    x, y, w, h = (region.get(k) for k in ('x', 'y', 'w', 'h'))
    if any(type(v) is not int for v in (x, y, w, h)):
        raise ValueError('Region coordinates must be integers.')
    if x < 0 or y < 0 or w < 1 or h < 1 or x+w > width or y+h > height:
        raise ValueError(f'Region outside image: {region}')
    return x, y, w, h


def validate_config(config, require_regions=True):
    c = config['camera']
    if any(type(c[k]) is not int or c[k] <= 0 for k in ('width', 'height')):
        raise ValueError('Camera width and height must be positive integers.')
    if not 0 <= config['black_threshold'] < config['white_threshold'] <= 255:
        raise ValueError('Thresholds must satisfy 0 <= black < white <= 255.')
    if require_regions:
        w, h = frame_size(config)
        for name in REGION_NAMES:
            validate_region(config['regions'].get(name), w, h)
    return config


def load_config(path=CONFIG_PATH, require_regions=True):
    with open(path, encoding='utf-8') as f:
        return validate_config(json.load(f), require_regions)


def save_config(config, path=CONFIG_PATH):
    validate_config(config)
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(config, indent=4) + '\n', encoding='utf-8')
    temp.replace(path)


def open_camera(config):
    # Import here so decoding and image tests also work on a normal computer.
    from picamera2 import Picamera2

    c = config['camera']
    camera = Picamera2()
    try:
        # Picamera2 RGB888 yields B,G,R byte order for OpenCV.
        settings = camera.create_video_configuration(
            main={'size': (c['width'], c['height']), 'format': 'RGB888'},
            buffer_count=3, queue=False,
        )
        camera.configure(settings)
        controls = {'FrameRate': float(c['fps'])}
        if c['exposure_us'] is not None:
            controls.update(AeEnable=False, ExposureTime=int(c['exposure_us']),
                            AnalogueGain=float(c['analogue_gain']))
        else:
            controls['AeEnable'] = True
        if c['colour_gains'] is not None:
            controls.update(AwbEnable=False, ColourGains=tuple(c['colour_gains']))
        else:
            controls['AwbEnable'] = True
        camera.set_controls(controls)
        camera.start()
        # Only at startup, never between individual cards.
        time.sleep(float(c['warmup_seconds']))
        return camera
    except BaseException:
        camera.close()
        raise


def capture_frame(camera, config):
    return camera.capture_array('main')


def sample_brightness(frame, region):
    x, y, w, h = validate_region(region, frame.shape[1], frame.shape[0])
    roi = frame[y:y+h, x:x+w]
    # Average just the small ROI, then calculate grayscale from channel means.
    # Grayscale conversion is linear; no full-frame conversion is necessary.
    b, g, r, _ = cv2.mean(roi)
    if frame.ndim == 2 or frame.shape[2] == 1:
        return b
    return 0.114*b + 0.587*g + 0.299*r


def classify(brightness, config):
    if brightness <= config['black_threshold']:
        return '0'
    if brightness >= config['white_threshold']:
        return '1'
    return '?'


@dataclass(frozen=True)
class Reading:
    binary: str
    brightness: tuple
    value: Optional[int]
    decode_ms: float


def decode_frame(frame, config):
    start = time.perf_counter()
    expected_w, expected_h = frame_size(config)
    if frame.shape[:2] != (expected_h, expected_w):
        raise ValueError(f'Unexpected frame shape: {frame.shape}; recalibrate camera.')
    brightness = tuple(sample_brightness(frame, config['regions'][name])
                       for name in REGION_NAMES)
    binary = ''.join(classify(b, config) for b in brightness)
    number = int(binary, 2) if '?' not in binary else None
    value = number if number is not None and 1 <= number <= 10 else None
    return Reading(binary, brightness, value, (time.perf_counter()-start)*1000)


class CardRecognitionError(RuntimeError):
    pass


class CardReader:
    """Create once at game startup; reuse read_card() for every card."""
    def __init__(self, config_path=CONFIG_PATH):
        self.config = load_config(config_path)
        self.camera = open_camera(self.config)
        self.last_reading = None

    def read_card(self, max_attempts=3, confirm_frames=1, debug=False):
        """Return 1..10; raise on failure. Never command motors here.

        confirm_frames=2 requires two consecutive matching valid frames.
        Each attempt captures a new frame; no file I/O or preview rendering.
        """
        if not 1 <= confirm_frames <= max_attempts:
            raise ValueError('Require 1 <= confirm_frames <= max_attempts.')
        previous = None
        consecutive = 0
        start = time.perf_counter()
        for attempt in range(1, max_attempts+1):
            t = time.perf_counter()
            frame = capture_frame(self.camera, self.config)
            capture_ms = (time.perf_counter()-t)*1000
            reading = decode_frame(frame, self.config)
            self.last_reading = reading
            if debug:
                print(f'Attempt {attempt}: {reading.binary} | '
                      f'brightness={[round(v, 1) for v in reading.brightness]} | '
                      f'value={reading.value} | capture={capture_ms:.2f} ms | '
                      f'decode={reading.decode_ms:.3f} ms', flush=True)
            if reading.value is None:
                previous, consecutive = None, 0
                continue
            consecutive = consecutive+1 if reading.value == previous else 1
            previous = reading.value
            if consecutive >= confirm_frames:
                if debug:
                    print(f'Total read: {(time.perf_counter()-start)*1000:.2f} ms')
                return reading.value
        raise CardRecognitionError('No confirmed valid card. Do not dispense; '
                                   f'last reading: {self.last_reading.binary}')

    def close(self):
        if self.camera is not None:
            camera, self.camera = self.camera, None
            try:
                camera.stop()
            finally:
                camera.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def main():
    parser = argparse.ArgumentParser(description='Test card recognition.')
    parser.add_argument('--config', type=Path, default=CONFIG_PATH)
    parser.add_argument('--confirm', type=int, choices=(1, 2), default=1)
    parser.add_argument(
        '--image',
        type=Path,
        nargs='?',
        const=DEFAULT_IMAGE_PATH,
        help='recognize an image instead of opening the camera '
             '(default: images/eight.jpg)',
    )
    args = parser.parse_args()
    if args.image is not None:
        config = load_config(args.config)
        frame = cv2.imread(str(args.image))
        if frame is None:
            raise SystemExit(f'Cannot read image: {args.image}')
        expected_width, expected_height = frame_size(config)
        if frame.shape[:2] != (expected_height, expected_width):
            print(f'Resizing {frame.shape[1]}x{frame.shape[0]} image to '
                  f'{expected_width}x{expected_height}.')
            frame = cv2.resize(
                frame,
                (expected_width, expected_height),
                interpolation=cv2.INTER_AREA,
            )
        reading = decode_frame(frame, config)
        print(f'Image: {args.image.resolve()}')
        print('Brightness:', [round(value, 1) for value in reading.brightness])
        print('Binary:', reading.binary)
        print('Value:', reading.value)
        print(f'Decode time: {reading.decode_ms:.3f} ms')
        return

    with CardReader(args.config) as reader:
        print('Camera ready. Press Enter to read a card or type q to exit.')
        while True:
            try:
                if input('> ').strip().lower() == 'q':
                    break
                value = reader.read_card(confirm_frames=args.confirm, debug=True)
                print('Card:', 'Ace' if value == 1 else '10/J/Q/K' if value == 10 else value)
            except CardRecognitionError as exc:
                print(exc)
            except (EOFError, KeyboardInterrupt):
                break


if __name__ == '__main__':
    main()
