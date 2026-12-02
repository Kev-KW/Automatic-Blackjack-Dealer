"""Select card regions from an existing image on a desktop computer."""
import argparse
from pathlib import Path
import cv2
from src.cv.card_recognition import (CONFIG_PATH, REGION_NAMES, classify,
    frame_size, load_config, sample_brightness, save_config, validate_region)

WINDOW = 'Card calibration'
LABELS = ('Top left / bit 3', 'Top right / bit 2',
          'Bottom left / bit 1', 'Bottom right / bit 0')
# The raw Pi camera view is 180 degrees from the logical bit layout. Users type
# the location they see; this map selects the corresponding regions.json key.
CAMERA_CODE_TO_INDEX = {'TL': 3, 'TR': 2, 'BL': 1, 'BR': 0}
CAMERA_CODE_BY_INDEX = ('BR', 'BL', 'TR', 'TL')
GREEN = (0, 255, 0)
DEFAULT_IMAGE = Path(__file__).resolve().parents[2] / 'images' / 'eight.jpg'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=CONFIG_PATH)
    parser.add_argument(
        'image',
        type=Path,
        nargs='?',
        default=DEFAULT_IMAGE,
        help='saved camera image (default: images/eight.jpg)',
    )
    args = parser.parse_args()
    config = load_config(args.config, require_regions=False)
    try:
        frame = cv2.imread(str(args.image))
        if frame is None:
            raise ValueError(f'Cannot read {args.image}')
        width, height = frame_size(config)
        if frame.shape[:2] != (height, width):
            original_height, original_width = frame.shape[:2]
            print(
                f'Resizing image from {original_width}x{original_height} '
                f'to the configured {width}x{height}.'
            )
            frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        # Use saved boxes if valid, but begin at top left to allow recalibration.
        boxes = {}
        for name in REGION_NAMES:
            try:
                validate_region(config['regions'].get(name), width, height)
                boxes[name] = config['regions'][name].copy()
            except ValueError:
                pass
        active = 0
        start = None
        end = None
        pending = None
        print('Type TL, TR, BL or BR as seen in the raw camera image.')
        print('Drag a small rectangle; Enter confirms it.')
        print('R resets | S saves JSON | Q quits.')
        print('Camera settings:', config['camera'])

        def rectangle(a, b):
            x, y = min(a[0], b[0]), min(a[1], b[1])
            return {'x': x, 'y': y, 'w': abs(a[0]-b[0])+1,
                    'h': abs(a[1]-b[1])+1}

        def draw_box(image, box, label):
            x, y, w, h = (box[k] for k in ('x', 'y', 'w', 'h'))
            cv2.rectangle(image, (x, y), (x+w-1, y+h-1), GREEN, 1)
            cv2.putText(image, label, (x, max(11, y-5)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, GREEN, 1, cv2.LINE_AA)

        def display():
            preview = frame.copy()  # Never sample from the annotated copy.
            for i, name in enumerate(REGION_NAMES):
                if name in boxes:
                    draw_box(preview, boxes[name], CAMERA_CODE_BY_INDEX[i])
            if start is not None and end is not None:
                draw_box(preview, rectangle(start, end), 'preview')
            elif pending is not None:
                draw_box(preview, pending, 'Enter')
            cv2.imshow(WINDOW, preview)

        def mouse(event, x, y, flags, _):
            nonlocal start, end, pending
            x, y = max(0, min(width-1, x)), max(0, min(height-1, y))
            if event == cv2.EVENT_LBUTTONDOWN:
                start = end = (x, y)
                pending = None
            elif event == cv2.EVENT_MOUSEMOVE and start is not None:
                end = (x, y)
            elif event == cv2.EVENT_LBUTTONUP and start is not None:
                pending = rectangle(start, (x, y))
                start = end = None
            display()

        def report():
            bits = []
            for i, name in enumerate(REGION_NAMES):
                if name not in boxes:
                    bits.append('?')
                    print(f'{LABELS[i]}: not selected')
                    continue
                box = boxes[name]
                bright = sample_brightness(frame, box)
                bit = classify(bright, config)
                bits.append(bit)
                print(f'{LABELS[i]}: {box} | brightness={bright:.1f} | bit={bit}')
            binary = ''.join(bits)
            value = int(binary, 2) if '?' not in binary else None
            print(f'Binary: {binary} | value: {value if value is not None and 1 <= value <= 10 else "invalid/incomplete"}')

        def save_regions():
            config['regions'] = {name: boxes[name] for name in REGION_NAMES}
            save_config(config, args.config)
            print(f'Saved calibration to {args.config.resolve()}')

        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WINDOW, mouse)
        print('Select:', LABELS[active])
        report()
        display()
        code_prefix = None
        while True:
            key = cv2.waitKey(20) & 0xff
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key in (ord('q'), ord('Q'), 27):
                break
            if key in (10, 13) and pending is not None:
                boxes[REGION_NAMES[active]] = pending
                pending = None
                report()
                if len(boxes) == 4:
                    save_regions()
                active = (active+1) % 4
                print('Next region:', LABELS[active])
            elif key in (ord('t'), ord('T'), ord('b'), ord('B')):
                code_prefix = chr(key).upper()
                print(f'Region code: {code_prefix}_')
            elif code_prefix is not None and key in (
                ord('l'), ord('L'), ord('r'), ord('R')
            ):
                code = code_prefix + chr(key).upper()
                code_prefix = None
                if code in CAMERA_CODE_TO_INDEX:
                    active = CAMERA_CODE_TO_INDEX[code]
                    pending = start = end = None
                    print(
                        f'Select camera {code}; storing as '
                        f'{REGION_NAMES[active]}:', LABELS[active]
                    )
            elif ord('1') <= key <= ord('4'):
                active = key-ord('1')
                pending = start = end = None
                print('Select:', LABELS[active])
            elif key in (ord('r'), ord('R')):
                boxes.clear()
                pending = start = end = None
                active = 0
                print('Reset. Select:', LABELS[active])
            elif key in (ord('s'), ord('S')):
                if pending is not None:
                    print('Press Enter to confirm the pending box before saving.')
                elif len(boxes) == 4:
                    save_regions()
                    report()
                else:
                    print('Select and confirm all four regions before saving.')
            else:
                continue
            display()
    finally:
        cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
