"""Gradient Paint — banded IngeTrazo extension for version 0.6.2.1.

Install this single Python file in the per-user IngeTrazo plugins folder:

    %APPDATA%\\ingetrazo\\plugins\\gradient_materials.py

Then restart IngeTrazo and choose Extensions > Gradient Paint….

Surface Paint paints selected curved faces directly, preserving their real
geometry. It is intended for cylinder walls and other faceted curved surfaces.

For multiple selected faces, the gradient follows either the circumference
around the estimated surface axis or the position along that axis.

For a single selected face, Surface Paint automatically creates a linear
banded gradient clipped to that face. This allows a gradient inside one face
without affecting neighbouring faces.

Linear and Elliptical modes continue to create separate flat gradient bands.
"""

from __future__ import annotations

import math

from shapely.geometry import Polygon

from core.history import SnapshotImport


PLUGIN_NAME = "Gradient Paint"
DEFAULT_BAND_COUNT = 20
MIN_BAND_COUNT = 2
MAX_BAND_COUNT = 200

DEFAULT_COLORS = (
    (0.08, 0.28, 0.85),
    (1.0, 0.24, 0.04),
    (0.08, 0.78, 0.25),
)

FOCUS_DIRECTIONS = {
    "Center": (0.0, 0.0),
    "East": (0.25, 0.0),
    "Northeast": (0.25, 0.25),
    "North": (0.0, 0.25),
    "Northwest": (-0.25, 0.25),
    "West": (-0.25, 0.0),
    "Southwest": (-0.25, -0.25),
    "South": (0.0, -0.25),
    "Southeast": (0.25, -0.25),
}

_PLANES = {
    "xy": (0, 1, 2, False),
    "xz": (0, 2, 1, True),
    "yz": (1, 2, 0, False),
}


def _tone(value, colors, weights):
    total = float(sum(weights))
    if total <= 0.0:
        total = float(len(weights))

    positions = [0.0]
    running = 0.0
    for weight in weights[:-2]:
        running += weight / total
        positions.append(running)
    positions.append(1.0)

    value = max(0.0, min(1.0, float(value)))

    for index in range(len(colors) - 1):
        left, right = positions[index], positions[index + 1]
        if value <= right or index == len(colors) - 2:
            span = max(right - left, 1e-12)
            mix = max(0.0, min(1.0, (value - left) / span))
            return tuple(
                colors[index][channel] * (1.0 - mix)
                + colors[index + 1][channel] * mix
                for channel in range(3)
            )

    return tuple(colors[-1])


def _map_point(point, matrix):
    if matrix is None:
        return point
    try:
        return matrix.map(point)
    except Exception:
        return point


def _iter_selected_faces(scene):
    try:
        from core.group import iter_placements
    except Exception:
        iter_placements = None

    seen = set()

    def emit(face, matrix, mesh=None):
        key = (id(face), id(matrix) if matrix is not None else 0)
        if key not in seen:
            seen.add(key)
            yield face, matrix, mesh

    selection = list(getattr(scene, "selection", None) or ())
    groups = [
        obj for obj in selection
        if hasattr(obj, "mesh") and hasattr(obj, "name")
    ]

    if groups and callable(iter_placements):
        for top in groups:
            try:
                for placement, matrix in iter_placements(top):
                    mesh = getattr(placement, "mesh", None)
                    for face in list(getattr(mesh, "faces", ()) or ()):
                        yield from emit(face, matrix, mesh)
            except Exception:
                pass
    elif groups:
        for group in groups:
            mesh = getattr(group, "mesh", None)
            for face in list(getattr(mesh, "faces", ()) or ()):
                yield from emit(face, None, mesh)

    for item in selection:
        if hasattr(item, "loop") and hasattr(item, "normal"):
            mesh = getattr(item, "mesh", None)
            yield from emit(item, None, mesh)


def _selection_points(scene):
    points = []
    for face, matrix, _mesh in _iter_selected_faces(scene):
        loops = [face.loop]
        loops.extend(getattr(face, "hole_loops", ()) or ())

        for loop in loops:
            for vertex in loop:
                try:
                    points.append(_map_point(vertex.position, matrix))
                except Exception:
                    pass

    return points


def _selected_faces(scene):
    return [
        face for face, _matrix, _mesh in _iter_selected_faces(scene)
    ]


def _component(point, index):
    return (point.x(), point.y(), point.z())[index]


def _face_centroid(face, matrix):
    points = []

    try:
        loop = face.loop
    except Exception:
        return None

    for vertex in loop:
        try:
            points.append(_map_point(vertex.position, matrix))
        except Exception:
            continue

    if len(points) < 3:
        return None

    return tuple(
        sum(_component(point, axis) for point in points) / len(points)
        for axis in range(3)
    )


def _pick_plane(points):
    coords = [
        [_component(point, axis) for point in points]
        for axis in range(3)
    ]
    extents = [max(values) - min(values) for values in coords]
    smallest = min(extents)
    tolerance = smallest + 1e-6 + 0.01 * max(extents)

    normal = 2
    for axis in (2, 1, 0):
        if extents[axis] <= tolerance:
            normal = axis
            break

    plane = ("yz", "xz", "xy")[normal]
    u_axis, v_axis, w_axis, reverse = _PLANES[plane]

    return {
        "plane": plane,
        "u": u_axis,
        "v": v_axis,
        "w": w_axis,
        "w_value": max(coords[w_axis]) + 0.002,
        "reverse": reverse,
        "umin": min(coords[u_axis]),
        "umax": max(coords[u_axis]),
        "vmin": min(coords[v_axis]),
        "vmax": max(coords[v_axis]),
    }


def _to_world(frame, u, v):
    point = [0.0, 0.0, 0.0]
    point[frame["u"]] = u
    point[frame["v"]] = v
    point[frame["w"]] = frame["w_value"]
    return point


def _ellipse(cx, cy, rx, ry, segments=96):
    points = []
    for index in range(segments):
        angle = 2.0 * math.pi * index / segments
        points.append((
            cx + rx * math.cos(angle),
            cy + ry * math.sin(angle),
        ))

    return Polygon(points)


def _shapely_pieces(geometry):
    if geometry is None or getattr(geometry, "is_empty", True):
        return

    kind = getattr(geometry, "geom_type", "")

    if kind == "Polygon":
        if geometry.area > 1e-10:
            yield geometry
    elif kind in ("MultiPolygon", "GeometryCollection"):
        for part in geometry.geoms:
            yield from _shapely_pieces(part)


def _hide_edge(edge):
    try:
        edge.hidden = True
        return
    except Exception:
        pass

    attrs = getattr(edge, "attrs", None)
    if isinstance(attrs, dict):
        attrs["hidden"] = True


def _hide_mesh_edges(mesh):
    for edge in list(getattr(mesh, "edges", ()) or ()):
        _hide_edge(edge)


def _add_pieces(mesh, geometry, color, opacity, frame, reverse):
    from PySide6.QtGui import QVector3D
    from shapely.geometry.polygon import orient

    added = 0

    def build_loop(coords, flip):
        result = []
        for u, v in coords[:-1]:
            x, y, z = _to_world(frame, float(u), float(v))
            result.append(QVector3D(x, y, z))

        if flip:
            result.reverse()

        return result

    for polygon in _shapely_pieces(geometry):
        polygon = orient(polygon, sign=1.0)
        outer = build_loop(list(polygon.exterior.coords), reverse)

        if len(outer) < 3:
            continue

        holes = []
        for interior in polygon.interiors:
            hole = build_loop(list(interior.coords), reverse)
            if len(hole) >= 3:
                holes.append(hole)

        try:
            face = mesh.add_face(outer, holes or None)
        except Exception:
            continue

        face.attrs["color"] = list(color)

        if opacity is None:
            face.attrs.pop("opacity", None)
        else:
            face.attrs["opacity"] = float(opacity)

        added += 1

    return added


def _loop_coordinates(loop, matrix, frame):
    coordinates = []

    for vertex in loop:
        try:
            world_point = _map_point(vertex.position, matrix)
            u = _component(world_point, frame["u"])
            v = _component(world_point, frame["v"])
            coordinates.append((u, v))
        except Exception:
            continue

    return coordinates


def _face_geometry(face, matrix, frame):
    outer = _loop_coordinates(face.loop, matrix, frame)

    holes = []
    for hole_loop in list(getattr(face, "hole_loops", ()) or ()):
        coordinates = _loop_coordinates(hole_loop, matrix, frame)
        if len(coordinates) >= 3:
            holes.append(coordinates)

    return outer, holes


def _reference_clip_geometry(scene, frame, detect_empty_islands=True):
    try:
        from shapely.ops import unary_union
    except Exception:
        unary_union = None

    polygons = []
    boundary_points = []

    for face, matrix, _mesh in _iter_selected_faces(scene):
        outer, holes = _face_geometry(face, matrix, frame)

        if len(outer) < 3:
            continue

        boundary_points.extend(outer)

        if not detect_empty_islands:
            holes = []

        try:
            polygon = Polygon(outer, holes)
        except Exception:
            polygon = None

        if polygon is not None and polygon.is_valid and polygon.area > 1e-10:
            polygons.append(polygon)
            continue

        try:
            repaired = Polygon(outer).buffer(0)
            if not repaired.is_empty and repaired.area > 1e-10:
                if holes and detect_empty_islands:
                    for hole in holes:
                        try:
                            hole_polygon = Polygon(hole)
                            if hole_polygon.is_valid and hole_polygon.area > 1e-10:
                                repaired = repaired.difference(hole_polygon)
                        except Exception:
                            pass

                if repaired.area > 1e-10:
                    polygons.append(repaired)
        except Exception:
            pass

    if not polygons:
        return None, boundary_points

    if unary_union is not None:
        try:
            return unary_union(polygons), boundary_points
        except Exception:
            pass

    return polygons[0], boundary_points


def _elliptical_covering_radii(boundary_points, cx, cy, ratio):
    ratio = max(float(ratio), 1e-6)
    required_rx = 0.0

    for u, v in boundary_points:
        du = u - cx
        dv = v - cy
        required_rx = max(
            required_rx,
            math.hypot(du, dv / ratio),
        )

    return max(required_rx * 1.000001, 1e-9)


def _surface_gradient_items(scene):
    items = []

    for face, matrix, _mesh in _iter_selected_faces(scene):
        centroid = _face_centroid(face, matrix)
        if centroid is not None:
            items.append((face, matrix, centroid))

    return items


def _surface_axis(items):
    if not items:
        return (0.0, 0.0, 1.0)

    centroids = [centroid for _face, _matrix, centroid in items]
    extents = []

    for axis in range(3):
        values = [centroid[axis] for centroid in centroids]
        extents.append(max(values) - min(values))

    axis_index = extents.index(max(extents))
    axis = [0.0, 0.0, 0.0]
    axis[axis_index] = 1.0
    return tuple(axis)


def _surface_gradient_values(items, direction, reverse=False):
    """Calculate gradient values in the original face-selection order.

    For Around axis, the angular values are unwrapped in the same order in
    which the faces were selected. This preserves a continuous sequence around
    the surface instead of sorting the faces independently.
    """
    if not items:
        return []

    axis = _surface_axis(items)
    axis_index = axis.index(max(axis, key=abs))
    radial_axes = [index for index in range(3) if index != axis_index]
    u_axis, v_axis = radial_axes

    if direction == "Along axis":
        positions = [centroid[axis_index] for _f, _m, centroid in items]
        low, high = min(positions), max(positions)
        span = max(high - low, 1e-9)

        values = [
            (centroid[axis_index] - low) / span
            for _face, _matrix, centroid in items
        ]
    else:
        raw_angles = []

        for _face, _matrix, centroid in items:
            raw_angles.append(math.atan2(
                centroid[v_axis],
                centroid[u_axis],
            ))

        # Unwrap angles in selection order. This keeps neighbouring faces in
        # a continuous angular sequence, including across the 0/360 boundary.
        unwrapped = [raw_angles[0]]
        previous = raw_angles[0]

        for angle in raw_angles[1:]:
            while angle - previous > math.pi:
                angle -= 2.0 * math.pi
            while angle - previous < -math.pi:
                angle += 2.0 * math.pi

            unwrapped.append(angle)
            previous = angle

        low, high = min(unwrapped), max(unwrapped)
        span = max(high - low, 1e-9)

        values = [
            (angle - low) / span
            for angle in unwrapped
        ]

    if reverse:
        values = [1.0 - value for value in values]

    return values


def _apply_surface_gradient(viewport, settings):
    from PySide6.QtWidgets import QMessageBox

    scene = viewport.scene
    items = _surface_gradient_items(scene)

    if not items:
        QMessageBox.information(
            viewport.window(),
            PLUGIN_NAME,
            "Select a face or a sequence of curved faces before applying a "
            "surface gradient.",
        )
        return

    color_count = int(settings["color_count"])
    colors = [tuple(color) for color in settings["colors"][:color_count]]
    weights = list(settings["weights"][:color_count])

    if not colors:
        colors = [tuple(DEFAULT_COLORS[0])]
        weights = [1.0]

    if len(weights) != len(colors):
        weights = [1.0] * len(colors)

    opacity = (
        settings["opacity"]
        if settings["opacity"] < 0.999999
        else None
    )

    # A single selected face cannot have a meaningful around-axis or
    # along-axis gradient by itself. Use a linear banded gradient clipped to
    # that face instead.
    if len(items) == 1:
        single_settings = dict(settings)
        single_settings["mode"] = "Linear"
        single_settings["band_count"] = int(
            settings.get("band_count", DEFAULT_BAND_COUNT)
        )
        single_settings["detect_empty_islands"] = bool(
            settings.get("detect_empty_islands", True)
        )

        _apply_flat_gradient(viewport, single_settings)
        return

    direction = settings.get("surface_direction", "Around axis")
    reverse = bool(settings.get("reverse_direction", False))
    values = _surface_gradient_values(items, direction, reverse)

    face_colors = []

    for (face, _matrix, _centroid), value in zip(items, values):
        color = _tone(value, colors, weights)
        face_colors.append((face, color))

    def mutate(current_scene):
        for face, color in face_colors:
            face.attrs["color"] = list(color)

            if opacity is None:
                face.attrs.pop("opacity", None)
            else:
                face.attrs["opacity"] = float(opacity)

        current_scene.version = getattr(current_scene, "version", 0) + 1

    viewport.history.execute(SnapshotImport(mutate))

    if viewport.history.last_error:
        QMessageBox.warning(
            viewport.window(),
            PLUGIN_NAME,
            "Could not apply the surface gradient. "
            "See the IngeTrazo error log.",
        )
        return

    notify = getattr(viewport, "notify_scene_changed", None)
    if callable(notify):
        notify()

    viewport.update()
    viewport.flash_status(
        f"Surface Paint: {len(face_colors)} faces painted ({direction}).",
        4000,
    )


def _build_gradient_mesh(settings, scene, points):
    from core.mesh import Mesh
    from shapely.geometry import box

    frame = _pick_plane(points)
    u0, u1 = frame["umin"], frame["umax"]
    v0, v1 = frame["vmin"], frame["vmax"]
    width = max(u1 - u0, 1e-9)
    height = max(v1 - v0, 1e-9)

    detect_empty_islands = bool(
        settings.get("detect_empty_islands", True)
    )

    clip, boundary_points = _reference_clip_geometry(
        scene, frame, detect_empty_islands
    )

    if clip is None or getattr(clip, "is_empty", True):
        clip = box(u0, v0, u1, v1)
        boundary_points = [
            (u0, v0), (u0, v1), (u1, v0), (u1, v1)
        ]

    color_count = int(settings["color_count"])
    colors = [tuple(color) for color in settings["colors"][:color_count]]
    weights = list(settings["weights"][:color_count])

    if not colors:
        colors = [tuple(DEFAULT_COLORS[0])]
        weights = [1.0]

    if len(weights) != len(colors):
        weights = [1.0] * len(colors)

    opacity = (
        settings["opacity"]
        if settings["opacity"] < 0.999999
        else None
    )

    band_count = int(settings.get("band_count", DEFAULT_BAND_COUNT))
    band_count = max(MIN_BAND_COUNT, min(MAX_BAND_COUNT, band_count))

    mesh = Mesh()
    added = 0

    def band_tone(index):
        return index / float(band_count - 1)

    if settings["mode"] == "Elliptical":
        ratio = max(float(settings["axis_ratio"]), 1e-6)

        dx, dy = FOCUS_DIRECTIONS.get(settings["focus"], (0.0, 0.0))
        cx = (u0 + u1) * 0.5 + dx * width
        cy = (v0 + v1) * 0.5 + dy * height

        max_radius = _elliptical_covering_radii(
            boundary_points, cx, cy, ratio
        )

        for index in range(band_count):
            outer_radius = max_radius * (index + 1) / band_count
            piece = _ellipse(
                cx, cy, outer_radius, outer_radius * ratio
            )

            if index > 0:
                inner_radius = max_radius * index / band_count
                piece = piece.difference(
                    _ellipse(
                        cx, cy, inner_radius, inner_radius * ratio
                    )
                )

            piece = piece.intersection(clip)
            color = _tone(band_tone(index), colors, weights)
            added += _add_pieces(
                mesh, piece, color, opacity, frame, frame["reverse"]
            )
    else:
        radians = math.radians(float(settings["angle"]))
        direction = (math.sin(radians), math.cos(radians))
        perpendicular = (-direction[1], direction[0])
        diagonal = math.hypot(width, height) * 2.0

        projections = [
            u * direction[0] + v * direction[1]
            for u, v in (
                (u0, v0),
                (u0, v1),
                (u1, v0),
                (u1, v1),
            )
        ]
        low, high = min(projections), max(projections)
        step = max((high - low) / band_count, 1e-9)

        for index in range(band_count):
            start = low + index * step
            end = start + step

            strip = Polygon([
                (
                    start * direction[0] + perpendicular[0] * diagonal,
                    start * direction[1] + perpendicular[1] * diagonal,
                ),
                (
                    start * direction[0] - perpendicular[0] * diagonal,
                    start * direction[1] - perpendicular[1] * diagonal,
                ),
                (
                    end * direction[0] - perpendicular[0] * diagonal,
                    end * direction[1] - perpendicular[1] * diagonal,
                ),
                (
                    end * direction[0] + perpendicular[0] * diagonal,
                    end * direction[1] + perpendicular[1] * diagonal,
                ),
            ])

            piece = clip.intersection(strip)
            color = _tone(band_tone(index), colors, weights)
            added += _add_pieces(
                mesh, piece, color, opacity, frame, frame["reverse"]
            )

    _hide_mesh_edges(mesh)

    return mesh, added, band_count, frame["plane"]


def _apply_flat_gradient(viewport, settings):
    from PySide6.QtWidgets import QMessageBox

    scene = viewport.scene
    points = _selection_points(scene)

    if len(points) < 3:
        QMessageBox.information(
            viewport.window(),
            PLUGIN_NAME,
            "Select a face, surface or object before applying the gradient.",
        )
        return

    try:
        mesh, face_count, band_count, plane = _build_gradient_mesh(
            settings, scene, points
        )
    except Exception as error:
        QMessageBox.warning(
            viewport.window(),
            PLUGIN_NAME,
            f"Could not build the gradient bands:\n{error}",
        )
        return

    if face_count == 0:
        QMessageBox.information(
            viewport.window(),
            PLUGIN_NAME,
            "The selection has no usable area for a gradient on this plane.",
        )
        return

    def mutate(current_scene):
        from core.group import Group

        group = Group(mesh, name="Gradient")

        try:
            group.layer = getattr(current_scene, "active_layer", None)
        except Exception:
            pass

        current_scene.groups.append(group)

        try:
            current_scene.selection.clear()
            current_scene.selection.add(group)
        except Exception:
            pass

        current_scene.version = getattr(current_scene, "version", 0) + 1

    viewport.history.execute(SnapshotImport(mutate))

    if viewport.history.last_error:
        QMessageBox.warning(
            viewport.window(),
            PLUGIN_NAME,
            "Could not apply the gradient. See the IngeTrazo error log.",
        )
        return

    notify = getattr(viewport, "notify_scene_changed", None)
    if callable(notify):
        notify()

    viewport.update()
    viewport.flash_status(
        f"Gradient Paint: {face_count} bands "
        f"({band_count} tones, {plane.upper()} plane).",
        4000,
    )


def _apply_gradient(viewport, settings):
    if settings["mode"] == "Surface Paint":
        _apply_surface_gradient(viewport, settings)
        return

    _apply_flat_gradient(viewport, settings)


class GradientPaintPanel:
    def __init__(self, app):
        from PySide6.QtWidgets import QWidget

        self.widget = QWidget()
        self._app = app
        self._build()

    def _build(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QColorDialog,
            QDoubleSpinBox,
            QFormLayout,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QSpinBox,
            QVBoxLayout,
            QWidget,
        )
        from PySide6.QtCore import Qt

        root = QVBoxLayout(self.widget)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hint = QLabel(
            "Surface Paint: select the curved faces in the desired order. "
            "With one face selected, a linear banded gradient is created "
            "inside that face. Linear and Elliptical create flat gradient "
            "bands."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QFormLayout()
        form.setFormAlignment(Qt.AlignTop)
        root.addLayout(form)

        self.mode = QComboBox()
        self.mode.addItems((
            "Surface Paint",
            "Linear",
            "Elliptical",
        ))
        form.addRow("Gradient type", self.mode)

        self.surface_direction = QComboBox()
        self.surface_direction.addItems((
            "Around axis",
            "Along axis",
        ))
        self.surface_direction.setToolTip(
            "Around axis follows the circumference of a cylinder. "
            "Along axis follows its height."
        )
        self.surface_direction_label = QLabel("Surface direction")
        form.addRow(self.surface_direction_label, self.surface_direction)

        self.reverse_direction = QCheckBox("Reverse gradient direction")
        self.reverse_direction.setToolTip(
            "Inverts the gradient sequence for Surface Paint."
        )
        root.addWidget(self.reverse_direction)

        self.angle = QDoubleSpinBox()
        self.angle.setRange(0.0, 90.0)
        self.angle.setDecimals(1)
        self.angle.setSuffix("°")
        self.angle.setToolTip("0° = horizontal bands; 90° = vertical bands.")
        self.angle_label = QLabel("Direction")
        form.addRow(self.angle_label, self.angle)

        self.axis_ratio = QDoubleSpinBox()
        self.axis_ratio.setRange(0.1, 10.0)
        self.axis_ratio.setDecimals(2)
        self.axis_ratio.setValue(1.0)
        self.axis_ratio.setToolTip(
            "Ellipse Y-axis length divided by X-axis length."
        )
        self.axis_label = QLabel("Ellipse Y / X axis ratio")
        form.addRow(self.axis_label, self.axis_ratio)

        self.focus = QComboBox()
        self.focus.addItems(tuple(FOCUS_DIRECTIONS))
        self.focus_label = QLabel("Focus location")
        form.addRow(self.focus_label, self.focus)

        self.band_count = QSpinBox()
        self.band_count.setRange(MIN_BAND_COUNT, MAX_BAND_COUNT)
        self.band_count.setValue(DEFAULT_BAND_COUNT)
        self.band_count.setSuffix(" bands")
        self.band_count.setToolTip(
            "Number of colour bands for Linear, Elliptical and single-face "
            "Surface Paint gradients."
        )
        form.addRow("Transition bands", self.band_count)

        self.detect_empty_islands = QCheckBox(
            "Detect empty islands (face hole loops)"
        )
        self.detect_empty_islands.setChecked(True)
        self.detect_empty_islands.setToolTip(
            "Applies to Linear, Elliptical and single-face Surface Paint "
            "gradients. Empty internal boundaries exposed by the selected "
            "face through face.hole_loops are preserved as holes."
        )
        root.addWidget(self.detect_empty_islands)

        self.color_count = QComboBox()
        self.color_count.addItems(("2 colors", "3 colors"))
        form.addRow("Number of colors", self.color_count)

        self.colors = [
            QColor.fromRgbF(*rgb) for rgb in DEFAULT_COLORS
        ]
        self.color_buttons = []
        self.color_weights = []
        self.color_rows = []

        for index in range(3):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)

            color_button = QPushButton()
            color_button.clicked.connect(
                lambda _=False, i=index: self._pick_color(i)
            )

            weight = QSpinBox()
            weight.setRange(1, 100)
            weight.setSuffix(" %")

            row_layout.addWidget(color_button, 1)
            row_layout.addWidget(weight)

            label = QLabel(f"Color {index + 1}")
            form.addRow(label, row)

            self.color_buttons.append(color_button)
            self.color_weights.append(weight)
            self.color_rows.append((label, row))

            self._set_swatch(index)

        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setValue(100)
        self.opacity.setSuffix(" %")
        form.addRow("Opacity", self.opacity)

        self.transparency = QLabel("0 %")
        self.transparency.setToolTip("Transparency = 100% - opacity.")
        form.addRow("Transparency", self.transparency)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.apply_button = QPushButton("Apply gradient to selection")
        self.apply_button.clicked.connect(self._apply)
        root.addWidget(self.apply_button)

        root.addStretch(1)

        self.mode.currentIndexChanged.connect(self._update_mode)
        self.color_count.currentIndexChanged.connect(self._update_count)
        self.opacity.valueChanged.connect(
            lambda value: self.transparency.setText(f"{100 - value} %")
        )

        self._update_mode()
        self._update_count()
        self.refresh()

    def _set_swatch(self, index):
        color = self.colors[index]
        button = self.color_buttons[index]
        button.setText(color.name().upper())
        button.setStyleSheet(
            f"QPushButton {{ background-color: {color.name()}; "
            f"min-height: 24px; }}"
        )

    def _pick_color(self, index):
        from PySide6.QtWidgets import QColorDialog

        picked = QColorDialog.getColor(
            self.colors[index],
            self.widget,
            f"Choose color {index + 1}",
        )

        if picked.isValid():
            self.colors[index] = picked
            self._set_swatch(index)

    def _update_mode(self):
        mode = self.mode.currentText()

        surface = mode == "Surface Paint"
        linear = mode == "Linear"
        elliptical = mode == "Elliptical"

        self.surface_direction_label.setVisible(surface)
        self.surface_direction.setVisible(surface)
        self.reverse_direction.setVisible(surface)

        self.angle_label.setVisible(linear)
        self.angle.setVisible(linear)

        self.axis_label.setVisible(elliptical)
        self.axis_ratio.setVisible(elliptical)
        self.focus_label.setVisible(elliptical)
        self.focus.setVisible(elliptical)

        self.band_count.setEnabled(True)
        self.detect_empty_islands.setEnabled(not surface or True)

    def _update_count(self):
        three = self.color_count.currentIndex() == 1
        label, row = self.color_rows[2]
        label.setVisible(three)
        row.setVisible(three)

        defaults = (50, 25, 25) if three else (60, 40)
        for weight, value in zip(self.color_weights, defaults):
            weight.setValue(value)

    def refresh(self):
        try:
            faces = _selected_faces(self._app.scene)
            self.status.setText(
                f"{len(faces)} face(s) in the current selection."
            )
            self.apply_button.setEnabled(bool(faces))
        except Exception:
            self.status.setText("")
            self.apply_button.setEnabled(False)

    def _apply(self):
        settings = {
            "mode": self.mode.currentText(),
            "surface_direction": self.surface_direction.currentText(),
            "reverse_direction": self.reverse_direction.isChecked(),
            "angle": self.angle.value(),
            "axis_ratio": self.axis_ratio.value(),
            "focus": self.focus.currentText(),
            "band_count": self.band_count.value(),
            "detect_empty_islands": self.detect_empty_islands.isChecked(),
            "color_count": 3 if self.color_count.currentIndex() else 2,
            "colors": [
                tuple(color.getRgbF()[:3]) for color in self.colors
            ],
            "weights": [
                weight.value() for weight in self.color_weights
            ],
            "opacity": self.opacity.value() / 100.0,
        }

        _apply_gradient(self._app.viewport, settings)
        self.refresh()


def setup(app):
    panel = GradientPaintPanel(app)
    dock = app.add_panel(
        PLUGIN_NAME,
        panel.widget,
        name="gradient_paint",
    )

    app.add_menu_action(
        "Gradient Paint…",
        lambda: app.show_panel(dock),
        tip=(
            "Paint curved surfaces directly or create flat linear and "
            "elliptical gradient bands."
        ),
    )

    app.on_document_changed(panel.refresh)
    panel.refresh()
