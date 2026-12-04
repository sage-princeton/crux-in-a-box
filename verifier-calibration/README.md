# Verifier calibration

Compare model reviews of ICLR papers with the recorded reviewer scores. The [verifier](run_verifier.py) takes the [review prompt](reviewer.txt). Use [redact_banners.py](redact_banners.py) before evaluation so a camera-ready venue banner cannot reveal the accept/reject label. Keep downloaded papers and private credentials outside Git.

Use `python3 build_dataset.py --help` for dataset selection and `python3 run_verifier.py --help` for inference settings. [analyze.py](analyze.py) scores the resulting runs.
