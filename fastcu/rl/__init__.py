"""Reinforcement learning on the timing decision (act / wait / hand off / none).

env.py        the replay environment and its reward (episodes = steps of a command)
objective.py  exact expected return of a step (differentiable), sampled REINFORCE
train.py      fine-tune a supervised checkpoint (or the pretrained encoder) on the return
threshold.py  the simple alternative: a wait offset fitted on DEV to maximise the same return
See docs/rl.md.
"""
