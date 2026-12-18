"""Shared first-order cell voltage update using negative current for discharge."""

from dataclasses import dataclass

import numpy as np

PARAMETERS_FILENAME = "hppc_voltage_parameters.csv"


def rc_step_fraction(duration_s, tau_s):
    return -np.expm1(-duration_s / tau_s)


def advance_rc_state(state_a, current_a, fraction):
    return (1 - fraction) * state_a + fraction * current_a


@dataclass(frozen=True)
class VoltageModel:
    r0: float
    r1: float | None = None
    tau: float | None = None

    def predict(self, time, current, reference):
        voltage = reference + self.r0 * current
        if self.r1 is None:
            return voltage

        # Exact RC update with the previous measured current held over each interval.
        step_fraction = rc_step_fraction(np.diff(time), self.tau)
        state = np.zeros_like(current, dtype=float)
        for index, fraction in enumerate(step_fraction, start=1):
            state[index] = advance_rc_state(state[index - 1], current[index - 1], fraction)
        return voltage + self.r1 * state
