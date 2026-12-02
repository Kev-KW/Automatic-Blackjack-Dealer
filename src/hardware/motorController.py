"""DC card-feeder and stepper control for the blackjack dealer."""

import os
import sys
import time

from src import settings

try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None


# Tested two-pin DC card-feeder controls.
DC_PIN_1 = 6
DC_PIN_2 = 5
DC_DISPENSE_TIME = 0.125
DC_PUSH_BACK_TIME = 2.5 * DC_DISPENSE_TIME

# Raspberry Pi BCM pins used by the existing AC/stepper circuit.
AC_STEP_PIN = 19
AC_DIR_PIN = 13

STEPS_PER_REV = 800
STEP_DELAY_SECONDS = 0.002
CENTER_STEPS = 200


def terminal_log(message: str) -> None:
    print(message, file=sys.__stdout__, flush=True)

# Existing five physical table positions (pos 3 is the dealer)
POSITION_STEPS = {
    1: 50,
    2: 125,
    3: 200,
    4: 275,
    5: 350,
}


class MotorController:
    def __init__(self, dry_run: bool | None = None) -> None:
        self.available = GPIO is not None
        if dry_run is None:
            requested_mode = os.environ.get("PIPELINE_MODE", "auto").strip().lower()
            self.dry_run = (
                self.available is False
                or os.name == "nt"
                or requested_mode == "virtual"
            )
        else:
            self.dry_run = dry_run
        self.current_position_steps = CENTER_STEPS
        self.initialized = False

    def start(self) -> None:
        if self.dry_run:
            terminal_log(
                "Motor dry-run: hardware commands will be printed, not sent."
            )
            self.initialized = True
            return

        GPIO.setmode(GPIO.BCM)
        GPIO.setup(AC_STEP_PIN, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(AC_DIR_PIN, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(DC_PIN_1, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(DC_PIN_2, GPIO.OUT, initial=GPIO.LOW)
        self.initialized = True
        terminal_log("Motor controller initialized.")

    def move_to_position(self, position: int) -> None:
        if position not in POSITION_STEPS:
            raise ValueError(f"Unknown table position: {position}")
        self.move_to_steps(POSITION_STEPS[position])

    def move_to_steps(self, target_steps: int) -> None:
        if not self.initialized:
            raise RuntimeError("Motor controller is not started.")

        difference = target_steps - self.current_position_steps
        if difference == 0:
            terminal_log(
                f"AC turns to position {self.position_for_steps(target_steps)} "
                f"(already at {target_steps} steps)."
            )
            return

        terminal_log(
            f"AC motor: move to table position "
            f"{self.position_for_steps(target_steps)} "
            f"({target_steps} steps)."
        )
        time.sleep(settings.TERMINAL_ACTION_DELAY_SECONDS)
        if self.dry_run:
            terminal_log(
                f"Motor dry-run: AC move {target_steps - self.current_position_steps:+d} steps "
                f"to table position {self.position_for_steps(target_steps)}."
            )
        else:
            direction = GPIO.HIGH if difference > 0 else GPIO.LOW
            GPIO.output(AC_DIR_PIN, direction)
            time.sleep(0.005)
            for _ in range(abs(difference)):
                GPIO.output(AC_STEP_PIN, GPIO.HIGH)
                time.sleep(STEP_DELAY_SECONDS)
                GPIO.output(AC_STEP_PIN, GPIO.LOW)
                self.current_position_steps += 1 if difference > 0 else -1
                time.sleep(STEP_DELAY_SECONDS)

        self.current_position_steps = target_steps

    def position_for_steps(self, steps: int) -> int:
        for position, position_steps in POSITION_STEPS.items():
            if position_steps == steps:
                return position
        return steps

    def dispense_card(self, recipient: str) -> None:
        if not self.initialized:
            raise RuntimeError("Motor controller is not started.")

        terminal_log(f"DC motor: feed 1 card to {recipient}.")
        if self.dry_run:
            terminal_log(f"Motor dry-run: one DC feeder cycle for {recipient}.")
            return

        try:
            terminal_log("DC feeder: ON")
            GPIO.output(DC_PIN_1, GPIO.HIGH)
            time.sleep(DC_DISPENSE_TIME)

            GPIO.output(DC_PIN_1, GPIO.LOW)
            time.sleep(DC_DISPENSE_TIME)

            GPIO.output(DC_PIN_2, GPIO.HIGH)
            GPIO.output(DC_PIN_1, GPIO.LOW)
            time.sleep(2.5 * DC_DISPENSE_TIME)

            terminal_log("DC feeder: OFF")
            GPIO.output(DC_PIN_2, GPIO.LOW)
            time.sleep(2.5)
        finally:
            GPIO.output(DC_PIN_1, GPIO.LOW)
            GPIO.output(DC_PIN_2, GPIO.LOW)

    def push_card_back(self) -> None:
        """Pulse PIN2 to reseat a card before a final recognition attempt."""
        if not self.initialized:
            raise RuntimeError("Motor controller is not started.")
        terminal_log("DC recovery: pushing card back into the holder.")
        if self.dry_run:
            terminal_log(
                "Motor dry-run: PIN1 LOW, PIN2 HIGH for "
                f"{DC_PUSH_BACK_TIME:.4f}s."
            )
            return

        try:
            GPIO.output(DC_PIN_1, GPIO.LOW)
            GPIO.output(DC_PIN_2, GPIO.HIGH)
            time.sleep(DC_PUSH_BACK_TIME)
        finally:
            GPIO.output(DC_PIN_1, GPIO.LOW)
            GPIO.output(DC_PIN_2, GPIO.LOW)
        time.sleep(DC_DISPENSE_TIME)

    def close(self) -> None:
        if not self.initialized:
            return
        if self.dry_run:
            self.initialized = False
            return

        try:
            GPIO.output(DC_PIN_1, GPIO.LOW)
            GPIO.output(DC_PIN_2, GPIO.LOW)
            GPIO.output(AC_STEP_PIN, GPIO.LOW)
        finally:
            # Leave the RXB6 receiver GPIO active between blackjack games.
            GPIO.cleanup([
                AC_STEP_PIN,
                AC_DIR_PIN,
                DC_PIN_1,
                DC_PIN_2,
            ])
            self.initialized = False
