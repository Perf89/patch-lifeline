import sys
import tempfile
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from glsim.consensus import run_consensus
from glsim.engine import SimEngine
from glsim.state import StateStore
from gltest.direct import loader, sdk_loader


@pytest.fixture
def windows_stdin(monkeypatch, tmp_path):
    """GLSim 0.29.2 unlinks the stdin file while fd 0 still refers to it."""
    pending = []
    original = loader._inject_message_to_fd0

    def inject(vm):
        with patch.object(tempfile, "mkstemp", partial(tempfile.mkstemp, dir=tmp_path)):
            try:
                original(vm)
            except PermissionError as error:
                if error.winerror != 32 or Path(error.filename).parent != tmp_path:
                    raise
                pending.append(Path(error.filename))

    if sys.platform == "win32":
        monkeypatch.setattr(loader, "_inject_message_to_fd0", inject)
    yield
    for file in pending:
        file.unlink(missing_ok=True)


@pytest.fixture
def chain(monkeypatch, windows_stdin):
    # This runner is in the legacy universal bundle. Pin it even on a warm SDK cache.
    monkeypatch.setattr(sdk_loader, "list_cached_versions", lambda: ["v0.2.16"])
    path = Path(__file__).resolve().parents[1] / "contracts" / "patch_lifeline.py"
    calls = []
    state = SimpleNamespace()

    def handle(request):
        calls.append(request)
        return state.respond(request, len(calls))

    engine = SimEngine(StateStore(seed="patch-lifeline"), llm_handler=handle)
    engine.activate()
    try:
        addr, proxy = engine.deploy(str(path))

        def call(method, *args):
            return engine.call_method(addr, method, list(args))

        def vote(*args):
            return run_consensus(
                engine, lambda: (call("record", *args), b""),
                num_validators=5, max_rotations=1,
            )

        def read_restored(method, *args):
            # GLSim 0.29.2 restores the storage manager on disagreement, but its
            # old proxy still points into the discarded leader state. Read the
            # restored root directly, without invoking __init__ or writing data.
            from genlayer.py.storage import ROOT_SLOT_ID
            from genlayer.py.storage._internal.generate import _storage_build

            storage = engine._storages[addr.lower()]
            descriptor = _storage_build(type(proxy._instance), {})
            restored = descriptor.get(storage.get_store_slot(ROOT_SLOT_ID), 0)
            return getattr(restored, method)(*args)

        state.read_restored = read_restored
        state.calls, state.call, state.vote = calls, call, vote
        yield state
    finally:
        engine.deactivate()
