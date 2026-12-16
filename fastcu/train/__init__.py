"""Training side of the pilot: three trainable model families that share one data
pipeline, one training loop and one evaluation path.

  python -m fastcu.train.run --config configs/<x>.yaml --out runs/<name> [--device cpu|mps|cuda] [--max-steps N]
  python -m fastcu.evaluate --set data/golden/real-v1 --models stream@runs/<name> --query heard

Families (see families() in fastcu/train/families.py):
  stream    StreamPicker: late interaction over cached option tokens, separate state
            channel, learned fixed answers, slot pointers (docs/streampicker.md)
  bienc     fine-tuned bi-encoder: pooled cosine with temperature over the whole screen
  crossenc  fine-tuned cross-encoder, listwise over a 32-candidate shortlist
"""
