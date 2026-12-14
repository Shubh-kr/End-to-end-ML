"""Command line: ``readmission-risk download`` and ``readmission-risk train``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from readmission_risk.config import DEFAULT_DATA_PATH, DEFAULT_OUT_DIR, DEFAULT_SEED

_PRINTED = (
    "test",
    "baseline",
    "beats_baseline",
    "test_at_threshold",
    "leaky_vs_safe",
    "splits",
    "cohort",
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="readmission-risk")
    commands = parser.add_subparsers(dest="command", required=True)

    download = commands.add_parser("download", help="Fetch the UCI dataset to a Parquet file")
    download.add_argument("--data", type=Path, default=DEFAULT_DATA_PATH)

    train = commands.add_parser("train", help="Train, tune, calibrate and evaluate")
    source = train.add_mutually_exclusive_group()
    source.add_argument("--data", type=Path, default=DEFAULT_DATA_PATH)
    source.add_argument("--synthetic", type=int, metavar="ROWS", help="Use fake data instead")
    train.add_argument("--sample", type=float, help="Fraction of patients to keep, e.g. 0.05")
    train.add_argument("--trials", type=int, default=25)
    train.add_argument("--cv-folds", type=int, default=3)
    train.add_argument("--seed", type=int, default=DEFAULT_SEED)
    train.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    train.add_argument("--no-mlflow", action="store_true")
    train.add_argument(
        "--no-report", action="store_true", help="Skip the HTML report and model card"
    )
    train.add_argument(
        "--gate",
        action="store_true",
        help="Exit with an error if gradient boosting does not beat the baseline in CV",
    )
    api_docs = commands.add_parser("api-docs", help="Write the static API reference page")
    api_docs.add_argument("--out", type=Path, default=Path("site/api"))
    api_docs.add_argument("--model-version", help="Release tag to name on the page")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.command == "api-docs":
        from readmission_risk.apidocs import build_api_docs

        print(f"Wrote {build_api_docs(args.out, args.model_version)}")
        return 0

    from readmission_risk import data

    if args.command == "download":
        path = data.download(args.data)
        print(f"Saved {path} (sha256 {data.file_sha256(path)})")
        return 0

    from readmission_risk.train import TrainConfig, train

    if args.synthetic:
        from readmission_risk.synthetic import make_synthetic

        frame, sha, source = make_synthetic(args.synthetic, seed=args.seed), None, "synthetic"
    else:
        frame, sha, source = data.load(args.data), data.file_sha256(args.data), "uci"
    config = TrainConfig(
        seed=args.seed,
        trials=args.trials,
        cv_folds=args.cv_folds,
        sample=args.sample,
        out_dir=args.out,
        use_mlflow=not args.no_mlflow,
        extra={"data_source": source},
    )
    result = train(frame, config, data_sha256=sha)
    metrics = result.metrics
    if not args.no_report:
        from readmission_risk.report import build_report

        build_report(result, frame, config)
        logging.info("Wrote the report and model card to %s", config.out_dir)
    print(
        json.dumps(
            {k: metrics[k] for k in _PRINTED if k in metrics},
            indent=2,
        )
    )
    if args.gate and not metrics["beats_baseline"]:
        print("Gate failed: gradient boosting did not beat the baseline", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
