"""Run the whole pipeline once without Airflow (handy for debugging).

    python -m pipeline.run                        # extract from the API, then the rest
    python -m pipeline.run --raw-file FILE.json   # skip extract, reuse a saved API response

Uses the same task functions and the same pipeline_runs logging as the DAG.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from pipeline import tasks
from pipeline.config import load_settings
from pipeline.validate import ValidationError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-file", help="saved API response (data/raw/*.json); skips the API call")
    args = parser.parse_args()

    settings = load_settings()
    started = datetime.now(timezone.utc)
    run_id = "manual__" + started.strftime("%Y%m%dT%H%M%S")
    results: dict = {}
    report = None
    try:
        if args.raw_file:
            meta = json.load(open(args.raw_file))
            results["extract"] = {"raw_file": args.raw_file, "rows_extracted": len(meta["rows"]),
                                  "start_period": meta.get("start_period"), "end_period": meta.get("end_period"),
                                  "seconds": 0}
        else:
            results["extract"] = tasks.extract(settings, run_id)
        results["load_raw"] = tasks.load_raw(settings, results["extract"]["raw_file"], run_id)
        results["clean"] = tasks.clean(settings)
        report = results["validate"] = tasks.validate(settings)
    except ValidationError as e:
        report = e.report
    finally:
        run = tasks.log_metrics(settings, run_id, "manual", started, results, report)
    return 0 if run["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
