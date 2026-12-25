"""Per-stream detectors of the LNG berth updater. One module per research stream (exp_us, exp_meap, exp_runo, exp_afam,
imp_eunw, imp_eus, imp_jkt, imp_cn, imp_sam, imp_seal). Each reproduces the stream's research detector exactly, with every
history-derived quantity (static masks, transient-frequency maps, per-orbit percentiles, rings) frozen in
refs/<stream>/<terminal>.npz and the berth footprints / thresholds frozen in config/<stream>.json.

Interface (every module):

  STREAM = '<stream>'
  def terminals() -> list[str]
      live terminal ids of the stream (the dataset exclusion list and terminals that cannot be reproduced are left out).
  def sensors(tid) -> list[str]
      sensor labels as written in the research observations (e.g. 's1', 's2', 's1_rtc_vv20m', 's1_vh', 's1iw_vh', 's1ew_hv').
  def search(tid, sensor, start, end) -> list[dict]
      scene groups between two dates 'YYYY-MM-DD' (inclusive), grouped exactly like the stream's research fetch:
      {'datetime': 'YYYY-MM-DDTHH:MM:SSZ' (same convention as the research datetime of that pass), 'orbit': str or None,
       'items': [STAC item dicts]}. Planetary Computer only.
  def fetch(tid, sensor, group) -> numpy array or None
      the chip in the stream's research cache encoding (same grid, resampling, quantisation); None = no data (the research
      skipped such a pass).
  def detect(tid, sensor, chip, group, store) -> dict
      {'valid': bool, 'berths_total': int, 'berths_occupied': int or None, 'berth_detail': str, 'notes': str}.
      `store` is a dict of numpy arrays persisted per (stream, terminal) between runs (state/rolling/<stream>/<tid>.npz) for
      detectors that need recent history (rolling backgrounds); the detector updates it in place. Passes are handed over in
      time order.
  def weekly(obs) -> pandas.DataFrame
      observations of this stream (columns of state/observations.csv.gz) -> [week, terminal_id, berths_occupied_mean,
      valid_passes], the research rule behind `<stream>.berth_occ.<terminal>` (W-FRI weeks).
"""
import importlib

STREAMS = ['exp_us', 'exp_meap', 'exp_runo', 'exp_afam', 'imp_eunw', 'imp_eus', 'imp_jkt', 'imp_cn', 'imp_sam', 'imp_seal']


def load(stream):
    return importlib.import_module(f'detectors.{stream}')
