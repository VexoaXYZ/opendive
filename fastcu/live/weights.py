"""Fetch a model pair's and the slot filler's weights without any AWS sign-in.

  python -m fastcu.live.weights                 # the live pair + the default slot filler: download what is missing, check sha256
  python -m fastcu.live.weights --pair v2
  python -m fastcu.live.weights --slots slots-v1   # another registered slot filler ('none': the pair only)
  python -m fastcu.live.weights --check         # only verify what is on disk (exit 1 if missing / different)
  python -m fastcu.live.weights --upload        # maintainer: push the local files to the weights repo

The weights are not in git. They live in a PRIVATE Hugging Face model repo (WEIGHTS_REPO, override with
FASTCU_WEIGHTS_REPO) under the same relative paths as in this repository, so a download drops each file
where the code expects it. The Hugging Face sign-in on a machine (`hf auth login`, once) does not expire
the way the AWS console sign-in does. Every file is checked against the sha256 in fastcu/live/pairs.py
(PAIRS for the model pairs, SLOT_FILLERS for the slot fillers: every file of the checkpoint folder).
`python -m fastcu.live` calls `ensure` itself when a default checkpoint or the slot filler it uses is missing.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys

from .pairs import DEFAULT_PAIR, DEFAULT_SLOTS, PAIRS, ROOT, SLOT_FILLERS, pair, slot_filler, slot_filler_for_path

WEIGHTS_REPO = os.environ.get("FASTCU_WEIGHTS_REPO", "sahilmahendrakar/fastcu-weights")


class WeightsError(RuntimeError):
    pass


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def files(name: str) -> dict[str, str]:
    """relative path -> sha256 of a model pair (PAIRS) or a slot filler (SLOT_FILLERS) by name."""
    if name in PAIRS:
        return pair(name)["weights"]
    if name in SLOT_FILLERS:
        return slot_filler(name)["weights"]
    raise ValueError(f"unknown model pair or slot filler {name!r}; known: {sorted(PAIRS) + sorted(SLOT_FILLERS)}")


def status(name: str = DEFAULT_PAIR, root: str = ROOT) -> dict[str, str]:
    """relative path -> "ok" | "missing" | "different" for every weight file of the pair / slot filler."""
    out = {}
    for rel, want in files(name).items():
        p = os.path.join(root, rel)
        out[rel] = "missing" if not os.path.exists(p) else "ok" if sha256(p) == want else "different"
    return out


def ensure(name: str = DEFAULT_PAIR, root: str = ROOT, repo: str | None = None, download=None, log=print) -> dict[str, str]:
    """Download the pair's (or slot filler's) missing weight files from the weights repo and verify every file.
    A file that exists with another sha256 is NOT overwritten (WeightsError). `download(repo, rel, root)`
    is injectable for tests."""
    repo = repo or WEIGHTS_REPO
    st = status(name, root)
    bad = [r for r, s in st.items() if s == "different"]
    if bad:
        raise WeightsError(f"{name}: these files differ from the expected sha256 (not overwritten): {bad}")
    missing = [r for r, s in st.items() if s == "missing"]
    if missing:
        download = download or _hf_download
        for rel in missing:
            log(f"weights: fetching {rel} from {repo}")
            try:
                download(repo, rel, root)
            except Exception as e:  # noqa: BLE001  (network, sign-in, missing file: one message for the user)
                raise WeightsError(f"could not fetch {rel} from the Hugging Face repo {repo}: {type(e).__name__}: {e}. "
                                   f"Sign in once with `hf auth login` (an account that can read {repo}).") from e
        st = status(name, root)
        bad = [r for r, s in st.items() if s != "ok"]
        if bad:
            raise WeightsError(f"{name}: after the download these files are missing or wrong: {bad}")
    return st


def ensure_slot_filler(path: str | None, root: str = ROOT, **kw) -> dict[str, str] | None:
    """`python -m fastcu.live`: the slot filler folder it is about to load, fetched and checked when it is a
    registered one (SLOT_FILLERS) with a file missing. None for "none" or an unregistered folder (loaded as is)."""
    name = slot_filler_for_path(path)
    if name is None:
        return None
    st = status(name, root)
    return ensure(name, root, **kw) if "missing" in st.values() else st


def _hf_download(repo: str, rel: str, root: str) -> None:
    from huggingface_hub import hf_hub_download
    hf_hub_download(repo, filename=rel, local_dir=root)


def _git_blob_sha1(path: str) -> str:
    h = hashlib.sha1()
    h.update(b"blob %d\0" % os.path.getsize(path))
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def upload(name: str, root: str = ROOT, repo: str | None = None, log=print, api=None) -> list[str]:
    """Maintainer: push the pair's / slot filler's local weight files (sha256 must match pairs.py) to the weights
    repo, in one commit; files already there with the same content are skipped. Returns the uploaded paths."""
    repo = repo or WEIGHTS_REPO
    st = status(name, root)
    if any(s != "ok" for s in st.values()):
        raise WeightsError(f"{name}: local files are not the expected ones: {st}")
    if api is None:
        from huggingface_hub import HfApi
        api = HfApi()
    from huggingface_hub import CommitOperationAdd
    remote = {}
    for f in api.list_repo_tree(repo, recursive=True):
        if hasattr(f, "blob_id"):
            lfs = getattr(f, "lfs", None)
            remote[f.path] = (lfs.sha256 if lfs is not None else None, f.blob_id)
    want = files(name)
    todo = [rel for rel in st if remote.get(rel, (None, None))[0] != want[rel]
            and remote.get(rel, (None, None))[1] != _git_blob_sha1(os.path.join(root, rel))]
    for rel in st:
        if rel not in todo:
            log(f"weights: already there {rel}")
    if todo:
        api.create_commit(repo_id=repo, commit_message=f"{name}: {len(todo)} files",
                          operations=[CommitOperationAdd(path_in_repo=rel, path_or_fileobj=os.path.join(root, rel))
                                      for rel in todo])
        for rel in todo:
            log(f"weights: uploaded {rel}")
    return todo


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pair", default=DEFAULT_PAIR, help="model pair of fastcu/live/pairs.py ('none': skip)")
    ap.add_argument("--slots", default=DEFAULT_SLOTS,
                    help=f"slot filler of fastcu/live/pairs.py SLOT_FILLERS (default {DEFAULT_SLOTS}; 'none': skip)")
    ap.add_argument("--check", action="store_true", help="only verify the files on disk")
    ap.add_argument("--upload", action="store_true", help="maintainer: push the local files to the weights repo")
    a = ap.parse_args(argv)
    names = [n for n in (a.pair, a.slots) if n and n != "none"]
    ok = True
    for name in names:
        try:
            if a.upload:
                upload(name)
            st = status(name) if a.check or a.upload else ensure(name)
        except (WeightsError, ValueError) as e:
            print(str(e), file=sys.stderr)
            ok = False
            continue
        for rel, s in st.items():
            print(f"{s:9s} {rel}")
        ok = ok and all(s == "ok" for s in st.values())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
