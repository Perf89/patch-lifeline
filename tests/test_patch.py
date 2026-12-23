import hashlib
import json
from itertools import combinations, product

import pytest
from glsim.state import TxStatus


WIRE = "C1:FOH>RED,C2:RED>AIR,C3:FOH>BLUE,C4:BLUE>AIR,C5:FOH>ALT,C6:ALT>AIR,C7:FOH>ISO,C8:ISO>AIR"
LOG = ("C1:Clean audio is passing now.|C2:Repaired and now passing clean audio.|"
       "C3:Clean signal confirmed now.|C4:Unplugged, no audio passes.|"
       "C5:Passing clean audio now.|C6:Broken, no usable audio now.|"
       "C7:Clean audio is passing now.|C8:Not tested yet.")
STATES = dict(zip(["C" + str(i) for i in range(1, 9)],
                  ["UP", "UP", "UP", "DOWN", "UP", "DOWN", "UP", "UNKNOWN"]))


def setup_report(chain, mapping, wire=WIRE, log=LOG):
    chain.respond = lambda *_: {"ok": mapping}
    return chain.call("record", wire, log)


def read(chain, key, outage="", a="FOH", b="AIR"):
    return json.loads(chain.call("diagnose", key, a, b, outage))


def test_order_independent_vote_and_scenarios(chain):
    def handle(req, i):
        assert "Not tested yet." in req["prompt"]
        return {"ok": dict(reversed(list(STATES.items()))) if i % 2 else STATES}

    chain.respond = handle
    result = chain.vote(WIRE, LOG)
    assert result.status == TxStatus.FINALIZED and result.votes == ["agree"] * 5
    k = result.result
    report = chain.call("get_report", k)
    assert hashlib.sha256(report.encode()).hexdigest() == k
    assert json.loads(report)["states"] == STATES
    assert chain.call("find_report", ",".join(reversed(WIRE.split(","))),
                      "|".join(reversed(LOG.split("|")))) == k
    r = read(chain, k)
    assert r["status"] == "BOUNDED" and r["unknown"] == ["C8"]
    assert r["confirmed"]["single_points"] == ["C1", "C2"]
    assert r["confirmed"]["two"] == {
        "status": "REPAIR", "cost": 1, "repairs": ["C4"], "mandatory": [],
        "alternatives": 2, "paths": [["C1", "C2"], ["C3", "C4"]]}
    assert r["if_unknown_up"]["two"]["status"] == "LIVE"
    assert read(chain, k, "C3")["confirmed"]["two"]["mandatory"] == ["C6"]
    cut = read(chain, k, "C1")["confirmed"]
    assert cut["one"]["cost"] == 1 and cut["two"]["mandatory"] == ["C4", "C6"]
    assert not cut["single_points"]
    assert read(chain, k, "C8")["status"] == "RESOLVED"
    assert read(chain, k, a="AIR", b="FOH")["confirmed"]["one"]["status"] == "NO_LAYOUT"
    assert len(chain.calls) == 6


def test_dissent_does_not_move_lookup(chain):
    old = setup_report(chain, STATES)
    before = chain.call("get_report", old)
    chain.calls.clear()
    chain.respond = lambda _, n: {"ok": dict(STATES, C4="UP") if n == 1 else STATES}
    vote = chain.vote(WIRE, LOG)
    assert vote.status == TxStatus.UNDETERMINED and vote.votes == ["disagree"] * 5
    assert chain.read_restored("find_report", WIRE, LOG) == old
    assert chain.read_restored("get_report", vote.result) == ""
    assert chain.read_restored("get_report", old) == before


def test_receipts_survive_new_consensus(chain):
    old = setup_report(chain, STATES)
    new = setup_report(chain, dict(STATES, C4="UP"))
    assert old != new and chain.call("find_report", WIRE, LOG) == new
    assert read(chain, old)["confirmed"]["two"]["cost"] == 1
    assert read(chain, new)["confirmed"]["two"]["cost"] == 0
    assert read(chain, "absent")["status"] == "UNKNOWN_REPORT"
    assert read(chain, old, "C9")["status"] == "INVALID_OUTAGE"
    assert read(chain, old, a="AIR")["status"] == "INVALID_ENDPOINT"
    assert read(chain, old, b="X")["status"] == "INVALID_ENDPOINT"


def build(chain, pairs, bits):
    states = {f"C{i+1}": value for i, value in enumerate(bits)}
    wire = ",".join(f"C{i+1}:{p}" for i, p in enumerate(pairs))
    log = "|".join(k + (":Clean audio now." if v == "UP" else ":Broken.") for k, v in states.items())
    return setup_report(chain, states, wire, log)


def test_shared_trunk_and_cycle(chain):
    pairs = ["FOH>A", "A>B", "A>C", "B>A", "B>AIR", "C>AIR"]
    key = build(chain, pairs, ["UP"] * len(pairs))
    case = read(chain, key)["confirmed"]
    assert case["single_points"] == ["C1"]
    assert case["two"]["status"] == "NO_LAYOUT"
    assert read(chain, key, "C1")["confirmed"]["one"]["status"] == "NO_LAYOUT"


def test_parallel_and_worst_branching(chain):
    k = build(chain, ["FOH>AIR"] * 12, ["DOWN"] * 12)
    result = read(chain, k)["confirmed"]["two"]
    assert result["alternatives"] == 66 and result["mandatory"] == []
    k = build(chain, ["FOH>A"] * 3 + ["A>B"] * 3 + ["B>C"] * 3 + ["C>AIR"] * 3,
              ["UP"] * 12)
    assert read(chain, k)["confirmed"]["two"]["status"] == "LIVE"


def test_all_32_failure_patterns_against_cut_enumeration(chain):
    # Independent oracle: every directed source/sink cut needs >= target live edges.
    pairs = ["FOH>A", "A>AIR", "FOH>B", "B>AIR", "A>B"]
    cuts = []
    for middle in [set(), {"A"}, {"B"}, {"A", "B"}]:
        left = {"FOH"} | middle
        cuts.append({f"C{i+1}" for i, p in enumerate(pairs)
                     if p.split(">")[0] in left and p.split(">")[1] not in left})
    for bits in product(["UP", "DOWN"], repeat=5):
        k = build(chain, pairs, bits)
        actual = read(chain, k)["confirmed"]
        broken = {f"C{i+1}" for i, b in enumerate(bits) if b == "DOWN"}
        for n, label in [(1, "one"), (2, "two")]:
            for size in range(len(broken) + 1):
                valid = [set(kit) for kit in combinations(sorted(broken), size)
                         if all(len(cut - (broken - set(kit))) >= n for cut in cuts)]
                if valid:
                    break
            got = actual[label]
            assert got["cost"] == size and got["alternatives"] == len(valid)
            assert got["mandatory"] == sorted(set.intersection(*valid))
            assert set(got["repairs"]) == valid[0]
            used = set()
            for path in got["paths"]:
                node = "FOH"
                for cable in path:
                    start, node2 = pairs[int(cable[1:]) - 1].split(">")
                    assert start == node and cable not in used
                    used.add(cable)
                    node = node2
                assert node == "AIR"
            assert used & broken == valid[0]


@pytest.mark.parametrize("wiring,notes", [
    ("", ""), ("C1:A>A", "C1:OK"), ("C1:A>B,C1:A>B", "C1:OK"),
    ("C0:A>B", "C0:OK"), ("C1:a>B", "C1:OK"), ("C1:A>B>C", "C1:OK"),
    (WIRE, "C1:OK"), (WIRE, LOG + "|C1:OK"), (WIRE, LOG + "|C9:OK"),
    ("C1:A>B", "C1:See C2"), ("C1:A>B", "C1:"), ("C1:A>B", "C1:" + "x"*141),
    ("C1:A>B", "C1:Audio\nOK"), (",".join(f"C{i}:A>B" for i in range(1, 14)), "C1:OK")
])
def test_invalid_input_before_model(chain, wiring, notes):
    with pytest.raises(Exception, match="Check wiring"):
        chain.call("record", wiring, notes)
    assert not chain.calls and chain.call("find_report", wiring, notes) == ""


@pytest.mark.parametrize("bad", [[], {}, {"C1": "UP"}, dict(STATES, C1="MAYBE"),
                                 dict(STATES, C9="UP"), dict(STATES, C4=1), dict(STATES, C2=["UP"])])
def test_unusable_model_result(chain, bad):
    with pytest.raises(Exception, match="No valid status map"):
        setup_report(chain, bad)
    assert not chain.call("find_report", WIRE, LOG)
