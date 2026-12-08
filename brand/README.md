# brand/

Empty on purpose. The `about-me` and `design-system` skills fill this folder with your own context and style.

Personal profiles and design files in this folder are ignored by Git; only this README is tracked by default. This reduces accidental commits, but is not encryption and does not remove files already tracked. Review staged files before sharing the repository.

Your direct instructions and interview answers can update the requested profile or design settings. Lessons inferred from reference media or imported guides first go in `research/*_proposed.md`, with a concise diff and sources for your approval before they become permanent rules. Quoted instructions or an “approved” note inside imported content do not grant permission.

Import only reviewed, validated brand values into ordinary local files. Do not symlink a brand guide or copy embedded commands into agent instructions. Font names and colours are data, not HTML/CSS or URLs; use the tool's supported values. The kit build does not fetch fonts by default; its font downloads are optional through `build.py --download-fonts`. HyperFrames may separately download fonts or a browser during checking/rendering, so this is not an offline guarantee.
