"""Scan the FM band with the real dongle and print the best channel.

Run from the project folder (the one with run_cognishield.bat):
    .venv\\Scripts\\python scan_fm_test.py              (real dongle)
    .venv\\Scripts\\python scan_fm_test.py --sim        (fake signals, no dongle)
    .venv\\Scripts\\python scan_fm_test.py --csv        (also save fm_scan_result.csv)

Close SDR++ first. Only one program can use the dongle at a time.
"""
import argparse
import csv
import time

from app.hardware.rtl_sdr import RtlSdrController, RtlSdrError
from app.monitoring.spectrum import scan_band


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start", type=float, default=88.0, help="start MHz")
    p.add_argument("--stop", type=float, default=108.0, help="stop MHz")
    p.add_argument("--gain", type=float, default=30.0, help="tuner gain in dB")
    p.add_argument("--averages", type=int, default=2)
    p.add_argument("--sim", action="store_true", help="fake data, no dongle")
    p.add_argument("--csv", action="store_true",
                   help="save fm_scan_result.csv")
    a = p.parse_args()

    sdr = RtlSdrController(gain=a.gain, simulate=a.sim)
    try:
        sdr.connect()
    except RtlSdrError as exc:
        print("ERROR:", exc)
        return
    try:
        print(f"Scanning {a.start} - {a.stop} MHz ... (takes a few seconds)")
        t0 = time.time()
        result = scan_band(sdr, a.start * 1e6, a.stop *
                           1e6, averages=a.averages)
        print(
            f"Done in {time.time() - t0:.1f} s. Gain used: {sdr.actual_gain_db} dB\n")
    except RtlSdrError as exc:
        print("ERROR:", exc)
        return
    finally:
        sdr.disconnect()

    print("Noise floor: %.1f dB | busy threshold: %.1f dB\n"
          % (result["noise_floor_db"], result["threshold_db"]))
    print(" Ch   MHz     Power(dB)  Busy%   Power bar")
    for c in result["channels"]:
        bar = "#" * int(round(c["power_norm"] * 30)
                        ) if "power_norm" in c else ""
        print(f"{c['channel']:3d}  {c['center_mhz']:7.1f}  {c['mean_db']:8.1f}  "
              f"{c['occupancy'] * 100:5.0f}   ", end="")
        # power_norm only exists in the ranked list, so look it up there
        pn = next(r["power_norm"]
                  for r in result["ranked"] if r["channel"] == c["channel"])
        print("#" * int(round(pn * 30)))

    print("\nBest 5 channels (quietest first):")
    for r in result["ranked"][:5]:
        print(f"  #{r['rank']}  {r['center_mhz']:.1f} MHz   power {r['mean_db']:.1f} dB   "
              f"busy {r['occupancy'] * 100:.0f}%   score {r['score']:.3f}")
    best = result["best_channel"]
    print(f"\nBEST CHANNEL: {best['center_mhz']:.1f} MHz")

    if a.csv:
        with open("fm_scan_result.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["rank", "channel", "center_mhz", "mean_db", "peak_db",
                        "occupancy", "score"])
            for r in result["ranked"]:
                w.writerow([r["rank"], r["channel"], r["center_mhz"],
                            round(r["mean_db"], 2), round(r["peak_db"], 2),
                            round(r["occupancy"], 3), round(r["score"], 4)])
        print("Saved fm_scan_result.csv")


if __name__ == "__main__":
    main()
