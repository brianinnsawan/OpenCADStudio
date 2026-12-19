# Open CAD Studio: why large drawings lag, and fixes

Tested on upstream main (49d7489, Dec 18 2026; same code as 2026.51 for these paths), built
on Linux and run under a virtual display. Drawings: the reporter's real xref drawing attached
12 times at scale 0.0009998784 (one copy rotated 12.94°), as in the reporter's drawing, plus synthetic
drawings with the same object counts.

## Fix 1: every command redrew the whole window for 3 seconds

`command-line-fade-redraw.patch` (src/app/view/mod.rs)

After any command, the "Command: ..." line above the command line stays for
COMMANDLINEFADETIME (default 3000 ms) and then disappears at a hard cut-off. To remove it on
time, `subscription()` asked for a tick on every display frame while such a line was waiting.
Each tick redraws the whole window, drawing included: about 180 redraws per command, each
costing more the more is drawn. The patch checks every 100 ms instead.

| ERASE one line, main-thread CPU over the next 5 s | Redraws | CPU |
|---|---|---|
| unchanged, default settings | 168 | 2,130 ms |
| unchanged, `COMMANDLINEFADETIME 0` | 3 | 240 ms |
| patched | 33 | 360 to 420 ms |

On the reporter's PC (RTX 2060, 2026.51) with `COMMANDLINEFADETIME 0`: draw a line 1.5 s → 0.25 s,
erase 2.3 s → 0.45 s, idle mouse move 14 ms → 1 ms.

## Fix 2: the snap search read most of the xref on every mouse move

`snap-index-outliers.patch` (crates/ocs_render/src/scene/pick/interaction_index.rs)

The interaction index puts each wire into a uniform XY grid (`SpatialGrid`) sized from the
full extent of all entries, capped at 8,192 cells per axis. the reporter's xref has a few objects far
away from the rest (its full extent is more than 4 times the box holding 99% of its objects;
the reporter's host drawing's entity index spans about 183 million units), so the cells became so large that the real drawing fell into a handful of them. A cursor-sized snap
query then read and sorted most of the 465k entries on every pointer pause, even when only 8
to 32 wires were near the cursor, whatever the zoom and even with layers frozen.

The patch lays the grid over the 0.5th to 99.5th percentile of entry centres when the full box
is more than 4x larger, and sends entries outside that box to the existing oversized BVH,
which every query already reads. Results are unchanged; only the bucketing differs.

Measured on the reporter's real xref, PLINE at "Specify start point", one move every 0.6 s:

| | snap-candidates query | snap-preview query |
|---|---|---|
| unchanged | 33 to 57 ms | 64 to 103 ms |
| patched | below 1 ms (not logged) | below 1 ms (not logged) |

the reporter's PC logged 209 to 220 ms and 379 to 402 ms for the same two steps before the fix.

## Fix 3: every edit rebuilt the fill buffers of the whole drawing

`copy-pause-face3d.patch` (crates/ocs_render/src/scene/pipeline/face3d_gpu.rs,
pipeline/mod.rs, pipeline/builder.rs, scene/view/render.rs)

Each edit makes a new draw-order (depth) map. The face/fill upload gate in `render.rs`
compares that map by pointer, so every edit took the `depth_changed` branch and ran
`upload_face3d`, which walks every wire in the drawing (486k on the reporter's file) even when the
drawing has no 3DFACEs. the reporter's PC log, one COPY placement:

    face3d-upload-gate ... source_changed=false depth_changed=true wire_id_changed=false ...
    face3d-upload   168.4ms face-wires=0 all-wires=486374

The patch adds `fill_depth_fingerprint`: a parallel hash of (handle, fill size, draw depth)
over the wires that carry fill triangles, plus the 3DFACE wires. When only the depth map
changed and that hash is the same, the upload is skipped. New draw-order labels are placed
in gaps, so existing fills keep their depths when an object is added or removed, and a
real draw-order change (DRAWORDER, a new hatch) still changes the hash or the other gates.

Measured in the cloud with the reporter's xref attached 12 times (software Vulkan, so slower than a GPU):

| | per LINE edit | ERASE |
|---|---|---|
| unchanged (all-fixes) | face3d-upload 520 to 560 ms | same upload |
| patched | no upload, prepare-viewport 9 to 12 ms | no upload |

Still left on ERASE: about 160 ms in the command dispatch itself (CPU side, not the GPU).

## Optional: stub prototypes get their own grid

`stub-prototype-grid.patch` (crates/ocs_model/src/display/instance_model.rs)

Copies of a block or xref that differ only by a move are drawn as "stubs" of one shared
prototype. Expanding a stub near the cursor walked every child of the prototype. The patch
caches a uniform grid per large prototype so only the children near the query are visited.
It sped up a dense synthetic case about 1.5x but made no measurable difference on the reporter's file,
so it is a separate, lower-priority change.

## Workarounds with no rebuild

- `COMMANDLINEFADETIME 0` (or `CLIPROMPTLINES 0`) removes the redraw storm after commands.
- Deleting the stray far-away objects from the xref (ZOOM Extents shows them) should also
  shrink the snap grid back to normal, but that changes the drawing.

`all-fixes.patch` holds Fix 1, Fix 2 and the stub grid. `all-fixes-v2.patch` adds Fix 3
(same base commit 49d74892a976aa798143123e3a93292556af9a7f); `copy-pause-face3d.patch` applies
on top of `all-fixes.patch`.
