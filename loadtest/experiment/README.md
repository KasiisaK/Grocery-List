# Experiment: does a database connection pool help?

Compares two settings of the same images: a new PostgreSQL connection for every use (`DB_POOL_SIZE=0`,
the default) and a pool of up to 8 connections per service (`DB_POOL_SIZE=8`).

It runs in its own Docker Compose project (`grocery-exp`, ports 18000 and 18081) without volumes, so the
normal local system and its data are not touched. Stop the normal system first, so that it does not use the CPU.

```bash
# How to run, in this folder
python3 -m venv .venv && source .venv/bin/activate
pip install -r ../requirements.txt -r requirements.txt
python3 run_experiment.py --blocks 1 --results /tmp/try    # a quick try, about 6 minutes
python3 run_experiment.py --results results-my-pc          # everything, about 30 minutes
python3 analyse.py --results results-my-pc
```

| File | What |
| --- | --- |
| `run_experiment.py` | Starts here: builds, resets, runs every trial in random order, checks correctness, cleans up |
| `compose.yml` | The disposable copy of the system |
| `locustfile_experiment.py` | The users from `../locustfile.py`, measured only in a fixed window after the warm-up |
| `analyse.py` | Makes `summary.md` and the figures from the raw data |
| `results/` | One JSON file per trial, `metadata.json` with versions, hardware and settings, and the output |

The saved results come from a cloud virtual machine with 4 CPU cores, described in `results/metadata.json`.
