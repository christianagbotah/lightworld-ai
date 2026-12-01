# Directive 012 consolidated bundle preflight

This read-only review tool is intended for the exact package reported at
a80fcb6, not an arbitrary later release. Run in a disposable, isolated
environment with sufficient disk, memory and process limits. It does not
run recovered application code, install dependencies, contact a network,
check out files, or push refs.

    python3 research/lumi_lab/recovery_v1/preflight.py \
        /path/to/lightworld-ai-d012-consolidated.bundle \
        /path/to/SHA256SUMS.txt

Exit codes: 0 = structural preflight passed with no heuristic findings;
1 = refused input or history mismatch; 2 = manual review required.
None of these results authorizes a push.

Checks:
- Verify the exact bundle checksum entry and file-size budget.
- Verify exactly the four expected refs and pinned main commit; match the
  three reported abbreviated development commit IDs.
- Import into a temporary bare Git store and run full strict fsck.
- Verify seven recovery commits and one integration commit; confirm both
  canonical and runtime histories are ancestors of the consolidated tip.
- Verify that the required runtime, math planning and evidence files exist.
- Scan incremental reachable commit/blob contents and changed paths for
  candidate credentials, sensitive filenames, large or binary objects.
  Include content deleted in later commits. Return only object IDs and
  rule identifiers (or path hashes), never matching secret values.

Limitations: checksums and abbreviated commit IDs do not authenticate a
publisher. The local manifest may list other deliverables not supplied
here; only the bundle's checksum is verified. Heuristic scanning cannot
prove absence of confidential data, secret variants, embedded archives or
other unsafe content. Git pack decompression may exceed compressed file
size, so enforce external resource limits. Review original source and all
outstanding commit trees manually, including workflow changes, symlinks,
submodules, confidential evaluation records and artifact provenance.
Compare full commit IDs against trusted delivery metadata. Do not publish
a suspicious history to the public GitHub repository.

Then, only after review, recover the exact original refs, create a reviewed
integration branch without dropping either history, run hosted Foundation
CI and the actual isolated beta-overlay rehearsal. Run the frozen
LUMI-MATH-001 workflow without retuning. Do not mistake an offline
protocol test, a synthetic model score or a clean scan for qualification.

The included six tests use disposable synthetic repositories, including
a deliberately fake token deleted in subsequent history. They do not
verify the real consolidated package. The actual bundle is still missing.
