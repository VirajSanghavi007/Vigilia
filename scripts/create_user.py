"""Create a dashboard user (asks for the password at a hidden prompt).

Thin CLI over vigilia.infra.db.users (see its docstring).

    python scripts/create_user.py alice --display-name "Alice Ng" --role analyst
"""

import sys

from vigilia.infra.db.users import main

if __name__ == "__main__":
    sys.exit(main())
