"""Load a generated synthetic bank dataset into the Postgres ledger.

Thin CLI over vigilia.infra.db.loader (see its docstring).

    python scripts/load_bank_data_postgres.py --data data/synthetic/dev-7
"""

import sys

from vigilia.infra.db.loader import main

if __name__ == "__main__":
    sys.exit(main())
