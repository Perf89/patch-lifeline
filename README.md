# Patch Lifeline

Can a broadcast desk lose a cable and still send two independent audio feeds? A list of working cables alone cannot answer that. Two attractive routes may share the same trunk. This GenLayer contract interprets patch notes once, then finds cable-disjoint routes and the smallest sets of repairs that make them possible.

[Contract source](contracts/patch_lifeline.py) · [Explorer](https://explorer-studio.genlayer.com/address/0x75842143eb7274220d27093acEbc8d762092f691) · [Deploy receipt](https://explorer-studio.genlayer.com/tx/0x84848ec46af1c3f2c2ab2cde11f76cbe435508cde20328433b7cf2bf8602e8e4) · [Report receipt](https://explorer-studio.genlayer.com/tx/0xb4980ecfbf3af76dbb8bdfd1f2071d57138e2b390fc5b20dcf741d7a48c8f558)

## Replay the finalized example

Both transactions finalized on Studionet (chain 61999) on 23 December 2026 using normal consensus. The [replay file](examples/studionet.json) contains the exact inputs and nine reads checked against finalized state. For JSON text returns, compare decoded values. The deployed source matches this file byte for byte.

| Field | Value |
| --- | --- |
| Contract | `0x75842143eb7274220d27093acEbc8d762092f691` |
| report_id | `9df028cc42b5a2aab7c3ed9f1c455ad90958966812690d9c2978edae410a6523` |
| Source SHA-256 | `e5a471ab082eb380609ae05b88caa358e991354c65b07d45dac3a6a9826eca3c` |

Read `get_report(report_id)` and then `diagnose(report_id, "FOH", "AIR", outage)` in [Studio](https://studio.genlayer.com/). Supply an empty string for the baseline. Excluding a cable removes it from both scenarios, including the repair options.

~~~text
        C1       C2
FOH -------- RED ---- AIR    both working
        C3       C4
FOH -------- BLUE --- AIR    C4 unplugged
        C5       C6
FOH -------- ALT ---- AIR    C6 broken
        C7       C8
FOH -------- ISO ---- AIR    C8 untested
~~~

| Outage | Minimum repairs for two confirmed routes | Mandatory cables |
| --- | --- | --- |
| Empty string | 1, either C4 or C6 | None |
| C3 | 1 | C6 |
| C1 | 2 | C4 and C6 |
| C8 | 1 | None |

The only confirmed live path initially uses C1 and C2. Removing either silences the confirmed feed. If C8 tests clean, the ISO path is already available and no repair is necessary. The contract exposes both bounds. It never counts an untested cable as working in the confirmed result.

## Data and consensus

The only write, `record(wiring, log)`, takes two strings. Here are the exact inputs used above.

~~~text
C1:FOH>RED,C2:RED>AIR,C3:FOH>BLUE,C4:BLUE>AIR,C5:FOH>ALT,C6:ALT>AIR,C7:FOH>ISO,C8:ISO>AIR
~~~

~~~text
C1:Clean audio is passing now.|C2:Repaired and now passing clean audio.|C3:Clean signal confirmed now.|C4:Unplugged, no audio passes.|C5:Passing clean audio now.|C6:Broken, no usable audio now.|C7:Clean audio is passing now.|C8:Not tested yet.
~~~

Use 1–12 unique cable labels C1 through C99. Endpoints start with an uppercase letter and contain up to eight uppercase letters or digits. Cables are directed. Parallel cables are allowed. Give every cable one printable English note of up to 140 characters. The separator is a vertical bar. Avoid other cable IDs inside notes. All input is public.

Each validator independently classifies the notes and compares the entire canonical mapping. Only UP, DOWN and UNKNOWN are accepted. Missing or extra labels and unsupported states fail the write. Wording is untrusted and model agreement cannot prove that a physical cable works. Use recent, factual operator reports. No inference runs during reads.

The ID binds the wiring, notes, states and schema. `find_report(wiring, log)` returns the latest ID for normalized inputs. Anyone can record a new assessment. Pin the returned ID to replay an earlier one. The example write reached majority agreement with three agreeing and two idle votes. Its finalized report was verified by reading it back.

## Repair semantics

For `confirmed`, unknown links are unavailable. For `if_unknown_up`, all unknown links work. Both scenarios enumerate simple paths. Removing cycles preserves or reduces repair cost. For two feeds, the contract checks every pair with no shared cable. Shared nodes are allowed, so power, equipment and common physical conduit failures require separate checks.

Repairs cost one per distinct DOWN cable. The answer counts different minimum repair sets and intersects them to identify mandatory work. The first lexicographic set is returned with its shortest witness, then cable order breaks ties. `NO_LAYOUT` means that even fixing every eligible cable cannot satisfy the target. `single_points` is the intersection of live routes, empty if none are live. Search is exponential in general, hence the twelve-cable limit.

## Run the tests

Use Python 3.12 in a fresh virtual environment. The simulator uses controlled model responses. The first run needs network access to obtain the pinned SDK.

~~~sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
GENVM_VERSION=v0.2.16 genvm-lint check contracts/patch_lifeline.py
python -m pytest -q
~~~

The 27 cases include parallel cables, a shared trunk, cycles, uncertain reports, validator dissent and malformed inputs. An independent directed-cut oracle checks both targets for every one of 32 fault patterns on a five-cable network. The Windows fixture defers cleanup of an open simulator input file. After a rejected vote the rollback check reads the restored storage root directly because GLSim 0.29.2 retains the original Python proxy.
