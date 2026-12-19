# Open CAD Studio large-drawing performance: handoff

Status as of 2026-12-19. This document is meant to be read by a person or another agent who
picks the work up. No drawings are included, and none should be committed: the test drawings
are private to the reporter.

## Where everything is

- Fork: https://github.com/brianinnsawan/OpenCADStudio
- Working branch (start here): `claude/project-thread-9t0nf4`
  https://github.com/brianinnsawan/OpenCADStudio/tree/claude/project-thread-9t0nf4
  It is upstream main `37b83aa` plus one commit per fix, the build workflow below, and this
  `perf/` folder. The fork's `main` is left identical to upstream so it can keep syncing.
- This write-up: `perf/HANDOFF.md`. Longer notes for the upstream developer:
  `perf/findings.md`. The original patch files: `perf/patches/`.
- Clone: `git clone -b claude/project-thread-9t0nf4 https://github.com/brianinnsawan/OpenCADStudio`

Commits on the branch, oldest first:

| Commit subject | Fix |
|---|---|
| perf: poll command-line fade every 100 ms instead of every frame | Fix 1 |
| perf: size snap SpatialGrid from robust bounds, outliers to BVH | Fix 2 |
| perf: cache a spatial grid per large block prototype | Optional stub grid |
| perf: skip face3d/fill upload when only the draw-depth map Arc changed | Fix 3 |
| ci: build Windows and macOS apps for fork branches | Online builds |
| docs: performance handoff notes and patches | This folder |
| fix(render): wasm32 build of fill_depth_fingerprint | Fix 3 follow-up |
| perf: thin out sub-pixel line segments when zoomed out | Fix 4 |

The patch files in `perf/patches/` predate the wasm32 follow-up: `copy-pause-face3d.patch`
and `all-fixes-v2.patch` use rayon's two-argument `reduce`, which does not compile for the
web build. The branch has the corrected code.

## Online builds (GitHub Actions)

`.github/workflows/fork-builds.yml` builds the apps on GitHub on every push to a `claude/**`
or `perf/**` branch, and on demand (Actions tab > "Fork builds (performance fixes)" > Run
workflow). It reuses upstream's `release.yml` with no tag, so nothing is published. Results
are on the run page under "Artifacts" (kept 90 days by default):
- `OpenCADStudio-windows-x86_64`: portable `OpenCADStudio.exe` and an unsigned `.msi`
  (also an `arm64` one).
- `OpenCADStudio-macos-arm64-dmg` (Apple silicon) and `OpenCADStudio-macos-x86_64-dmg` (Intel).

The builds are unsigned (Windows) or ad-hoc signed (macOS). Windows SmartScreen: More info >
Run anyway. macOS: right-click the app > Open the first time, or System Settings > Privacy &
Security > Open Anyway. Two small edits to `release.yml` make this work: the Windows job also
runs for `target: windows`, and uploads a workflow artifact when there is no tag; the
`workflow_call` tag and commit inputs are optional. GitHub Actions must be enabled on the
fork once (Actions tab > "I understand my workflows, go ahead and enable them"). Scheduled
workflows (the weekly release) stay off in forks unless enabled separately; leave them off.
A build takes roughly 45-90 minutes.

## Goal

The reporter uses Open CAD Studio on Windows with a large drawing: a host drawing (about 217k
objects) with one xref of about 167k objects attached 12 times. In total the scene holds about
486k wires. Editing, snapping and panning lag badly. The goal is "no lag, ideally 10x faster",
and the fixes should help any large file, not only this one.

The upstream project is already written in Rust (iced UI, wgpu rendering), so a rewrite in
another language is not the path. The work is finding and fixing specific slow code paths.

- Upstream: https://github.com/HakanSeven12/OpenCADStudio (GPL-3.0)
- All patches apply to upstream commit `49d74892a976aa798143123e3a93292556af9a7f`
  (2026-12-18, the same code as release 2026.51 for the touched paths).
- Related upstream issues: #5059 (open, a similar many-xref lag; the maintainer asks for
  drawings), #1769 (fixed, xref cache), #5051 (DRAGMODE tip), PR #3487 (tests for edit work
  that grows with drawing size).

## Patch files

All of these are in `perf/patches/` on the branch. The commits on the branch already contain
them, so there is nothing to apply when you work from the branch.

| File | What it holds |
|---|---|
| `command-line-fade-redraw.patch` | Fix 1 only |
| `snap-index-outliers.patch` | Fix 2 only |
| `stub-prototype-grid.patch` | Optional stub-grid change only |
| `copy-pause-face3d.patch` | Fix 3 only, applies on top of `all-fixes.patch` |
| `all-fixes.patch` | Fix 1 + Fix 2 + stub grid, on the bare commit |
| `all-fixes-v2.patch` | Everything above including Fix 3, on the bare commit |
| `zoom-out-lod.patch` | Fix 4 only, made on the branch at `a969726` (after the wasm32 follow-up) |
| `findings.md` | Longer write-up of Fixes 1-3 for the upstream developer |

They were written against upstream `49d74892`; `all-fixes-v2.patch` also applies cleanly to
`37b83aa`. To apply elsewhere: `git apply perf/patches/all-fixes-v2.patch`.

## The fixes

### Fix 1: every command redrew the whole window for 3 seconds
File: `src/app/view/mod.rs`. After a command, the history line above the command line waits
COMMANDLINEFADETIME (3000 ms) before it disappears, and `subscription()` asked for a tick on
every display frame meanwhile. That was about 180 full redraws per command. The patch polls
every 100 ms instead.
- Cloud: 168 redraws to 33 per ERASE; main-thread CPU 2,130 ms to 360-420 ms.
- Reporter's PC with the workaround `COMMANDLINEFADETIME 0`: draw a line 1.5 s to 0.25 s,
  erase 2.3 s to 0.45 s, idle mouse move 14 ms to 1 ms.
- Workaround with no rebuild: `COMMANDLINEFADETIME 0` or `CLIPROMPTLINES 0`.

### Fix 2: snap search read most of the xref on every mouse move
File: `crates/ocs_render/src/scene/pick/interaction_index.rs`. `SpatialGrid` was sized from the
full extent of all entries. A few stray objects very far away (the host has 5 objects about
76 million units out) made the cells huge, so each cursor-sized query read and sorted most of
the 465k entries. The patch sizes the grid from the 0.5th-99.5th percentile of entry centres
(only when the full box is more than 4x larger) and sends outliers to the existing oversized
BVH. Results are unchanged.
- Cloud, real xref: snap-candidates 33-57 ms and snap-preview 64-103 ms to under 1 ms.
- Reporter's PC: snap search 200-400 ms to about 1 ms.

### Fix 3: every edit rebuilt the fill buffers of the whole drawing
Files: `crates/ocs_render/src/scene/pipeline/face3d_gpu.rs`, `pipeline/mod.rs`,
`pipeline/builder.rs`, `scene/view/render.rs`. Each edit creates a new draw-depth map, and the
face/fill upload gate compares it by pointer. So every edit ran `upload_face3d`, which walks
all wires even with no 3DFACEs (`face3d-upload 168-287 ms face-wires=0 all-wires=486374`).
The patch adds `fill_depth_fingerprint` (hash of handle, fill size and draw depth over wires
with fill triangles, plus 3DFACE wires) and skips the upload when only the map changed and
the hash matches. Two unit tests cover it.
- Cloud: 520-560 ms per edit to about 12 ms. ERASE no longer uploads either.
- Reporter's PC: COPY placement 230-400 ms to 31-37 ms; delete one line about 120 ms.

### Fix 4: zoomed out, millions of sub-pixel line segments were drawn every frame
Files: `src/shaders/wire_indexed.wgsl`, `src/shaders/block_wire_storage.wgsl`,
`crates/ocs_render/src/scene/pipeline/wire_gpu.rs`. Zoomed far out on the large drawing, about
2.1M line segments were drawn per frame, most smaller than a pixel. CPU frame prep was under
1 ms; skipping both line passes took a frame from 271 ms to 34 ms. On an Apple M1 Max this
stalled the app for seconds, and macOS sometimes killed the GPU work as hung ("CDM Kill
timeout"). This is the macOS freeze reported earlier.
The vertex shaders now draw one in 2, 4, 8, 16 or 32 of the segments that are half a pixel or
shorter, picked so the drawn ones stay within about a pixel of each other. The first segment
of a line without a dash pattern is always drawn (marked by `distance_a == 0`; later plain
segments now carry distance 1.0, which only dash patterns read), so small objects stay
visible. The choice depends on zoom only, so panning does not flicker. Not covered:
perspective views, bands wider than a pixel, screen-sized markers, and the packed path for
GPUs without vertex storage buffers. One unit test added.
- M1 Max, 4x MSAA, median ms per frame while panning (measured on `49d74892` plus Fixes 1-3):
  view height 300: 68 to 34; 1000: 100 to 51; 2500: 275 to 82.
- Mixed zoom and pan, three 1-minute runs: 20-24 stalls over 1 s per run before (worst 3.7 s),
  none after (worst 0.87 s). Stricter pan test: 0 stalls over 1 s in 4 runs after, 2-19 per
  run before. The full GPU hang did not recur with the fix, but it was intermittent before
  too, so this is strong evidence rather than proof.
- Screenshots at five zoom levels: at most 0.06% of pixels changed noticeably.
- Tests on the branch: filtered `ocs_render` run, 230 passed. Ignored GPU tests on the Mac: the
  same 3 fail with and without the patch.

### Optional: stub prototypes get their own grid
File: `crates/ocs_model/src/display/instance_model.rs`. Caches a grid per large block
prototype so expanding a block copy near the cursor visits only nearby children. About 1.5x on
a dense synthetic case, no measurable change on the real file. Low priority.

## Tests run

- `cargo test -p ocs_render --lib` filtered to pick, snap, stub, spatial, wire, render, depth,
  face3d: 359 passed, 0 failed.
- `ocs_model` instance_model tests: passed.
- GPU-only tests (`--ignored`) on software Vulkan (lavapipe): 32 pass, 4 fail
  (`draw_order_preserves_clip_boundaries...`, `bounded_gpu_uploads...`,
  `selected_circle_arc_ellipse_highlight_overlay`, `selected_ellipse_overlay`). The same 4 fail
  without the patches, so they are a software-GPU issue, not a regression. Worth re-running
  on a real GPU.

## Still slow (unsolved)

Measured on the reporter's PC (RTX 2060) with all fixes. The reporter says the drawing is
still very slow in use, and that GstarCAD handles the same drawing well.
- Copying 314 objects takes 2.9 s and deleting them 2.2 s: hatches and wipeout masks are
  rebuilt and linework is re-uploaded.
- ERASE of one line still spends about 160 ms in command dispatch (CPU side, cloud measure).
- A one-off 2.1 s when the mouse rests: hover walks about 525k segments.
- Pan costs 0.07-0.23 s per frame; cause not found yet.
- First snap after opening takes about 0.3 s; about 1 s of snap-index prep after an edit.
- `stub-materialize` and `snap-evaluate` still take 18-33 ms per COPY placement because
  ~28k block children are expanded near the cursor.
- `view-to-prepare` of 91-95 ms was seen once in an early PC log; not investigated.
- macOS: the zoomed-out freeze on an M1 Max is addressed by Fix 4. Zoomed-out panning is
  still 34-82 ms per frame there, and the packed line path and perspective views are not
  thinned out yet.

## Machine notes from the reporter's PC

- Windows PC with an RTX 2060 and Intel UHD 630. Forcing the app onto the RTX and updating
  2026.49 to 2026.51 took frame prep from 926 ms to 0.2 ms. Check the GPU choice first on any
  laptop with two GPUs.
- A local patched build exists on that PC next to the untouched installed 2026.51; tests use a
  copy of the drawing, never the real file. Both builds share settings, so
  COMMANDLINEFADETIME (set to 0) applies to both.
- Windows build needs Git, Visual Studio Build Tools (C++), rustup; then
  `cargo build --release --bin OpenCADStudio`.

## How to build and measure (Linux cloud)

- `cargo build --release -j2 --bin OpenCADStudio`. `-j4` ran out of 16 GB RAM. About 62 min
  cold, 15-20 min incremental. A cold debug test build of ocs_render takes about 40 min.
- Run under `Xvfb :99` with software Vulkan:
  `PERF=1 OCS_API_TOKEN=tok WGPU_BACKEND=vulkan VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json DISPLAY=:99 OpenCADStudio drawing.dxf --http 7801`.
  Packages: libxkbcommon-x11-0, xdotool, mesa-vulkan-drivers. Make sure Xvfb is running: a
  missing display gives exit 101 "XOpenDisplayFailed", which looks like a GPU crash.
  `WGPU_BACKEND=gl` falls back to tiny-skia, which skips the wgpu fill/face3d path.
- Drive it with the REST API: `GET /api/v1/state` (document_id), `POST /api/v1/run`
  with `{"document_id":N,"cmd":"LINE 0,0 50,50 "}`. `[perf]` lines go to stderr. Grep for
  `face3d-upload`, `prepare-viewport`, `update`, `snap-candidates`.
- In the app, the `PERF` command shows the same timing log; it is what the reporter copies.
- Test scene used: the reporter's xref inserted 12 times at scale 0.0009998784 (6 on layer 0,
  6 on another layer, 200 units apart, one rotated 12.94 degrees), host INSUNITS feet, xref
  INSUNITS meters. Synthetic drawings with the same object counts also reproduce Fixes 1-2.

## Timing logs

`PERF` logs from the reporter's PC (before fixes, with Fixes 1-2, with Fix 3, and a full user
session) exist but are kept private, not in this repository. Ask the reporter if you need them.

## Next steps

1. Done: the fixes are commits on the fork branch above. Not done: a PR to upstream
   (HakanSeven12/OpenCADStudio), which waits for the reporter's go-ahead. The maintainer
   responds fast when given a reproducer.
2. Try the Mac build from the Actions artifacts on the real drawing to confirm Fix 4 in daily use.
3. Work on the remaining items above, biggest first: multi-object COPY/ERASE rebuilding
   hatches and masks, then the hover walk and pan cost.
