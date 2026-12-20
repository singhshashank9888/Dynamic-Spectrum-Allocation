"""Spectrum processing: PSD, band scan, channel power + occupancy, best channel.

No hardware code and no UI code here. Hardware comes in through any object
that has `sample_rate` and `read_samples(center_hz, n_samples)`
(for example RtlSdrController).

Power values are in dB and are RELATIVE (not calibrated to dBm). That is fine
for comparing channels with each other.
"""
from __future__ import annotations

import numpy as np

DEFAULT_SAMPLE_RATE = 2_048_000
DEFAULT_NFFT = 2048          # 2048 bins at 2.048 MS/s = 1 kHz per bin
USABLE_FRACTION = 0.8        # edges of each capture are weak, keep the middle 80 %
DC_SPIKE_BINS = 3            # the dongle makes a fake spike at the centre


def to_db(power):
    return 10.0 * np.log10(np.maximum(power, 1e-20))


def compute_psd(samples, sample_rate=DEFAULT_SAMPLE_RATE, nfft=DEFAULT_NFFT):
    """Averaged PSD (Welch method, Hann window, 50 % overlap).

    Returns (offset_freqs_hz, psd_linear). Offsets are relative to the centre
    frequency and sorted from low to high.
    """
    x = np.asarray(samples, dtype=np.complex128).ravel()
    if x.size < nfft:
        raise ValueError(f"Need at least {nfft} samples, got {x.size}")
    window = np.hanning(nfft)
    hop = nfft // 2
    n_seg = (x.size - nfft) // hop + 1
    idx = np.arange(nfft)[None, :] + hop * np.arange(n_seg)[:, None]
    spectrum = np.fft.fft(x[idx] * window, axis=1)
    psd = np.mean(np.abs(spectrum) ** 2, axis=0) / \
        (sample_rate * np.sum(window ** 2))
    psd = np.fft.fftshift(psd)
    freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1.0 / sample_rate))
    return freqs, psd


def remove_dc_spike(psd, bins=DC_SPIKE_BINS):
    """Replace the fake centre spike by a straight line between its neighbours."""
    out = np.array(psd, dtype=float, copy=True)
    c = len(out) // 2
    lo, hi = c - bins - 1, c + bins + 1
    out[lo + 1:hi] = np.linspace(out[lo], out[hi], hi - lo - 1)
    return out


def process_samples(samples, sample_rate=DEFAULT_SAMPLE_RATE, center_hz=0.0,
                    nfft=DEFAULT_NFFT):
    """One capture in, spectrum numbers out (used for a live RF monitor plot)."""
    offsets, psd = compute_psd(samples, sample_rate, nfft)
    psd_db = to_db(remove_dc_spike(psd))
    noise = float(np.percentile(psd_db, 20))
    peak = float(np.max(psd_db))
    return {
        "freq_hz": offsets + float(center_hz),
        "psd_db": psd_db,
        "peak_db": peak,
        "noise_floor_db": noise,
        "snr_db": peak - noise,
    }


def plan_scan(start_hz, stop_hz, sample_rate=DEFAULT_SAMPLE_RATE,
              usable_fraction=USABLE_FRACTION):
    """Centre frequencies needed to cover the band, and the step between them."""
    step = sample_rate * usable_fraction
    n_hops = int(np.ceil((stop_hz - start_hz) / step))
    centers = [start_hz + step * (i + 0.5) for i in range(n_hops)]
    return centers, step


def analyze_channels(freq_hz, psd_linear, start_hz, stop_hz,
                     channel_width_hz=200_000, threshold_db=-200.0):
    """Power and occupancy of every channel.

    mean_db   : average power of the channel (lower = quieter)
    peak_db   : strongest bin in the channel
    occupancy : fraction (0 to 1) of the channel's bins above threshold_db
    """
    psd_db = to_db(psd_linear)
    n_channels = int(round((stop_hz - start_hz) / channel_width_hz))
    channels = []
    for k in range(n_channels):
        lo = start_hz + k * channel_width_hz
        hi = lo + channel_width_hz
        mask = (freq_hz >= lo) & (freq_hz < hi)
        if not mask.any():
            continue
        channels.append({
            "channel": k + 1,
            "center_hz": lo + channel_width_hz / 2,
            "center_mhz": round((lo + channel_width_hz / 2) / 1e6, 3),
            "mean_db": float(to_db(np.mean(psd_linear[mask]))),
            "peak_db": float(np.max(psd_db[mask])),
            "occupancy": float(np.mean(psd_db[mask] > threshold_db)),
        })
    return channels


def rank_channels(channels, power_weight=0.5, occupancy_weight=0.5):
    """Best channel first. Score = weighted power + occupancy, LOWER is better."""
    if not channels:
        return []
    power = np.array([c["mean_db"] for c in channels])
    span = power.max() - power.min()
    power_norm = (power - power.min()) / \
        span if span > 1e-9 else np.zeros_like(power)

    ranked = []
    for c, p in zip(channels, power_norm):
        item = dict(c)
        item["power_norm"] = float(p)
        item["score"] = float(
            power_weight * p + occupancy_weight * c["occupancy"])
        ranked.append(item)
    ranked.sort(key=lambda d: (d["score"], d["mean_db"]))
    for i, item in enumerate(ranked, start=1):
        item["rank"] = i
    return ranked


def scan_band(controller, start_hz=88e6, stop_hz=108e6, channel_width_hz=200_000,
              n_samples=262_144, averages=2, nfft=DEFAULT_NFFT, margin_db=10.0,
              power_weight=0.5, occupancy_weight=0.5, should_stop=None,
              settle_hop=True):
    """Scan a whole band (hop by hop), then find the best channel.

    averages  : captures averaged per hop (more = steadier, but slower)
    margin_db : a bin counts as "busy" if it is this many dB above the noise floor
    should_stop : optional function. If it returns True the scan stops early and
                  scan_band returns None (used by the Stop button of the screen)
    settle_hop : True = do one throw-away capture at the first frequency before the
                 real scan, because the first capture after a big jump can be off
    """
    sample_rate = controller.sample_rate
    centers, step = plan_scan(start_hz, stop_hz, sample_rate)

    if settle_hop:
        if should_stop is not None and should_stop():
            return None
        controller.read_samples(centers[0], n_samples)     # thrown away

    freq_parts, psd_parts = [], []
    for center in centers:
        total = None
        for _ in range(max(1, averages)):
            if should_stop is not None and should_stop():
                return None
            samples = controller.read_samples(center, n_samples)
            offsets, psd = compute_psd(samples, sample_rate, nfft)
            psd = remove_dc_spike(psd)
            total = psd if total is None else total + psd
        psd = total / max(1, averages)
        keep = (offsets >= -step / 2) & (offsets <
                                         step / 2)   # hops fit with no gaps
        freq_parts.append(offsets[keep] + center)
        psd_parts.append(psd[keep])

    freq_hz = np.concatenate(freq_parts)
    psd_linear = np.concatenate(psd_parts)
    inside = (freq_hz >= start_hz) & (freq_hz < stop_hz)
    freq_hz, psd_linear = freq_hz[inside], psd_linear[inside]

    psd_db = to_db(psd_linear)
    noise_floor = float(np.percentile(psd_db, 20))
    channels = analyze_channels(freq_hz, psd_linear, start_hz, stop_hz,
                                channel_width_hz, noise_floor + margin_db)
    ranked = rank_channels(channels, power_weight, occupancy_weight)
    return {
        "freq_hz": freq_hz,
        "psd_db": psd_db,
        "noise_floor_db": noise_floor,
        "threshold_db": noise_floor + margin_db,
        "channel_width_hz": channel_width_hz,
        "start_hz": start_hz,
        "stop_hz": stop_hz,
        "channels": channels,
        "ranked": ranked,
        "best_channel": ranked[0] if ranked else None,
    }
