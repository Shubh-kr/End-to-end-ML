"""Command line: ``readmission-risk download`` and ``readmission-risk train``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from readmission_risk.config import DEFAULT_DATA_PATH, DEFAULT_OUT_DIR, DEFAULT_SEED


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
        "--gate",
        action="store_true",
        help="Exit with an error if gradient boosting does not beat the baseline in CV",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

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
    metrics = train(frame, config, data_sha256=sha)
    print(
        json.dumps(
            {k: metrics[k] for k in ("test", "baseline", "beats_baseline", "splits", "cohort")},
            indent=2,
        )
    )
    if args.gate and not metrics["beats_baseline"]:
        print("Gate failed: gradient boosting did not beat the baseline", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
