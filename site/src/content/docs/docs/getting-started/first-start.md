---
title: First start
description: The setup screen, which shows the model licences and downloads the models the first time Caster.Ink starts.
sidebar:
  order: 6
---

The first time Caster.Ink starts, it opens on **Set up Caster.Ink**. It covers the app until every model it needs
is on your computer. This happens once.

The same screen comes back on a later start if a needed model goes missing, for example when the models folder
has moved.

![The setup screen: the three licences with their main points, the agree box and Accept, and below it the list of models to download.](../../../../assets/docs/setup.png)

## 1. Licences

The models aren't part of Caster.Ink: they come from huggingface.co and github.com and keep their own licences.
The screen lists them, what each one covers, and its main points. *Read the licence* opens the full text in your
browser.

| Licence | Covers |
|---|---|
| Tencent Hunyuan 3D 2.0 Community License | Hunyuan3D-2mini, Hunyuan3D-2.0, Hunyuan3D-2mv and the Hunyuan3D code |
| CreativeML Open RAIL++-M License | SDXL base 1.0 and SDXL-Lightning |
| MIT License and Apache License 2.0 | SDXL VAE (fp16 fix) and BiRefNet-lite (MIT); u2net (Apache-2.0) |

Tick *I have read these licences and I agree to follow them.* and press **Accept**. Nothing downloads before
that. The screen then shows the date you accepted. If the licence text on the screen changes in a later version,
Caster.Ink asks again.

:::caution
The Hunyuan3D licence does not apply in the European Union, the United Kingdom or South Korea. Use there isn't
licensed. More in [Licences](/docs/help/licences/).
:::

## 2. Download the models

The list shows each model, its size, and whether it's *To download*, *Partly there* or *On this computer*.

- **Hunyuan3D-2mv** is optional (4.6 GB). Tick it if you want to use
  [Extra views](/docs/using/extra-views/). You can leave it out now and get it later: see
  [Adding Hunyuan3D-2mv later](#adding-hunyuan3d-2mv-later).
- **Models folder** is where they go. By default that's `models\` in the install folder (or in the project folder,
  when running from source). To use another drive, type a folder and press **Save**, or press **Change…** to pick
  one. This is the same setting as *Models folder* in [Settings](/docs/settings/#models-folder).
- Under the folder, the screen says how much is still to download and how much space is free on that drive. When
  there isn't enough space, the Download button stays off.

Press **Download**. A progress bar shows how much has arrived and which file is downloading.

- **Pause** stops the download. **Resume** continues it.
- You can also close Caster.Ink while it downloads. The next start continues from where it stopped.
- If the download stops with an error (for example, the connection dropped), what was downloaded is kept and
  **Try again** continues from there.
- Every file is checked against the version Caster.Ink was tested with, so a broken or changed file isn't used.

When everything is there, the screen says *All models are on this computer.* Press **Start using Caster.Ink**.

:::note[Chose a new folder during setup?]
If you changed the models folder on this screen, Caster.Ink asks you to close it and start it again once the
download is done, so it loads the models from the new folder.
:::

Next: [Your first cast](/docs/getting-started/first-cast/).

## Adding Hunyuan3D-2mv later

The setup screen only opens by itself when a model that's always needed is missing, and Hunyuan3D-2mv is optional.
So once setup is done, Caster.Ink has no button yet to download Hunyuan3D-2mv afterwards. This is a known gap,
planned to be fixed. *Models folder* in [Settings](/docs/settings/#models-folder) lists it as missing until it's
there.

When running from source, starting Caster.Ink once with the environment variable `CASTER_ONLINE=1` lets it fetch a
missing model the first time it's used. This fetches the whole model folder from Hugging Face, including files
Caster.Ink doesn't load, so it's bigger than through the setup screen.
