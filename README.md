# Automatic-Blackjack-Dealer
This project runs a mechanical blackjack dealer on a Raspberry Pi using an
RXB6 433 MHz receiver, a stepper motor, and a two-pin DC card feeder.
Cards are read by sampling four black/white square regions as a four-bit binary
value. The camera reader is part of the mechanical game pipeline and replaces
the former rank/template CV model.

## Connections and setup

### Hardware connections

The current code uses the following Raspberry Pi **BCM** pin numbers:

| Device | Pi GPIO pin | BCM number | Physical pin |
|---|---|---:|---:|
| RXB6 DATA | GPIO 27 | 27 | 13 |
| Stepper driver STEP | GPIO 19 | 19 | 35 |
| Stepper driver DIR | GPIO 13 | 13 | 33 |
| DC feeder PIN1 | GPIO 6 | 6 | 31 |
| DC feeder PIN2 | GPIO 5 | 5 | 29 |

#### RXB6 433 MHz receiver

Connect:

- RXB6 `VCC` -> Raspberry Pi `5V`
- RXB6 `GND` -> Raspberry Pi `GND`
- RXB6 `DATA` -> Raspberry Pi BCM GPIO 27 / physical pin 13

Do not connect the receiver's data pin directly to 5 V logic. The Pi is the
3.3 V logic device.

#### AC/stepper motor driver

The driver must be configured for:

- 800 pulses per revolution
- 1/4 microstepping
- The step delay currently set to 0.002 seconds

The table positions in `src/hardware/motorController.py` are:

| Table position | Step value | Approximate angle |
|---|---:|---:|
| Player 1 | 50 | 22.5 degrees |
| Player 2 | 125 | 56.25 degrees |
| Dealer | 200 | 90 degrees |
| Player 3 | 275 | 123.75 degrees |
| Player 4 | 350 | 157.5 degrees |

Before hardware use, physically position the arm at the center/dealer position
and set the code's initial position to 200 steps.

#### DC card feeder

The tested DC controls in `src/hardware/motorController.py` are:

- BCM GPIO 6 / physical pin 31 -> `PIN1`
- BCM GPIO 5 / physical pin 29 -> `PIN2`
- `DISTIME`: 0.125 seconds
- Dispense sequence: one cycle per card

Each hardware dispense uses the tested PIN1/PIN2 HIGH/LOW sequence. Virtual
mode reports one cycle without sending GPIO output or waiting for the
hardware timing delays.

Before dispensing, the camera scans and records the visible next card. Card
recognition retries once if the first scan pass fails.
If the second scan pass also fails, the feeder holds PIN1 LOW and pulses PIN2
HIGH for `2.5 * DISTIME` to push the card farther back into the holder. The
camera then performs one final scan pass. After a successful scan, one feeder
cycle dispenses that recorded card. A third failure stops the game rather than
dispensing or adding an unknown card value.
- Do not connect the 12 V motor supply to a Raspberry Pi GPIO or 5 V pin

### Software setup on the Raspberry Pi

Run all commands from the repository root. In the examples below, replace the
directory name if your copy is stored elsewhere:

```bash
cd ~/final/newCode/blackJackFinalV1.1
```

Install the camera, OpenCV, GPIO, and virtual-environment system packages:

```bash
sudo apt update
sudo apt install -y python3-picamera2 python3-opencv python3-lgpio python3-venv
```

Create and activate the environment, then install the RF library:

```bash
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install rpi-rf
```

After reconnecting or opening a new terminal, always reactivate the environment:

```bash
cd ~/final/newCode/blackJackFinalV1.1
source .venv/bin/activate
```

### Calibrate card regions

Save the reference camera image as `images/eight.jpg`, then run this on a
computer with a graphical desktop:

```bash
python -m src.setup.test_vision
```

With the image window focused, type `TL`, `TR`, `BL`, or `BR` for the location
as it appears in the raw camera image. Drag a rectangle and press Enter. The
tool applies the camera-to-logical region mapping and automatically writes all
four confirmed boxes to `src/regions.json`. Press `S` to save again after an
adjustment. Brightness thresholds are also stored in that JSON file.

### Configure remote codes

Capture new button codes on the Pi with:

```bash
python -m src.setup.capture_remote_codes
```

Copy the resulting decimal values into `src/settings.py` as
`PLAYER_1_HIT`, `PLAYER_1_STAND`, through `PLAYER_4_HIT` and
`PLAYER_4_STAND`. The receiver pin is configured there as `RX_PIN = 27`.

Verify the configured remotes before starting the pipeline:

```bash
python -m src.setup.remote_action_listener
```

Stop the listener with Ctrl+C before starting another program that uses the
receiver.

## Direct run commands

### 1. Computer vision only

Recognize the saved `images/eight.jpg` without opening the camera or GUI:

```bash
python -m src.cv.card_recognition --image
```

Recognize another saved image:

```bash
python -m src.cv.card_recognition --image /path/to/card.jpg
```

Open the Pi camera for repeated live recognition:

```bash
python -m src.cv.card_recognition --confirm 2
```

Press Enter to scan the current card and type `q` to exit. Vision output shows
the four brightness measurements, binary pattern, and decoded value.

Capture and recognize exactly one Pi camera frame, saving it as
`card_test_capture.jpg`:

```bash
python -m src.setup.test_card_recognition
```

These vision-only modes do not start the GUI, remotes, or motors.

### 2. Pipeline without remote or motor hardware

Run the GUI with keyboard remotes and dry-run motor commands:

```bash
python -m src.runProgram --mode virtual
```

Virtual mode simulates only the RF remotes and motors. The Pi camera and
`src/regions.json` remain real. Manually change the card under the camera after
each simulated feed or the same value will be recognized repeatedly.

Virtual controls:

- Setup: `A` cycles the player count from 1 through 4; `B` confirms.
- Game: `1`-`4` selects a player, `A` is HIT, and `B` is STAND.
- `Q` or Escape closes the program.

This command requires a graphical desktop. Run it in a terminal on the Pi
desktop or through VNC; a headless SSH shell cannot open the Tkinter GUI.

### 3. Complete pipeline with hardware

Before the first full run, verify the RXB6 remotes by themselves:

```bash
python -m src.setup.remote_action_listener
```

Stop the listener with Ctrl+C before starting the pipeline.

Run the complete GUI, physical remotes, motors, camera, and blackjack logic from
a Pi desktop or VNC terminal:

```bash
python -m src.runProgram --mode hardware
```

Run the same hardware pipeline without the GUI from a headless SSH terminal:

```bash
PIPELINE_MODE=hardware python -m src.game.gameSetup
```

During setup, ON/HIT on any registered remote cycles `1 -> 2 -> 3 -> 4 -> 1`.
OFF/STAND on any remote confirms the displayed player count. During play, only
the active player's HIT or STAND buttons are accepted. The motor does not move
while selecting the player count; it starts after setup is confirmed.

## Run-mode summary

| Mode | Command | Camera | RF remotes | Motors | GUI |
|---|---|---|---|---|---|
| Vision only | `python -m src.cv.card_recognition --confirm 2` | Real | Off | Off | No |
| Virtual pipeline | `python -m src.runProgram --mode virtual` | Real | Keyboard | Dry run | Yes |
| Hardware pipeline | `python -m src.runProgram --mode hardware` | Real | Physical | Physical | Yes |
| Headless hardware | `PIPELINE_MODE=hardware python -m src.game.gameSetup` | Real | Physical | Physical | No |
