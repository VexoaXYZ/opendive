"""fastcu.live.weights: fetch a pair's weight files from the private weights repo and verify them."""
import hashlib
import os

import pytest

from fastcu.live import pairs as PR
from fastcu.live import weights as W


@pytest.fixture
def toy(monkeypatch):
    files = {"runs/toy/best/model.pt": b"small model", "results/toy/run/best/adapter_model.safetensors": b"adapter"}
    monkeypatch.setitem(PR.PAIRS, "toy", {"weights": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}})
    return files


def _downloader(files, calls):
    def download(repo, rel, root):
        calls.append((repo, rel))
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "wb") as f:
            f.write(files[rel])
    return download


def test_ensure_fetches_only_what_is_missing_and_verifies(toy, tmp_path):
    root, calls, log = str(tmp_path), [], []
    assert set(W.status("toy", root).values()) == {"missing"}
    st = W.ensure("toy", root, repo="someone/weights", download=_downloader(toy, calls), log=log.append)
    assert set(st.values()) == {"ok"} and [r for _, r in calls] == list(toy) and calls[0][0] == "someone/weights"
    assert len(log) == 2 and "fetching" in log[0]
    calls.clear()
    assert set(W.ensure("toy", root, download=_downloader(toy, calls)).values()) == {"ok"} and calls == []
    os.remove(os.path.join(root, "runs/toy/best/model.pt"))
    W.ensure("toy", root, download=_downloader(toy, calls), log=log.append)
    assert [r for _, r in calls] == ["runs/toy/best/model.pt"]


def test_ensure_never_overwrites_a_different_file_and_rejects_a_bad_download(toy, tmp_path):
    root = str(tmp_path)
    p = os.path.join(root, "runs/toy/best/model.pt")
    os.makedirs(os.path.dirname(p))
    with open(p, "wb") as f:
        f.write(b"someone's other checkpoint")
    with pytest.raises(W.WeightsError, match="not overwritten"):
        W.ensure("toy", root, download=_downloader(toy, []))
    assert open(p, "rb").read() == b"someone's other checkpoint"
    os.remove(p)
    bad = {**toy, "runs/toy/best/model.pt": b"corrupted"}
    with pytest.raises(W.WeightsError, match="missing or wrong"):
        W.ensure("toy", root, download=_downloader(bad, []), log=lambda m: None)

    def offline(repo, rel, root):
        raise OSError("no network")
    os.remove(p)
    with pytest.raises(W.WeightsError, match="hf auth login"):
        W.ensure("toy", root, download=offline, log=lambda m: None)


def test_every_real_pair_lists_its_weight_files_with_sha256():
    for name in ("v2", "v3a"):
        p = PR.pair(name)
        w = p["weights"]
        assert f"{p['small_ckpt']}/best/model.pt" in w and f"{p['adapter']}/adapter_model.safetensors" in w
        assert all(len(v) == 64 and int(v, 16) >= 0 for v in w.values())
        local = W.status(name)
        assert "different" not in local.values()          # whatever is on this machine is the recorded file


def test_cli_check_reports_missing_files(toy, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(W, "ROOT", str(tmp_path))
    monkeypatch.setattr(W.status, "__defaults__", (PR.DEFAULT_PAIR, str(tmp_path)))
    assert W.main(["--pair", "toy", "--check"]) == 1
    assert "missing" in capsys.readouterr().out
    assert W.main(["--pair", "nope", "--check"]) == 1


def test_slot_fillers_are_registered_with_every_file_and_the_default_is_the_live_one():
    from fastcu.live import slots as SL
    assert PR.DEFAULT_SLOTS == "slots-v2" and set(PR.SLOT_FILLERS) >= {"slots-v1", "slots-v2"}
    assert PR.slot_filler(PR.DEFAULT_SLOTS)["path"] == SL.DEFAULT_LEARNED == "runs/slots-v2/final"
    for name, s in PR.SLOT_FILLERS.items():
        w = W.files(name)
        assert w is s["weights"] and all(r.startswith(s["path"] + "/") for r in w)
        for f in ("encoder/model.safetensors", "encoder/tokenizer.json", "encoder/config.json", "head.pt", "meta.json"):
            assert f"{s['path']}/{f}" in w
        assert all(len(v) == 64 and int(v, 16) >= 0 for v in w.values())
        assert "different" not in W.status(name).values()   # whatever is on this machine is the recorded file
        local = os.path.join(PR.ROOT, s["path"])
        if os.path.isdir(local):                              # every file of the folder is listed
            on_disk = {os.path.relpath(os.path.join(d, f), PR.ROOT) for d, _, fs in os.walk(local) for f in fs}
            assert on_disk == set(w)
    assert PR.slot_filler_for_path("runs/slots-v1/final") == "slots-v1"
    assert PR.slot_filler_for_path(os.path.join(PR.ROOT, "runs/slots-v2/final/")) == "slots-v2"
    assert PR.slot_filler_for_path("none") is None and PR.slot_filler_for_path("runs/other") is None
    with pytest.raises(ValueError):
        W.files("nope")


def test_ensure_slot_filler_fetches_a_registered_folder_only(tmp_path, monkeypatch):
    files = {"runs/sl/final/head.pt": b"head", "runs/sl/final/encoder/model.safetensors": b"enc"}
    monkeypatch.setitem(PR.SLOT_FILLERS, "sl", {"path": "runs/sl/final",
                                                "weights": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}})
    root, calls = str(tmp_path), []
    assert W.ensure_slot_filler("none", root) is None and W.ensure_slot_filler("runs/elsewhere", root) is None
    st = W.ensure_slot_filler("runs/sl/final", root, download=_downloader(files, calls), log=lambda m: None)
    assert set(st.values()) == {"ok"} and sorted(r for _, r in calls) == sorted(files)
    calls.clear()
    assert set(W.ensure_slot_filler("runs/sl/final", root, download=_downloader(files, calls)).values()) == {"ok"}
    assert calls == []


def test_upload_skips_files_already_in_the_repo(toy, tmp_path):
    from types import SimpleNamespace as NS
    root = str(tmp_path)
    W.ensure("toy", root, download=_downloader(toy, []), log=lambda m: None)
    small, adapter = list(toy)

    class Api:
        commits = []

        def list_repo_tree(self, repo, recursive=True):
            return [NS(path=adapter, blob_id="x", lfs=NS(sha256=hashlib.sha256(toy[adapter]).hexdigest())),
                    NS(path="runs/toy", tree_id="t")]

        def create_commit(self, repo_id, commit_message, operations):
            self.commits.append([op.path_in_repo for op in operations])
    api = Api()
    assert W.upload("toy", root, repo="someone/weights", api=api, log=lambda m: None) == [small]
    assert api.commits == [[small]]


def test_cli_covers_the_pair_and_the_default_slot_filler(toy, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(W.status, "__defaults__", (PR.DEFAULT_PAIR, str(tmp_path)))
    assert W.main(["--pair", "toy", "--check"]) == 1
    out = capsys.readouterr().out
    assert "runs/toy/best/model.pt" in out and "runs/slots-v2/final/encoder/model.safetensors" in out
    assert W.main(["--pair", "toy", "--slots", "none", "--check"]) == 1
    assert "slots-v2" not in capsys.readouterr().out
