"""Post-training of the d1 decision models as the "which" picker (LoRA, listwise loss).

model.py: the trainable wrapper (the model's own prompt and readout with gradients, LoRA,
adapter save / load, the evaluation picker `<base>@<path>`). train.py: the training loop and
its config defaults. Design and launch plan: docs/posttrain.md.
"""
