# Gradient Paint for IngeTrazo

An IngeTrazo extension that creates gradients on selected reference faces and paints curved surfaces directly.

<img width="440" height="291" alt="IngeTrazo-GitHub-gradient" src="https://github.com/user-attachments/assets/353b2cb5-fbb1-4815-b907-4cb8af2163a9" />


## Features

- **Surface Paint**: paints selected curved faces directly, preserving the original geometry.
- Gradient around the estimated surface axis, suitable for cylinder circumferences.
- Gradient along the estimated surface axis, suitable for cylinder height.
- Option to reverse the gradient direction.
- With a single selected face, automatically creates a linear banded gradient inside that face.
- Linear and elliptical gradients for planar faces.
- Configurable number of transition bands: 2 to 200, with 20 as the default.
- Two or three colours, with automatic intermediate tones.
- Gradient clipped to the actual outline of the selected reference face.
- Preservation of empty internal islands through `face.hole_loops`.
- Generated gradient edges are hidden, while gradient faces remain visible.
- The generated result is added as a separate group and supports undo history.

## Compatibility

Reference version: IngeTrazo 0.6.2.1. Other versions have not been confirmed.

The plugin uses IngeTrazo internal modules, PySide6 and Shapely in the Python environment used by the application. It is not a standalone script.

## Installation on Windows

1. Close IngeTrazo.
2. Copy `gradient_materials.py` to the user plugins folder:

```text
%APPDATA%\ingetrazo\plugins\
```

3. Replace any previous version; avoid keeping old copies with a `.py` extension in that folder.
4. Restart IngeTrazo.
5. Open **Extensions > Gradient Paint…**.

## Surface Paint

The **Surface Paint** mode is intended for curved surfaces, such as the lateral wall of a cylinder. It does not create a flat surface over the object: it paints the selected curved faces directly.

Select the lateral faces in the desired gradient order. The first face receives the starting colour, the last face receives the final colour, and the remaining faces receive intermediate tones in the correct sequence.

### Available directions

| Direction | Use |
|---|---|
| **Around axis** | The gradient follows the cylinder circumference. |
| **Along axis** | The gradient follows the cylinder height. |

The **Reverse gradient direction** option reverses the colour sequence. Use it if the first colour appears on the opposite side from the one you want.

The surface axis is estimated from the direction with the greatest extent among the centres of the selected faces. For a cylinder, this normally corresponds to its vertical axis.

## Single face

If only one face is selected in **Surface Paint** mode, the plugin automatically creates a linear banded gradient inside that face.

The gradient is clipped to the actual outline of the face and preserves empty internal islands, when present. Neighbouring faces are not changed.

## Linear and Elliptical

The **Linear** and **Elliptical** modes create flat gradient bands clipped to the outline of the selected face. They are intended for planar faces.

- **Linear**: creates straight bands with a configurable direction.
- **Elliptical**: creates concentric elliptical rings with configurable axis ratio and focus position.
- **Transition bands**: defines the total number of bands.
- **Detect empty islands**: preserves empty internal holes in the face.

With two colours and 20 bands, the first and last bands use the selected colours; the remaining 18 use intermediate tones. The entered number is the total number of bands, including both end colours.

With three colours, the interpolation passes through the middle colour. Clipping can divide a band into multiple faces; therefore, the final number of faces may differ from the requested number of bands.

## Empty internal islands

Select the outer face that contains the openings. The plugin uses the outer boundary in `face.loop` and the internal boundaries in `face.hole_loops` to build the clipping area.

It is not necessary to fill the openings with temporary faces or select their edges. Loose contours that are not registered as face holes are not detected by this method.

When the option is disabled, the plugin ignores the holes and fills the outer outline in the generated result.

## Transparency: known limitation

The **Opacity** field exists and writes opacity to the generated faces, but real visual transparency has not yet been resolved in this version. In the reported tests, changing the value altered the colour tone without allowing objects behind the gradient to be seen.

Do not consider this control as functional transparency. The stable version does not include the automatic material-creation attempts that caused the plugin to fail to load.

The plugin keeps the original reference face beneath the generated surface. That original surface must also be considered when investigating visibility blocking; changing only the gradient opacity does not make an opaque reference face transparent.

## Other limitations

- The projection used by Linear and Elliptical modes chooses one of the XY, XZ or YZ planes; correct results are not guaranteed for arbitrarily inclined faces or non-coplanar surfaces.
- Island detection depends on the hole topology of the face.
- Many bands and complex outlines increase generation cost.
- The plugin uses IngeTrazo internal APIs, which may change between versions.

## Troubleshooting

- **Panel does not appear:** confirm the `.py` extension, installation folder and absence of old copies; check the error log.
- **Gradient is out of order:** select the curved faces in the desired order and try **Reverse gradient direction**.
- **Island is filled:** confirm that the opening belongs to the selected face and that island detection is enabled.
- **Overlapping gradient:** undo or remove previous gradient groups before repeating the test.
- **Plugin fails to load:** record the complete error-log message and IngeTrazo version before changing the code.

## Repository structure

```text
gradient_materials.py
README.md
.gitignore
LICENSE
```

## License

This project is distributed under the GNU General Public License, version 3 only (**GPL-3.0-only**).

Include a `LICENSE` file in the repository root with the complete official text available at:
https://www.gnu.org/licenses/gpl-3.0.txt

Add the following identifier at the beginning of the Python file:

```python
# SPDX-License-Identifier: GPL-3.0-only
```

Preserve existing copyright and licence notices in third-party code. The software is provided without warranty, as defined by the terms of GPLv3.
