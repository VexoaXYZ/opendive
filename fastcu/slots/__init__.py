"""Learned slot filler: a small span extractor that fills the free-text slots of a picked route
("search the web for X", "type X", "text <recipient> <text>"). See results/slots-v1/README.md.

  data.py     slot examples from command sets, the standard split, dev de-duplication, value swap
  synth.py    template examples for overlay routes that the training sets never ask for
  model.py    SpanFiller (MiniLM-L6 + start/end head over the step's words), save / load, Filler
  train.py    training CLI (CPU)
  metrics.py  exact match, token F1, error types, intervals, McNemar
  report.py   every method on every set, latency, size -> results/slots-v1/report.{md,json}
"""
