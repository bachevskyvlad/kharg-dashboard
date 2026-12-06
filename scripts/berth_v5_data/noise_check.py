"""Noise-floor check for the v5 detector: how large is (db - P20 background) on water with no ship?
Reads the crop cache only. Prints stats; writes scripts/berth_v5_data/result/noise_check.txt."""
import sys, glob
from pathlib import Path
from collections import deque
import numpy as np
from scipy import ndimage
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from berth_detect_core import v5_grid, coreg, BERTH_COORDS

out = []
def log(s):
    print(s); out.append(s)

for berth in BERTH_COORDS:
    g = v5_grid(berth)
    files = sorted((ROOT / "scripts/berth_v5_data/cache").glob(f"*_{berth}.npy"))
    crops = [np.load(f) for f in files]
    ref = np.median(np.stack(crops[:15]), axis=0)
    hist = deque(maxlen=30)
    gm, p80, d_med, d_p20 = [], [], [], []
    for c in crops:
        al, sh = coreg(c, ref)
        if al is None:
            continue
        if len(hist) >= 10:
            st = np.stack(hist)
            bg = np.percentile(st, 20, axis=0)
            r = ndimage.median_filter(al - bg, 3)
            band = (g["dist"] >= 15) & (g["dist"] <= 115)
            gm.append(float(np.median(r[band])))
            p80.append(float(np.percentile(r[band], 80)))
            d_med.append(float(np.median(al - np.median(st, axis=0))))
        hist.append(al)
    log(f"{berth}: n={len(gm)} passes | band median(resid vs P20): median={np.median(gm):.1f} dB "
        f"[p10 {np.percentile(gm,10):.1f}, p90 {np.percentile(gm,90):.1f}] | band p80(resid): median={np.median(p80):.1f} dB "
        f"| bias P20 vs median-bg: {np.median(d_med):.1f} dB")
(ROOT / "scripts/berth_v5_data/result").mkdir(parents=True, exist_ok=True)
(ROOT / "scripts/berth_v5_data/result/noise_check.txt").write_text("\n".join(out) + "\n")
