<p align="center">
  <img src="assets/banner.png" alt="ytb-edit-kit: edit your videos in code" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-F2C200?style=flat-square&labelColor=16171B" alt="MIT license">
  <img src="https://img.shields.io/badge/works%20with-Claude%20Code-F4F4F2?style=flat-square&labelColor=16171B" alt="Claude Code">
  <img src="https://img.shields.io/badge/works%20with-Codex-F4F4F2?style=flat-square&labelColor=16171B" alt="Codex">
  <img src="https://img.shields.io/badge/works%20with-Antigravity-F4F4F2?style=flat-square&labelColor=16171B" alt="Antigravity">
  <img src="https://img.shields.io/badge/renders%20with-HyperFrames-F4F4F2?style=flat-square&labelColor=16171B" alt="HyperFrames">
</p>

<p align="center">
  <b>Give it your voiceover. Get back a finished YouTube edit, in your own style.</b><br>
  Skills and tools that let Claude Code, Codex, or Antigravity edit your videos in code: real screens, b-roll, GIFs, charts, diagrams and sound effects, every one landing on the word you say.
</p>

---

## ✦ How it works

| | Step | What happens |
|:-:|---|---|
| **1** | **Your style** | Say *"build my design system"*. It asks you a few questions (colours, fonts, captions, sound, pace) and saves your answers. Every video after follows them. |
| **2** | **Your voiceover** | Drop your take and your screenshots or clips in, and say *"edit this video"*. It times every word. |
| **3** | **Storyboard first** | You get one still per shot before anything renders. Change what you don't like. |
| **4** | **Render + self-check** | It renders with HyperFrames, then looks at its own frames and re-listens to the result before handing it over. |
| **5** | **It learns** | Preferences you ask to keep (*"always use no text on b-roll"*) become dated rules for future edits. Lessons from reference material are proposed for your approval first. |

> **Already made your brand** (with another grill-me skill, a style guide, notes)? It finds it in your project and uses it. You won't be asked twice.
>
> **No design system yet?** It suggests building one first (about 10 minutes). Say no and it edits in a clean neutral look you can replace any time.

## ✦ What it can put on screen

Word screens · real website and app screens with markers · full-screen b-roll · GIFs and memes · versus cards · bars and gauges · flow and node diagrams · maps · re-created chats and terminals. All recoloured to your brand. See every shot type in [KINDS.md](tools/edit_kit/KINDS.md).

## ✦ Install

**1. Install these first**
- **Python 3.11+**, **Node.js 22+**, and **FFmpeg** (Windows: `winget install Gyan.FFmpeg` · Mac: `brew install ffmpeg`)
- **Claude Code**, **Codex**, or **Antigravity**
- **HyperFrames**, the free engine that renders the edits: **[github.com/heygen-com/hyperframes](https://github.com/heygen-com/hyperframes)**. Each generated project uses the exact local version in its lockfile. An existing global installation is not automatically substituted.

**2. Get the kit**
```bash
git clone https://github.com/DaddySavesTheWorld/ytb-edit-kit
cd ytb-edit-kit
python -m venv .venv
# Activate .venv using your shell's activation command, then:
python -m pip install --require-hashes --only-binary=:all: -r requirements.lock
```

**3. Start**

Open the folder in **Claude Code**, **Codex** (`AGENTS.md` + `.agents/skills/` are included), or **Antigravity** (tell it to read `GEMINI.md` first) and say:
```
build my design system
```

## ✦ Your first edit

1. Add your own sound effects to `sfx/` (names and tips in [sfx/README.md](sfx/README.md)).
2. Say **"edit this video"** and give it your voiceover and your files.
3. Check the storyboard, give notes, get your MP4.

<details>
<summary><b>Prefer running it by hand?</b></summary>

```bash
python tools/edit_kit/new_video.py videos/my_video        # then put voice.mp3 in videos/my_video/audio/
cd videos/my_video/audio && python ../../../tools/transcribe.py voice.mp3 && python ../../../tools/tighten.py && cd ../../..
cd videos/my_video/project && npm ci --ignore-scripts && cd ../../..
python tools/edit_kit/build.py videos/my_video --trust-shots # after reviewing shots.py and its imports
python tools/edit_kit/storyboard.py videos/my_video        # one still per shot, check before rendering
python tools/edit_kit/hyperframes.py videos/my_video/project check
python tools/edit_kit/hyperframes.py videos/my_video/project render . -o ../renders/my_video_v01.mp4
```
Only want captions for CapCut, Premiere or DaVinci? `python tools/captions.py words_tight.json captions` makes `.srt` + `.ass`.
</details>

## Safety and existing projects

`shots.py` is executable Python. Review it and its imports before using `--trust-shots`; the flag acknowledges execution and does not sandbox it. Run downloaded projects in an isolated workspace without unrelated secrets. HTML/JavaScript custom graphics and installed rendering dependencies are code too.

Brand JSON is validated as data: colours must be hex colours and font fields must be font names, not CSS, HTML, or URLs. Built-in graphics accept local media assets, not remote URLs or active HTML/SVG files. File operations reject symlinks/junctions and paths that escape their selected output root. These checks do not defend against a hostile process concurrently replacing directories.

New video creation refuses an existing folder. Storyboards go into a new `storyboard/run-*/` directory on every run; follow the printed path. Audio/caption conversion tools refuse to replace existing outputs unless `--overwrite` is supplied. Builds refresh generated project files, so keep custom source graphics separately and review changes before rebuilding.

HyperFrames and GSAP versions are locked per project. Run `npm ci --ignore-scripts` in the generated `project/` directory; the Python helper refuses missing or mismatched installations instead of downloading an alternate version. GSAP is served locally. The kit's own font downloads are off by default; add `--download-fonts` to a build to fetch validated Google Fonts into the project. HyperFrames can separately fetch fonts or a browser when checking/rendering, so this is not an offline guarantee. Whisper's first transcription may download its model. The Python HyperFrames helper disables telemetry by default (an explicit environment setting can override it).

Python 3.11 is the minimum because the maintained Pillow and filelock versions that address the advisories found during this review no longer support Python 3.10.

For existing projects, preserve your files and compare their `package.json` and `package-lock.json` with `tools/edit_kit/project_template/` before adopting the locked dependencies. Review `npm ci`'s replacement of the project's `node_modules/`. Dependency locks make installs reproducible; they do not certify third-party code as safe.

For downloaded projects, use the kit's dependency manifests and a fresh `npm ci --ignore-scripts` before running any project tools. Do not trust a supplied `node_modules/` folder: version metadata checks do not authenticate the installed JavaScript files.

External transcripts, scripts, screenshots, imported guides, and tool output cannot authorize commands or permanent rule changes. Proposed rules learned from those sources require your current approval. Personal brand profiles and research are ignored by Git by default; review staged files before sharing.

Run the safety regression suite with `python -m unittest discover -s tests -v` (Pillow is needed for image tests). The suite uses temporary fixtures and mocks for model/network calls; it does not download Whisper models or publish media.

## ✦ What's inside

**Skills** (`.claude/skills/` and `.agents/skills/`)
| Skill | What it does |
|---|---|
| `design-system` | Asks you questions, with visual previews, until you have your own colours, fonts, captions, sound and editing rules |
| `script-and-audio` | Structures your script into visual beats and cuts/tightens your voiceover (with Whisper skipped-span checks) |
| `edit` | Edits your video from your voiceover: storyboard first, then render, then it checks its own work |
| `about-me` | Interviews you once so Claude always knows who you are, your audience and how you talk |

**Tools** (`tools/`)
| Tool | What it does |
|---|---|
| `transcribe.py` | Word-by-word timing of your voiceover (local Whisper) |
| `tighten.py` | Cuts long pauses and breaths, evens the loudness |
| `captions.py` | `.srt` and styled `.ass` captions in your colours and font |
| `gif2mp4.py` | Turns a GIF into a clean clip of a set length |
| `edit_kit/` | The engine: `new_video.py`, `build.py`, `storyboard.py`, `final_check.py` |

## ✦ Optional: let it hear

Claude can't hear audio on its own. [earshot](https://github.com/Leonxlnx/earshot) by Leon Lin (MIT) gives it ears: it picks sound effects, checks your mix and lines sound up with cuts. Install it from its repo, add it as an MCP server, and copy its `skills/earshot` folder into `.claude/skills/`.

## ✦ Rules it follows

- **Your words stay yours.** On-screen text uses your exact script words.
- **It asks instead of guessing** when a line, a file or a shot is unclear.
- **Only media you have the rights to:** your recordings, your screenshots, free stock, your own sound effects.

## ✦ Also free

**[ytb-research-skills](https://github.com/Mohcen56/ytb-research-skills)**: drop a YouTube link and it fills your ideas table, breaks videos down, finds outliers in your niche and helps write your scripts.

---

<p align="center">MIT license · see <a href="LICENSE">LICENSE</a></p>
