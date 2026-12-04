---
title: Troubleshooting
description: What to do when Caster.Ink waits for the GPU, runs out of memory, a job fails, or a download stops.
sidebar:
  order: 1
---

## "Something else is using the GPU"

Before Caster.Ink loads a model, it asks `nvidia-smi` who is using the graphics card. If another program is on that
list, or more than 150 MiB of video memory is in use by something it can't name, a banner says:

> **Something else is using the GPU.** in use by *program* (PID *number*). Caster.Ink is waiting and has not started
> this job.

Caster.Ink waits for you; it doesn't check again by itself.

- Close the program the banner names, then press **Continue anyway**.
- **Continue anyway** without closing it also works, but the two share the video memory, and the cast may run out.
- **Cancel this job** takes the job out of the queue.

Programs that use the graphics card include games, launchers like Steam, browsers with hardware acceleration, and
video players. On laptops, Windows sometimes moves an ordinary program, even File Explorer, onto the NVIDIA card.

## A cast ran out of memory

Making the cutout and loading the 3D models at the same time can run out of RAM. The cast then stops with a message
that says what happened, the memory numbers, the likely cause and which programs used the most memory, and ends
with *What to do: close programs you don't need, then Retry.* Below it:

- **Retry** runs the failed step again.
- **Retry in safe mode** runs it again with the cutout made while the 3D models are out of memory. This takes about
  40–104 seconds longer.
- **Always cast in safe mode: Settings** opens the [Memory settings](/docs/settings/#memory).

Batch casts retry in safe mode by themselves by default; the cast then shows a note saying so.

**If the message says the background remover reached its cap,** the image itself needed more memory than the
remover is allowed. Safe mode doesn't help there: try a different image, or Retry.

**If it still runs out of memory in safe mode,** Caster.Ink writes a report to `logs\reports\`, and the message says
where, with a button that shows the report in File Explorer and a Discord invite for sending it to the developers.
The report is a text file with the Caster.Ink version, the cast's name (its date and the start of its prompt), the
step, your memory settings, the message, the memory numbers (including the names of the programs using the most
memory) and the error's traceback, which can include folder paths on your computer. It holds no images. Read it
before you send it.

## A job failed

A failed cast shows its error on the Create tab, and the Queue tab lists it under **Finished** with the first line of
the error. **Retry** (in either place) runs the failed step again; the steps before it aren't redone.

When a failure isn't about memory, the log has the details: **Settings → Log and version → Open the log file**.

## The texture step fails on a newer graphics card

The Windows setup program's texture module is compiled for RTX 20xx and GTX 16xx cards only. On other cards the
texture step is likely to fail (not tested). Installing [from source](/docs/getting-started/install-from-source/)
compiles the module for your card.

## The model download stopped

- With an error: what was downloaded is kept. Press **Try again**: it continues from there.
- After closing Caster.Ink: start it again. The setup screen continues where it stopped.
- **Download** is greyed out: either the licences aren't accepted yet, or there isn't enough free space on the
  drive. The screen says which. Free some space or choose another models folder.
- *Close Caster.Ink and start it again to use them*: you chose a new models folder on the setup screen. Restart
  Caster.Ink once.

## Windows warns about the setup program

The setup program isn't signed yet, so Windows SmartScreen may say *Windows protected your PC*. If you downloaded it
from caster.ink or the project's GitHub page, press **More info**, then **Run anyway**.

## The AppImage doesn't start (Linux)

It needs FUSE. Without it, unpack the AppImage and start it from there: see
[Install on Linux](/docs/getting-started/install-linux/#if-it-doesnt-start). The Linux version
[isn't ready](/docs/getting-started/install-linux/) yet.

## The first step of every job is slow

Caster.Ink loads the models in a separate GPU worker, and that worker closes after 60 seconds without work to free
the graphics card for other programs. So after a pause, *Loading the 3D models* or *Loading the concept model* comes
first again.

## Where to get help

- Search or ask in [GitHub Issues and Discussions](https://github.com/Caster-Ink/Caster.Ink/issues).
- Include the Caster.Ink version (**Settings → Log and version**) and, if you can, the end of `caster.log`.
