---
title: The batch queue
description: Add a list of prompts, pick concepts as they come in, and manage the queue.
sidebar:
  order: 7
---

The **Queue** tab works through several prompts in a row. The number next to *Queue* in the top bar is how many
jobs are waiting or running.

## Adding a batch

Under **Add a batch**:

1. Type **one prompt per line**. Each line gets its own token counter
   ([Long prompts](/docs/using/long-prompts/)).
2. Pick a **Style for the whole batch**.
3. Choose the switches. They're the same as on the Create tab, for the whole batch:
   - **Weighting**, **Remove thin strands**, **Extra views** (with its own sub-switches).
   - **Auto-pick**: cast the first concept that passes the crop check, without asking. Off by default. Leave it off
     to pick each one yourself.
   - **Review cutout**, **Review shells** and **Review views** work only without auto-pick: an auto-pick batch never
     stops for a review.
4. Press **Add to queue**.

Under the button, Caster.Ink estimates how long the batch takes, from the stage times measured on the development
computer.

Each prompt draws four concepts first. The queue runs jobs in the order they were added, one at a time: adding
the batch queues every prompt's concepts at once, and a cast joins the end of the queue when its concept is picked.
So the concepts are usually all drawn before the first cast starts.

## The queue

![The Queue tab: Add a batch on the left; on the right, three batch prompts under Waiting for you, each with a Pick button, and finished jobs below.](../../../../assets/docs/queue.png)

| List | What's in it |
|---|---|
| **Now** | The job that's running, with its current step. A cutout being made on the CPU shows here too. |
| **Waiting for you** | Casts that wait for you: *Concepts* to pick, a *Cutout*, *Pieces* or *Views* to review. **Pick** or **Review** opens it on the Create tab. |
| **Up next** | Jobs waiting their turn. **↑** and **↓** change the order; **Cancel** takes one out. |
| **Finished** | The last 30 finished jobs, newest first. A finished cast's earlier steps fold under one row. |

**Pause queue** stops new jobs from starting; the one running finishes. **Resume queue** goes on. A paused queue
stays paused after a restart.

With auto-pick on, a prompt where none of the four takes passes the crop check waits under **Waiting for you**, so
you can pick or **Draw 4 more**.

## Failed and cancelled jobs

A failed or cancelled job shows under Finished with the first line of its error and a **Retry** button, which runs
the failed step again. After running out of memory during the cutout, a batch cast retries in safe mode by itself
(see [Settings: Memory](/docs/settings/#memory)). More in [Troubleshooting](/docs/help/troubleshooting/).

## The queue survives a restart

The queue is saved in the library. If Caster.Ink is closed while jobs are waiting or running, they're queued again
the next time it starts, and start by themselves.
