# Wake word on our own voices (Nithin)

The stock `hey_jarvis` model hears everyone: the TV, guests, and sometimes not our accents. There are
two levels of fixing that. **Do level 1 first**: it takes about 15 minutes for the whole team and
needs no GPU.

| | Level 1: verifier (recommended) | Level 2: full custom model (optional) |
|---|---|---|
| What | A small second check after "hey jarvis": was it one of us? | A new wake-word model |
| Data | Our recorded clips (this kit) | Thousands of synthetic TTS clips, plus our clips to test it |
| Where | On the laptop, about 1 minute | Free Google Colab, about 1 hour |
| Setting | `WAKE_VERIFIER=auto` (default) | `WAKE_WORD=path/to/model.onnx` |

## Level 1, step by step

### 1. Everyone records (about 5 minutes each)

On any laptop with the project and `requirements-desktop.txt` installed, in a quiet-ish room,
sitting where you usually sit:

```
python -m app.desktop.voice_training record --speaker nithin
python -m app.desktop.voice_training record --speaker hemanth
python -m app.desktop.voice_training record --speaker jai_surya
```

It asks for 12 × "Hey Jarvis" (normal, fast, slow, soft, from further away...), 6 × other speech
(Telugu, English, look-alikes such as "hey Travis") and 2 × room noise. Press Enter before each
clip; `r` + Enter redoes the last one; `q` stops.

### 2. Check the clips

```
python -m app.desktop.voice_training check
```

```
hemanth: 12/12 'Hey Jarvis', 8/8 other clips: needs more
   x positive/20261224-101500-03.wav: silent: check the mic (Windows sound settings) and record again
   x positive/20261224-101500-05.wav: too quiet: speak up or sit closer
nithin: 12/12 'Hey Jarvis', 8/8 other clips: ready
```

Delete the clips marked **x** and run `record` again. New clips are added; nothing is overwritten.

### 3. Friends send their clips to the main laptop

On Hemanth's laptop:

```
python -m app.desktop.voice_training pack --speaker hemanth
```

This makes `wake_hemanth.zip`. He sends it to Nithin on WhatsApp or Drive. On Nithin's laptop:

```
python -m app.desktop.voice_training import wake_hemanth.zip
```

Only `speaker/positive|negative/*.wav` files are taken from the zip; anything else is skipped.
Clips that are already there are skipped too, so importing twice is harmless.

### 4. Train and restart

```
python -m app.desktop.voice_training check     # everyone "ready"
python -m app.desktop.voice_training train
```

Then check it before restarting:

```
python -m app.desktop.voice_training evaluate
```

```
nithin: heard 12/12 'Hey Jarvis' (100%), woke by mistake on 0/8 other clips
hemanth: heard 8/12 'Hey Jarvis' (67%), woke by mistake on 0/8 other clips
   missed: 20261224-101500-04.wav, ...
Hard to hear: hemanth. Record more clips for them and train again, or lower WAKE_VERIFIER_THRESHOLD a little.
```

It runs every good clip through the same model and verifier Jarvis listens with. They are the clips it was
trained on, so real life will be a little worse; a low score here means "record more".

Then restart Jarvis (tray → Quit, then `install_jarvis.bat`). It picks up the verifier by itself.

- Someone isn't heard? They record more clips, then train again. Or lower `WAKE_VERIFIER_THRESHOLD` in `.env`.
- Want everyone (guests too) again? Set `WAKE_VERIFIER=off`.

## Level 2: a full custom model (optional)

openWakeWord's own models are trained on **synthetic** speech: thousands of text-to-speech
clips of the phrase plus hours of negative audio. Ten clips from each of us are far too few to
train a model on their own. That's why level 1 uses them as a verifier instead. Our clips are
still useful at level 2 for **testing** a new model on our real voices and accents.

1. Make the dataset:
   ```
   python -m app.desktop.voice_training export
   ```
   This makes `wake_dataset.zip`: `positive/` and `negative/` with every good clip from everyone
   (bad clips are left out), plus a `manifest.json` with the per-speaker counts.
2. Open openWakeWord's training notebook (links in the
   [openWakeWord README](https://github.com/dscripka/openWakeWord#training-new-models)):
   - the simple Colab notebook, or
   - `notebooks/automatic_model_training.ipynb` for more control.

   Set the phrase to `hey jarvis`. Add Indian-English and Telugu-accented spellings as
   extra phrases if the notebook allows it (e.g. `hey jaarvis`).
3. After training, upload `wake_dataset.zip` to Colab and check the new model on it:
   - most `positive/` clips should score above the threshold;
   - very few `negative/` clips should.
4. Download the `.onnx` file, put it in the project, and set `WAKE_WORD=models/hey_jarvis_ours.onnx`
   in `.env`. Then train the level-1 verifier again on top of it (`train` uses `WAKE_WORD`).

## Files

- `app/desktop/voice_training.py`: record, train, status (the verifier).
- `app/desktop/wake_kit.py`: check, pack, import, export, evaluate.
- Clips: `<data dir>/wake_voices/<speaker>/{positive,negative}/*.wav` (16 kHz mono 16-bit).
  These are recordings of our voices: keep them out of Git and out of public places.
