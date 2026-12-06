"""Measure how the dongle behaves right after it is opened (real dongle only).

Run from the project folder, with SDR++ closed:
    .venv\\Scripts\\python check_startup.py
    .venv\\Scripts\\python check_startup.py --no-warmup     (to see the effect without the fix)

Test A: one capture after another at the same frequency.
Test B: jumping between two frequencies, 4 captures each time.
The numbers are the total signal power of each capture in dB (DC removed).
If the first captures are clearly higher than the last ones, that is the start-up effect.
"""
import argparse
import time

import numpy as np

from app.hardware.rtl_sdr import RtlSdrController, RtlSdrError

N_SAMPLES = 262_144      # about 0.13 s per capture, like the real scan


def power_db(x):
    x = x - np.mean(x)
    return 10 * np.log10(np.mean(np.abs(x) ** 2) + 1e-20)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--gain", type=float, default=40.0)
    p.add_argument("--freq", type=float, default=89.0,
                   help="MHz, first test frequency")
    p.add_argument("--freq2", type=float, default=100.0,
                   help="MHz, second test frequency")
    p.add_argument("--captures", type=int, default=10)
    p.add_argument("--no-warmup", action="store_true",
                   help="switch the start-up fix off")
    a = p.parse_args()

    sdr = RtlSdrController(gain=a.gain)
    if a.no_warmup:
        sdr.WARMUP_SAMPLES = 0
    try:
        sdr.connect()
        t0 = time.time()
        print(f"Gain used: {sdr.actual_gain_db} dB | start-up fix: "
              f"{'OFF' if a.no_warmup else 'ON'}\n")

        print(
            f"TEST A: {a.captures} captures at {a.freq} MHz, right after connect")
        a_vals = []
        for i in range(a.captures):
            a_vals.append(power_db(sdr.read_samples(a.freq * 1e6, N_SAMPLES)))
            print(
                f"  capture {i + 1:2d}  t={time.time() - t0:5.2f} s  {a_vals[-1]:7.2f} dB")
        settled = np.mean(a_vals[-3:])
        extra = a_vals[0] - settled
        print(
            f"  -> first capture is {extra:+.1f} dB compared with the last three\n")

        print(
            f"TEST B: jumping between {a.freq} and {a.freq2} MHz, 4 captures each time")
        worst = 0.0
        for f in (a.freq2, a.freq, a.freq2, a.freq):
            vals = [power_db(sdr.read_samples(f * 1e6, N_SAMPLES))
                    for _ in range(4)]
            diff = vals[0] - vals[3]
            worst = max(worst, abs(diff))
            print(f"  {f:6.1f} MHz: " + "  ".join(f"{v:7.2f}" for v in vals)
                  + f"   | first vs 4th: {diff:+.1f} dB")

        print()
        if extra > 1.5:
            print(
                "RESULT: START-UP EFFECT is present (first capture after connect is too high).")
        elif worst > 1.5:
            print("RESULT: the first capture after a JUMP in frequency is off.")
        else:
            print("RESULT: no clear start-up effect. The dongle behaves steadily.")
    except RtlSdrError as exc:
        print("ERROR:", exc)
    finally:
        sdr.disconnect()


if __name__ == "__main__":
    main()
