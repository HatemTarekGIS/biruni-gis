"""Office post-processing of the raw GNSS logs a phone records (GnssLogger text format).

The chain is: rawlog (read the log) -> rinex (RINEX 3.04 observation file) -> products (broadcast and precise
orbit files from public anonymous mirrors) -> rtklib (rnx2rtkp.exe, the RTKLIB-EX build shipped beside the engine)
-> solve (choose the path, combine the epochs robustly, say honestly how good the result is).

No module here imports QGIS or Qt: everything runs and is tested headless. The thresholds are defaults, all in
one table per module, and are "uncalibrated" until they are measured on real phones (see PLAN_gnss.md, section 6).
"""
