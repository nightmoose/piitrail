# Reused code and data

The project was started on Nov 25, 2026. The pieces below were written earlier, by the same author or by others, and are reused under their licenses.

| What | From | License | Where it lives here | Changes |
|---|---|---|---|---|
| Table-level SQL lineage helpers (`_name`, `_target`, `statement_edges`) | [nightmoose/ghostlog](https://github.com/nightmoose/ghostlog) `ghostlog/lineage.py` @ `b98ab67` | MIT | `piitrail/_ghostlog.py` | `statement_edges` now takes a parsed statement and also handles plain `SELECT` files (exits). The `Lineage` class and the tombstone helpers were not reused. |
| Contract files `hubspot-contacts`, `stripe-customers`, `shopify-orders` | [nightmoose/contractgate](https://github.com/nightmoose/contractgate) `catalog/seeds/*/contract.yaml` @ `9fe9470` | MIT | `demo/acme/contracts/` | Copied unchanged, with a one-line source comment added at the top. |

Everything else (column-level lineage, masking detection, the Relate graph model and queries, the CLI, the Acme demo SQL, and the tests) is new work for this project.

The Acme demo pipeline (`demo/acme/sql`, `demo/acme/exits`, `demo/acme/contracts/acme-support-tickets.yaml`) was written new for this project. Its fictional company name echoes the demo in the author's earlier [lineagegate](https://github.com/nightmoose/lineagegate) project (MIT), but no lineagegate code or data is included.

Third-party libraries: [Relate](https://github.com/relatedb/relate) (`relate-db`, Apache-2.0), [sqlglot](https://github.com/tobymao/sqlglot) (MIT), [PyYAML](https://github.com/yaml/pyyaml) (MIT), and pytest (MIT) for tests.
