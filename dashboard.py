#!/usr/bin/env python3
"""Build a self-contained offline dashboard from the collector's latest.json."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("latest.json"))
    parser.add_argument("--output", type=Path, default=Path("METEO-Slask.html"))
    args = parser.parse_args()
    report = json.loads(args.input.read_text(encoding="utf-8"))
    supplement = args.input.with_name("imgw.json")
    report["imgw"] = json.loads(supplement.read_text(encoding="utf-8")) if supplement.exists() else {}
    report["models"] = [
        {key: model.get(key) for key in ("name", "model_id", "mode", "status", "exact_run_utc", "cities")}
        for model in report["models"]
    ]
    if not any(model["cities"] for model in report["models"]):
        raise SystemExit("Raport nie zawiera danych żadnego miasta.")
    template = Path(__file__).with_name("dashboard.template.html").read_text(encoding="utf-8")
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    html = template.replace("__METEO_DATA__", payload, 1)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(html, encoding="utf-8")
    temp.replace(args.output)


if __name__ == "__main__":
    main()

