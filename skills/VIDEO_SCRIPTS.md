# Demo videos for the Agensi listings

One short video per skill, 30 to 40 seconds each. Agensi takes a YouTube or Loom link, so upload each video to
YouTube as **Unlisted** and paste the link in the listing.

## Before you record (5 minutes, once)

1. **Recorder:** press **Win + Alt + R** (Xbox Game Bar) to record a window, or use Loom. Record only the VS Code
   window, not the whole screen.
2. **Clean screen:**
   - Close other chats and tabs.
   - Turn on Windows' Do not disturb.
   - Make the VS Code text bigger (Ctrl + = two or three times) so it reads well on a phone.
3. **Nothing private on screen:**
   - Use the sample folder, not your real Downloads.
   - The health report shows your computer's name in its first line. Rename the computer for the recording, or crop
     that line out afterwards.
   - The Telegram message shows the computer name too. Show the phone briefly, or blur it.
4. **Sample files:** run `python skills/demo/make_demo_downloads.py`. It makes a messy sample Downloads folder in
   your temp folder and prints where. Run it again before each take; it starts fresh.
5. **Phone:** for the notify video, have Telegram open on the phone, and record the phone screen at the same time
   (Android: Screen recorder in quick settings). Join the two clips later, or film the phone next to the laptop.

**Tip:** you don't need to talk. The scripts below include short captions to add as text on screen (YouTube Studio
or Clipchamp, which comes with Windows). If you do talk, say the caption lines.

---

## Video 1: organize-downloads (about 35 seconds)

**Goal:** a messy folder becomes tidy, safely, in under a minute.

| Time | On screen | Caption |
|---|---|---|
| 0–4 s | File Explorer on the sample `Downloads`: 29 loose files, all mixed up. Scroll once. | "My Downloads folder is a mess." |
| 4–8 s | In Claude Code, type: **organize my Downloads folder at** (paste the sample path) | "I just ask my coding agent." |
| 8–16 s | The preview appears: 28 files into 11 folders, Images (7), PDFs (6)... then "Exact duplicates, 5 MB you could free" and the old installers. Pause 2 s on it. | "It shows a preview first. Nothing moves yet." |
| 16–20 s | Type **yes**. | "I say yes." |
| 20–26 s | "Moved 28 files. Downloads: 29 loose files -> 1 left." Switch to File Explorer: neat folders. | "Sorted into folders by type." |
| 26–32 s | Type **undo that**. Explorer shows the loose files back. | "Changed my mind? One command undoes it." |
| 32–35 s | Black screen with the text. | "Organize Downloads · never deletes anything · free on Agensi" |

**Check before uploading:**
- The half-downloaded file (`Movie.mp4.crdownload`) stayed where it was.
- No real file names are visible.

---

## Video 2: windows-laptop-health (about 30 seconds)

**Goal:** a plain answer to "why is my laptop slow?".

| Time | On screen | Caption |
|---|---|---|
| 0–3 s | Task Manager open, lots of processes. | "Why is my laptop slow?" |
| 3–6 s | In Claude Code, type: **why is my laptop slow?** | "I just ask." |
| 6–14 s | The report runs (about 10 s). Speed this part up 2× when editing. | "It checks memory, disk, startup apps, battery and more." |
| 14–22 s | Hold on "Health score: 88/100 (OK), 1 thing to look at" and item 1 with its "What to do". | "A score, the most likely cause first, and what to do." |
| 22–27 s | Claude's short answer in plain English. | "In plain English. It never changes anything by itself." |
| 27–30 s | Black screen with the text. | "Windows Laptop Health · read-only · free on Agensi" |

**Check before uploading:** the computer name is hidden or cropped.

---

## Video 3: notify-when-done (about 40 seconds)

**Goal:** walk away from a long job and still know the moment it fails, and why.

| Time | On screen | Caption |
|---|---|---|
| 0–4 s | In Claude Code, type: **run python skills/demo/fake_training.py and ping me on Telegram when it's done** | "Long job? Ask your agent to ping you." |
| 4–8 s | The training lines start: epoch 1/10, 2/10... | "Then walk away." |
| 8–12 s | Cut to the phone lying on a table, or a cup of tea. | (no caption) |
| 12–22 s | The phone lights up: "❌ fake_training.py failed ... First errors: FileNotFoundError: labels.csv is missing". Zoom on "First errors". | "It tells you it failed, and why: the first error, not just the last lines." |
| 22–30 s | Back on the laptop. Type: **run it again with --works and ping me**. The phone gets "✅ ... finished successfully in 20 s". | "And when it works, you know too." |
| 30–36 s | Optional: show `--every-minutes 60` typed in the terminal. | "For jobs of hours: a 'still running' message every hour." |
| 36–40 s | Black screen with the text. | "Notify When Done · Telegram or a phone call · free on Agensi" |

**Check before uploading:**
- The phone shows only the bot chat; no other chats or notifications are visible.
- The computer name in the message is blurred, or the phone shot is too small to read it.

---

## After recording

1. Upload each video to YouTube as **Unlisted**, with a title like "Organize Downloads: an agent skill for Claude
   Code".
2. In each Agensi listing, paste the YouTube link in the video field.
3. Optional: also take a screenshot from the best frame of each video and add it to the listing's screenshots
   (up to 6).
