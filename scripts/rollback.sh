#!/usr/bin/env bash
# Previous implementation did not actually select the verified previous tag.
# Refuse until immutable API/web image identities and schema compatibility
# have been reviewed and a complete rollback rehearsal has passed.
set -euo pipefail
echo "Rollback refused: automatic image rollback is not qualified. Follow reviewed operator recovery plan in deploy/beta/RUNBOOK.md." >&2
exit 1
