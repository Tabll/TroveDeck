"""Export only the current non-secret index descriptor for checkpoint manifests."""

import json

from .db import transaction
from .embedding import fence


def main():
    with transaction() as db:
        result = fence(db).current
    print(json.dumps(result))


if __name__ == "__main__":
    main()
