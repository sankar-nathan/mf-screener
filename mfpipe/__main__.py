import argparse
import logging
import sys
from .pipeline import Run


def main():
    p = argparse.ArgumentParser(prog="mfpipe", description="Mutual fund screener data pipeline")
    p.add_argument("command", choices=["run"], help="run: update data, compute measures, export the site data")
    p.add_argument("--store", default="store", help="folder with the Parquet data store")
    p.add_argument("--site", default="site", help="web app folder; data is written to <site>/data")
    p.add_argument("--mode", default="auto", choices=["auto", "mirror", "offline"],
                   help="auto: AMFI first, mirrors as backup; mirror: GitHub mirrors only; offline: no downloads")
    p.add_argument("--navall-file", help="use a saved AMFI NAVAll.txt instead of downloading it")
    p.add_argument("--no-history", action="store_true", help="skip writing per-fund chart files")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    health = Run(a.store, a.site, a.mode, history=not a.no_history, navall_file=a.navall_file).run()
    sys.exit(0 if health["ok"] else 1)


if __name__ == "__main__":
    main()
