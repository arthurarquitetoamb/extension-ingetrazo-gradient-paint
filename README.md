# Gradient Paint for IngeTrazo

An IngeTrazo extension that paints gradients directly on selected faces. 

<img width="440" height="291" alt="IngeTrazo-GitHub-gradient" src="https://github.com/user-attachments/assets/353b2cb5-fbb1-4815-b907-4cb8af2163a9" />

## Features

- **Surface Paint** fixed as the only painting mode.
- **Per-face gradient** at the top of the panel and selected by default: each selected face is subdivided into gradient bands or elliptical rings inside its own outline.
- **Across selected faces**: each selected face receives one colour from the gradient, which is suitable for curved surfaces made of several faces, such as the lateral wall of a cylinder.
- **Around axis** and **Along axis** are the only surface directions.
- **Axis: Auto, X, Y or Z** chooses the reference axis. Auto estimates it from the selected faces.
- **Ellipsoidal focus** inside Surface Paint: colour follows normalised elliptical distance from a focus placed on the drag pad.
- **Gradient tone X/Y (drag)** pad with a live colour preview, a draggable handle and numeric **Focus X / Focus Y** fields kept in sync.
- Two colours by default, with **Add color** and per-colour **Delete**, from a minimum of two to a maximum of twelve colours. Each colour has its own **Weight**.
- **Bands** from 2 to 200, with 20 as the default, plus **Angle**, **Opacity** and **Reverse direction**.
- **Detect empty islands** preserves empty internal holes in a face through `face.hole_loops`.
- Per-face gradients work on loose faces as well as faces in groups, including a plain loose hexagon.
- **Save settings** in the current IngeTrazo file, and **Export settings... / Import settings...** as JSON.
- Generated per-face edges are hidden, while the gradient faces remain visible.
- Applying a gradient is one undoable step.

## Compatibility

Tested on IngeTrazo 0.6.6.

The plugin uses IngeTrazo internal modules and PySide6 in the Python environment used by the application. It is not a standalone script.

Per-face subdivision uses Shapely when the IngeTrazo environment provides it, producing clean clipped bands and rings. When Shapely is absent, a pure-Python fallback triangulates the face, including holes, and clips the pieces by the same bands or rings, so Per-face gradient still works; the fallback can produce more, smaller pieces.

## Installation on Windows

1. Close IngeTrazo.
2. Copy `gradient_materials.py` to the user plugins folder:

```text
%APPDATA%\ingetrazo\plugins\
```

3. Keep the file in only one plugins folder. Replace any previous copy and do not leave another `gradient_materials.py` in the program plugins folder, or the two copies can compete.
4. Restart IngeTrazo.
5. Open the **Gradient Paint** panel in the plugins window, or choose **Extensions > Gradient Paint...**.

## Surface scope

**Surface scope** is the first control in the panel.

| Scope | Result |
|---|---|
| **Per-face gradient** | Default. Every selected face receives its own internal gradient, clipped to that face outline and its detected holes. The original face is replaced by the generated pieces only after at least one piece has been created. |
| **Across selected faces** | The selected faces keep their geometry and each face is painted with one colour sampled from the gradient. Use this on a curved surface divided into faces. |

With **Across selected faces** and **Ellipsoidal focus** off, select the faces of the curved surface and apply the gradient. **Around axis** follows the circumference around the chosen or estimated axis, as on a cylinder wall. **Along axis** follows the axis direction, as along a cylinder height. **Reverse direction** reverses the colour sequence.

With **Per-face gradient**, a single loose hexagon is enough: select it, keep the default scope and click **Apply gradient**. The hexagon is subdivided into bands across its real outline. Neighbouring unselected faces are not changed.

## Ellipsoidal focus

Mark **Ellipsoidal focus** to paint by elliptical distance instead of Around/Along axis. There is no separate elliptical mode.

- The handle on the **Gradient tone X/Y (drag)** pad is the elliptical centre. Drag it, or type **Focus X / Focus Y**; the handle and the numbers stay in sync, between 5% and 95% on each axis.
- The first colour sits at the focus and the last colour at the farthest boundary. **Reverse direction** puts the last colour at the focus.
- **Angle** rotates the ellipse axes.
- In **Per-face gradient**, each face receives elliptical rings around the focus placed within that face, clipped by the outline and detected holes.
- In **Across selected faces**, each face receives the colour for the elliptical distance of its centre from the focus within the selection bounds. **Axis** chooses the reading plane for this scope.
- Turning **Ellipsoidal focus** off returns control to **Around axis / Along axis**.

When **Ellipsoidal focus** is off, the same drag pad positions the gradient midpoint: dragging left or up lets the following colours take over earlier, and dragging right or down holds the first colour longer. Dragging turns on **Use focus / midpoint** automatically.

## Colours and bands

The panel opens with exactly two colours. **Add color** appends another colour, up to twelve. **Delete** removes a colour, down to the two-colour minimum. Each colour has a **Weight**: a larger weight gives that colour a larger share of the gradient. The drag pad preview redraws whenever a colour, weight or colour count changes.

**Bands** is the total number of transition steps, from 2 to 200, with 20 as the default. Clipping can divide one band into several faces, so the final number of generated faces can differ from the requested number of bands.

**Angle** sets the direction of straight per-face bands and rotates the ellipse axes when **Ellipsoidal focus** is on.

## Empty internal islands

Select the outer face that contains the openings and keep **Detect empty islands** marked. The plugin uses the outer boundary in `face.loop` and the internal boundaries in `face.hole_loops` to build the clipping area, so the holes stay empty.

It is not necessary to fill the openings with temporary faces or select their edges. Loose contours that are not registered as face holes are not detected by this method. When the option is unmarked, the plugin ignores the holes and fills the outer outline.

## Save, export and import settings

- **Save settings** stores the current panel settings in the current IngeTrazo file. Save the IngeTrazo file itself to persist them; reopening that file restores its settings in the panel. A new file opens with the defaults: Per-face gradient, Around axis, Auto axis and two colours.
- **Export settings...** writes the settings to a JSON file: colours and weights, scope, direction, axis, ellipsoidal focus, focus position, opacity, bands, angle, reverse direction and island detection.
- **Import settings...** validates the JSON before applying it. An invalid file is refused and the panel is left exactly as it was. Settings saved by older panel layouts are converted to Surface Paint, with Around/Along axis and ellipsoidal focus when the old file named an elliptical mode.

## Transparency: known limitation

The **Opacity** field writes opacity to the painted or generated faces, but real visual transparency is not guaranteed. In reported tests, changing the value altered the colour tone without reliably allowing objects behind the gradient to be seen.

Do not consider this control as functional transparency. Also consider the original surface beneath or beside the gradient when investigating visibility blocking; changing only the gradient opacity does not make an opaque neighbouring face transparent.

## Other limitations

- Per-face clipping reads the face in its own plane; strongly non-planar faces can produce less predictable bands.
- Island detection depends on the hole topology of the face.
- Many bands and complex outlines increase generation cost. Without Shapely, the fallback can generate many small pieces.
- The plugin uses IngeTrazo internal APIs, which may change between versions.

## Troubleshooting

- **Panel does not appear:** confirm the `.py` extension, the installation folder and the absence of a second copy in the other plugins folder; check the error log.
- **Per-face gradient does nothing:** confirm that a face is selected and that **Surface scope** shows **Per-face gradient**. A plain loose hexagon is a valid test face.
- **Gradient is out of order:** try **Reverse direction**, or choose the axis explicitly instead of **Auto**.
- **Elliptical rings are centred in the wrong place:** mark **Ellipsoidal focus** and drag the handle on the **Gradient tone X/Y (drag)** pad, or set **Focus X / Focus Y** numerically.
- **Island is filled:** confirm that the opening belongs to the selected face and that **Detect empty islands** is marked.
- **Overlapping gradient:** undo the previous application before applying again to the same face.
- **Plugin fails to load:** record the complete error-log message and the IngeTrazo version before changing the code.

## Package contents

```text
gradient_materials.py
README.md
```

## License

This project is licensed under
[GPL-3.0-or-later](https://spdx.org/licenses/GPL-3.0-or-later.html).

Preserve existing copyright and licence notices in third-party code. The software is provided without warranty, as defined by the terms of GPLv3.
