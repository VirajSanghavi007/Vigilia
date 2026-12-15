import sys
from pathlib import Path


def launch() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from vigilia.desktop.window import main

    return main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(launch())
