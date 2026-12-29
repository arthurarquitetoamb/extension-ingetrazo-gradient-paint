"""Gradient Paint -- banded IngeTrazo extension.

Install this single Python file in the per-user IngeTrazo plugins folder:

    %APPDATA%\\ingetrazo\\plugins\\gradient_paint.py

Delete any older gradient_materials.py copy from both plugins folders
so the two files do not compete for the same panel.

Then restart IngeTrazo and choose Extensions > Gradient Paint...

Surface Paint is the only painting mode. It paints selected faces directly,
preserving their real geometry, either across the selected faces or as a
per-face internal gradient. The surface direction is Along axis or Around
axis, with an automatic or X/Y/Z axis. Along axis bands run across
that axis, Around axis bands sweep around it, and the chosen axis
changes the distribution in both cases. Ellipsoidal focus is an option
inside Surface Paint: the drag pad then positions the elliptical centre,
colour follows normalised elliptical distance from that focus, and
Along/Around plus the axis orient the ellipse.

The panel starts with two colours. Add colour appends another colour and
each colour can be deleted down to the two-colour minimum. Settings can be
saved in the current file and exported or imported as JSON. A visual drag
pad positions the gradient focus/midpoint. Painting a component changes
all of its copies, because they share one mesh.
"""

from __future__ import annotations

import json
import math

try:
    from core.history import (
        CompoundCommand,
        SetFaceColorCommand,
        SetFaceOpacityCommand,
        SnapshotImport,
        SnapshotMutation,
    )
    _HISTORY_OK = True
    _HISTORY_ERROR = ""
except Exception:
    # Older cores may not expose SnapshotMutation yet. Keep the other
    # history commands usable instead of losing undo support entirely.
    try:
        from core.history import (
            CompoundCommand,
            SetFaceColorCommand,
            SetFaceOpacityCommand,
            SnapshotImport,
        )
        SnapshotMutation = None
        _HISTORY_OK = True
        _HISTORY_ERROR = ""
    except Exception as _history_error:  # loader must survive a core rename
        CompoundCommand = None
        SetFaceColorCommand = None
        SetFaceOpacityCommand = None
        SnapshotImport = None
        SnapshotMutation = None
        _HISTORY_OK = False
        _HISTORY_ERROR = str(_history_error)


PLUGIN_NAME = "Gradient Paint"
PLUGIN_ID = "gradient_paint"
DEFAULT_BAND_COUNT = 20
MIN_BAND_COUNT = 2
MAX_BAND_COUNT = 200

SURFACE_DIRECTIONS = (
    "Along axis",
    "Around axis",
)

SURFACE_AXES = (
    "Auto",
    "X",
    "Y",
    "Z",
)

SURFACE_SCOPES = (
    "Per-face gradient",
    "Across selected faces",
)

DEFAULT_COLORS = (
    (0.08, 0.28, 0.85),
    (1.0, 0.24, 0.04),
)

EXTRA_COLORS = (
    (0.08, 0.78, 0.25),
    (0.95, 0.75, 0.08),
    (0.55, 0.25, 0.85),
    (0.05, 0.75, 0.80),
    (0.90, 0.35, 0.65),
)

MIN_COLORS = 2
MAX_COLORS = 12
SETTINGS_KEY = "gradient_paint"
LEGACY_SETTINGS_KEY = "gradient_materials"


def _clamp_tone(value, default=0.5):
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = float(default)
    if math.isnan(num) or math.isinf(num):
        return float(default)
    return max(0.05, min(0.95, num))


def _clean_number(value, low, high, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if math.isnan(number) or math.isinf(number):
        return float(default)
    return max(float(low), min(float(high), number))


def _clean_color(value):
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) != 6:
            raise ValueError("Invalid colour value: %r" % (value,))
        try:
            return tuple(
                int(text[index:index + 2], 16) / 255.0
                for index in (0, 2, 4)
            )
        except ValueError:
            raise ValueError("Invalid colour value: %r" % (value,))
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        raise ValueError("Invalid colour value: %r" % (value,))
    channels = []
    for channel in value[:3]:
        try:
            number = float(channel)
        except (TypeError, ValueError):
            raise ValueError("Invalid colour value: %r" % (value,))
        if math.isnan(number) or math.isinf(number):
            raise ValueError("Invalid colour value: %r" % (value,))
        if number > 1.0:
            number = number / 255.0
        channels.append(max(0.0, min(1.0, number)))
    return tuple(channels)


def _default_settings():
    return {
        "colors": [list(color) for color in DEFAULT_COLORS],
        "weights": [1.0, 1.0],
        "opacity": 1.0,
        "band_count": DEFAULT_BAND_COUNT,
        "angle": 0.0,
        "reverse_direction": False,
        "detect_empty_islands": True,
        "use_visual_pad": False,
        "ellipsoidal_focus": False,
        "tone_x": 0.5,
        "tone_y": 0.5,
        "surface_direction": "Along axis",
        "surface_axis": "Auto",
        "surface_scope": "Per-face gradient",
    }


def _clean_settings(raw):
    """Validate and normalise settings, converting legacy values.

    Raises ValueError for a malformed import so the panel can refuse it
    without touching the current settings. Unknown legacy modes and
    directions are converted to Surface Paint around/along the axis.
    """
    if isinstance(raw, dict) and isinstance(raw.get("settings"), dict):
        raw = raw["settings"]
    if not isinstance(raw, dict):
        raise ValueError("Settings must be a JSON object.")

    defaults = _default_settings()
    raw_colors = raw.get("colors", defaults["colors"])
    if not isinstance(raw_colors, (list, tuple)):
        raise ValueError("Settings colours must be a list.")
    colors = [_clean_color(color) for color in raw_colors]
    # Legacy files carried color_count beside a fixed three-colour list.
    if "color_count" in raw:
        try:
            count = int(raw["color_count"])
        except (TypeError, ValueError):
            raise ValueError("Invalid colour count.")
        colors = colors[:count]
    if len(colors) < MIN_COLORS:
        raise ValueError("At least two colours are required.")
    colors = colors[:MAX_COLORS]

    raw_weights = raw.get("weights", [1.0] * len(colors))
    if not isinstance(raw_weights, (list, tuple)):
        raise ValueError("Settings weights must be a list.")
    weights = []
    for index in range(len(colors)):
        value = raw_weights[index] if index < len(raw_weights) else 1.0
        weights.append(_clean_number(value, 0.05, 20.0, 1.0))

    direction = str(raw.get("surface_direction", "Along axis"))
    raw_direction = direction
    axis = str(raw.get("surface_axis", "Auto"))
    legacy_axes = {"Along X": "X", "Along Y": "Y", "Along Z": "Z"}
    if direction in legacy_axes:
        axis = legacy_axes[direction]
        direction = "Along axis"
    elif direction == "Radial from axis":
        direction = "Around axis"
    elif direction in ("Selection order", "Face normal (Z)"):
        direction = "Along axis"
    if direction not in SURFACE_DIRECTIONS:
        direction = "Along axis"
    if axis not in SURFACE_AXES:
        axis = "Auto"

    scope = str(raw.get("surface_scope", defaults["surface_scope"]))
    if scope not in SURFACE_SCOPES:
        scope = defaults["surface_scope"]

    # Ellipsoidal focus lives inside Surface Paint. Legacy files that
    # named an elliptical mode/direction convert to the option turned
    # on; files without the field keep it off.
    ellipsoidal_focus = bool(
        raw.get("ellipsoidal_focus",
                raw.get("use_ellipsoidal_focus", False)))
    for legacy_key in ("mode", "paint_mode", "surface_mode",
                       "gradient_mode"):
        legacy_value = str(raw.get(legacy_key, "")).lower()
        if "ellip" in legacy_value:
            ellipsoidal_focus = True
    if "ellip" in raw_direction.lower():
        ellipsoidal_focus = True
        direction = "Around axis"

    return {
        "colors": [list(color) for color in colors],
        "weights": weights,
        "opacity": _clean_number(
            raw.get("opacity", 1.0), 0.05, 1.0, 1.0),
        "band_count": int(_clean_number(
            raw.get("band_count", DEFAULT_BAND_COUNT),
            MIN_BAND_COUNT, MAX_BAND_COUNT, DEFAULT_BAND_COUNT)),
        "angle": _clean_number(raw.get("angle", 0.0), -180.0, 180.0, 0.0),
        "reverse_direction": bool(raw.get("reverse_direction", False)),
        "detect_empty_islands": bool(
            raw.get("detect_empty_islands", True)),
        "use_visual_pad": bool(
            raw.get("use_visual_pad", False)) or ellipsoidal_focus,
        "ellipsoidal_focus": ellipsoidal_focus,
        "tone_x": _clamp_tone(raw.get("tone_x", 0.5), 0.5),
        "tone_y": _clamp_tone(raw.get("tone_y", 0.5), 0.5),
        "surface_direction": direction,
        "surface_axis": axis,
        "surface_scope": scope,
    }


def _settings_payload(settings):
    return {
        "plugin": PLUGIN_NAME,
        "settings": _clean_settings(settings),
    }


def _import_shapely():
    """Import Shapely lazily, inside the function that needs it.

    Shapely is bundled with IngeTrazo today but is not part of the
    extension API, so it must never be imported at module level: if it
    disappears, the extension still loads and Per-face gradient falls
    back to the pure-Python triangulation instead.
    """
    try:
        from shapely.geometry import Polygon
        from shapely.geometry.polygon import orient
    except ImportError as error:
        raise RuntimeError(
            "Shapely is not available in this IngeTrazo environment; "
            "using the pure-Python per-face fallback."
        ) from error
    return Polygon, orient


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


def _unmap_point(point, matrix):
    """World point back to mesh-local coordinates for an instance."""
    if matrix is None:
        return point
    inverse = None
    for name in ("inverted", "inverse"):
        method = getattr(matrix, name, None)
        if callable(method):
            try:
                result = method()
            except Exception:
                result = None
            if isinstance(result, (tuple, list)):
                inverse = result[0] if result else None
            else:
                inverse = result
            if inverse is not None:
                break
    if inverse is None:
        return point
    try:
        return inverse.map(point)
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

    all_meshes = []
    if callable(iter_placements):
        for top in list(getattr(scene, "groups", ()) or ()):
            try:
                for placement, matrix in iter_placements(top):
                    m = getattr(placement, "mesh", None)
                    if m is not None:
                        all_meshes.append((m, matrix))
            except Exception:
                pass
    else:
        for grp in list(getattr(scene, "groups", ()) or ()):
            m = getattr(grp, "mesh", None)
            if m is not None:
                all_meshes.append((m, None))

    # A simple face drawn on its own lives in the loose mesh, not in a
    # group. Without this carrier a selected loose hexagon is found as a
    # face but has no mesh to subdivide into, so Per-face gradient fails.
    for attr in ("loose_mesh", "mesh"):
        loose = getattr(scene, attr, None)
        if loose is not None and all(loose is not m for m, _mat in all_meshes):
            all_meshes.append((loose, None))

    def find_mesh_for_face(target_face):
        direct = getattr(target_face, "mesh", None)
        if direct is not None:
            for m, mat in all_meshes:
                if m is direct:
                    return m, mat
            return direct, None
        for m, mat in all_meshes:
            if target_face in list(getattr(m, "faces", ()) or ()):
                return m, mat
        return None, None

    for item in selection:
        if hasattr(item, "loop") and hasattr(item, "normal"):
            mesh, mat = find_mesh_for_face(item)
            yield from emit(item, mat, mesh)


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
            pos = getattr(vertex, "position", vertex)
            points.append(_map_point(pos, matrix))
        except Exception:
            continue

    if len(points) < 3:
        return None

    return tuple(
        sum(_component(point, axis) for point in points) / len(points)
        for axis in range(3)
    )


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


def _surface_gradient_items(scene):
    items = []

    for face, matrix, mesh in _iter_selected_faces(scene):
        centroid = _face_centroid(face, matrix)
        if centroid is not None:
            items.append((face, matrix, centroid, mesh))

    return items



def _surface_axis(items, axis_choice="Auto"):
    if axis_choice in ("X", "Y", "Z"):
        axis = [0.0, 0.0, 0.0]
        axis["XYZ".index(axis_choice)] = 1.0
        return tuple(axis)
    if not items:
        return (0.0, 0.0, 1.0)
    centroids = [centroid for _f, _m, centroid, _mesh in items]
    extents = []
    for axis in range(3):
        values = [centroid[axis] for centroid in centroids]
        extents.append(max(values) - min(values))
    axis_index = extents.index(max(extents))
    axis = [0.0, 0.0, 0.0]
    axis[axis_index] = 1.0
    return tuple(axis)


def _normalize_series(raw_values):
    if not raw_values:
        return []
    low = min(raw_values)
    high = max(raw_values)
    span = max(high - low, 1e-9)
    return [(val - low) / span for val in raw_values]


def _cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalise3(vec):
    length = math.sqrt(sum(component * component for component in vec))
    if length <= 1e-12:
        return (0.0, 0.0, 1.0)
    return tuple(component / length for component in vec)


def _axis_vector(settings, auto_vector=(0.0, 0.0, 1.0)):
    choice = str(settings.get("surface_axis", "Auto"))
    if choice in ("X", "Y", "Z"):
        vec = [0.0, 0.0, 0.0]
        vec["XYZ".index(choice)] = 1.0
        return tuple(vec)
    return _normalise3(auto_vector)


def _ellipse_orientation(settings, axis_projection):
    """Ellipse major-axis angle in the local plane, in radians.

    Along axis stretches the ellipse along the chosen axis, Around
    axis stretches it across that axis, and Auto (or an axis normal
    to the face, whose projection vanishes) leaves the Angle field
    in charge. This is what makes direction and axis visible even
    with Ellipsoidal focus on, instead of the rings staying fixed.
    """
    base = math.radians(float(settings.get("angle", 0.0)))
    if axis_projection is None:
        return base
    au, av = axis_projection
    if math.hypot(au, av) < 0.25:
        return base
    phi = math.atan2(av, au)
    if settings.get("surface_direction") == "Around axis":
        phi += math.pi * 0.5
    return phi + base


def _ellipse_radii(bounds, settings=None, axis_projection=None):
    width = max(bounds[2] - bounds[0], 1e-9)
    height = max(bounds[3] - bounds[1], 1e-9)
    if settings is None:
        return width, height
    if axis_projection is None or math.hypot(
            axis_projection[0], axis_projection[1]) < 0.25:
        # Axis normal to the face: rings around/along it are circular
        # in the face plane, distinct from an in-plane axis ellipse.
        major = max(width, height)
        return major, major
    major = max(width, height)
    minor = min(width, height)
    if minor > 0.82 * major:
        # Near-square bounds would make Along X and Along Y read the
        # same; keep a clear elliptical anisotropy to orient.
        minor = 0.62 * major
    return major, minor


def _surface_gradient_values(items, direction, reverse=False,
                             axis_choice="Auto"):
    if not items:
        return []
    count = len(items)
    if count == 1:
        return [0.0 if reverse else 1.0]
    axis = _surface_axis(items, axis_choice)
    axis_index = axis.index(max(axis, key=abs))
    if direction == "Along axis":
        raw = [centroid[axis_index] for _f, _m, centroid, _mesh in items]
        values = _normalize_series(raw)
    else:  # Around axis: angle around the chosen/estimated axis.
        radial_axes = [index for index in range(3) if index != axis_index]
        u_axis, v_axis = radial_axes
        center_u = sum(c[u_axis] for _f, _m, c, _mesh in items) / count
        center_v = sum(c[v_axis] for _f, _m, c, _mesh in items) / count
        # Angle around the axis line through the selection centre,
        # normalised over the full turn. The old code unwrapped angles
        # in selection order and renormalised them, so the same face
        # changed colour with selection order and the axis choice was
        # largely washed out.
        center = tuple(
            sum(c[index] for _f, _m, c, _mesh in items) / count
            for index in range(3))
        axis_vec = tuple(float(axis[index]) for index in range(3))
        ref = (1.0, 0.0, 0.0) if abs(axis_vec[0]) < 0.85 else (0.0, 1.0, 0.0)
        e1 = _cross3(axis_vec, ref)
        e1 = _normalise3(e1)
        e2 = _cross3(axis_vec, e1)
        values = []
        for _f, _m, centroid, _mesh in items:
            rel = tuple(centroid[index] - center[index]
                        for index in range(3))
            along = sum(rel[index] * axis_vec[index] for index in range(3))
            radial = tuple(rel[index] - along * axis_vec[index]
                           for index in range(3))
            angle = math.atan2(
                sum(radial[index] * e2[index] for index in range(3)),
                sum(radial[index] * e1[index] for index in range(3)))
            values.append((angle + math.pi) / (2.0 * math.pi))
    if reverse:
        values = [1.0 - value for value in values]
    return values


def _ellipsoidal_value(point, bounds, focus, angle_degrees=0.0,
                       radii=None):
    """Normalised elliptical distance from focus, 0 at focus, 1 farthest.

    bounds is (min_u, min_v, max_u, max_v) and focus is (u, v) in the
    same plane. Ellipse axes follow the bounds aspect, optionally
    rotated by angle_degrees. The farthest bounds corner is 1.
    """
    min_u, min_v, max_u, max_v = bounds
    width = max(max_u - min_u, 1e-9)
    height = max(max_v - min_v, 1e-9)
    radians = math.radians(float(angle_degrees or 0.0))
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    radius_u, radius_v = radii if radii else (width, height)

    def distance(u, v):
        du, dv = u - focus[0], v - focus[1]
        # Rotate into the ellipse frame.
        ru = du * cos_a + dv * sin_a
        rv = -du * sin_a + dv * cos_a
        return math.hypot(ru / radius_u, rv / radius_v)

    farthest = max(
        distance(u, v)
        for u in (min_u, max_u) for v in (min_v, max_v))
    if farthest <= 1e-12:
        return 0.0
    return max(0.0, min(1.0, distance(point[0], point[1]) / farthest))


def _ellipsoidal_focus_point(bounds, settings):
    min_u, min_v, max_u, max_v = bounds
    return (
        min_u + (max_u - min_u) * _clamp_tone(
            settings.get("tone_x", 0.5), 0.5),
        # Pad Y grows downwards on screen; local V grows upwards on
        # the face, so the focus mirrors Y instead of copying it.
        max_v - (max_v - min_v) * _clamp_tone(
            settings.get("tone_y", 0.5), 0.5),
    )


def _ellipsoidal_across_values(items, settings):
    """Ellipsoidal values for face centroids across the selection."""
    if not items:
        return []
    axis_choice = settings.get("surface_axis", "Auto")
    centroids = [centroid for _f, _m, centroid, _mesh in items]
    extents = []
    for axis in range(3):
        values = [centroid[axis] for centroid in centroids]
        extents.append(max(values) - min(values))
    # The reading plane is always the two largest selection extents.
    # The chosen axis orients the ellipse inside that plane; treating
    # it as the plane normal (the old code) collapsed Axis X/Y values
    # into rows/columns and hid the direction choice entirely.
    order = sorted(range(3), key=lambda axis: extents[axis], reverse=True)
    plane_axes = sorted(order[:2])
    u_axis, v_axis = plane_axes
    bounds = (
        min(c[u_axis] for c in centroids),
        min(c[v_axis] for c in centroids),
        max(c[u_axis] for c in centroids),
        max(c[v_axis] for c in centroids),
    )
    # A single face (or a row) has a degenerate bound; pad it so the
    # focus still has somewhere to sit relative to the centroid.
    bounds = (
        bounds[0] - (0.5 if bounds[2] - bounds[0] <= 1e-12 else 0.0),
        bounds[1] - (0.5 if bounds[3] - bounds[1] <= 1e-12 else 0.0),
        bounds[2] + (0.5 if bounds[2] - bounds[0] <= 1e-12 else 0.0),
        bounds[3] + (0.5 if bounds[3] - bounds[1] <= 1e-12 else 0.0),
    )
    focus = _ellipsoidal_focus_point(bounds, settings)
    if axis_choice in ("X", "Y", "Z"):
        axis_vec = _axis_vector(settings)
        projection = (axis_vec[u_axis], axis_vec[v_axis])
    else:
        projection = (1.0, 0.0)
    angle = math.degrees(_ellipse_orientation(settings, projection))
    radii = _ellipse_radii(bounds, settings, projection)
    return [
        _ellipsoidal_value(
            (centroid[u_axis], centroid[v_axis]), bounds, focus, angle,
            radii)
        for centroid in centroids
    ]


def _face_local_frame(face, matrix):
    """Build an orthonormal local coordinate system on a single face."""
    world_pts = []
    for vtx in list(getattr(face, "loop", ()) or ()):
        try:
            pos = getattr(vtx, "position", vtx)
            pt = _map_point(pos, matrix)
            world_pts.append((
                float(pt.x()),
                float(pt.y()),
                float(pt.z()),
            ))
        except Exception:
            continue

    if len(world_pts) < 3:
        return None

    cx = sum(p[0] for p in world_pts) / len(world_pts)
    cy = sum(p[1] for p in world_pts) / len(world_pts)
    cz = sum(p[2] for p in world_pts) / len(world_pts)

    # Newell normal from the world loop itself: it follows the loop
    # winding and any placement matrix, unlike a stored local normal.
    nx = ny = nz = 0.0
    for index, point in enumerate(world_pts):
        nxt = world_pts[(index + 1) % len(world_pts)]
        nx += (point[1] - nxt[1]) * (point[2] + nxt[2])
        ny += (point[2] - nxt[2]) * (point[0] + nxt[0])
        nz += (point[0] - nxt[0]) * (point[1] + nxt[1])

    n_len = math.hypot(nx, math.hypot(ny, nz))
    if n_len < 1e-9:
        n_raw = getattr(face, "normal", None)
        if callable(n_raw):
            try:
                n_raw = n_raw()
            except Exception:
                n_raw = None
        if n_raw is not None:
            try:
                nx, ny, nz = (
                    float(n_raw.x()), float(n_raw.y()), float(n_raw.z()))
            except Exception:
                try:
                    nx, ny, nz = (
                        float(n_raw[0]), float(n_raw[1]), float(n_raw[2]))
                except Exception:
                    nx = ny = nz = 0.0
        n_len = math.hypot(nx, math.hypot(ny, nz))
        if n_len < 1e-9:
            return None

    nx, ny, nz = nx / n_len, ny / n_len, nz / n_len

    # Local U is the world X direction projected onto the face (world
    # Y when the face is near YZ), and V completes the frame. The old
    # frame used ref x normal, which on an XY face made U point along
    # -Y and V along +X: pad X moved the focus vertically and pad Y
    # horizontally, so the rings sat bottom-centre whatever the pad
    # showed. Now pad right is face right and pad up is face up.
    ref = (1.0, 0.0, 0.0) if abs(nx) < 0.85 else (0.0, 1.0, 0.0)
    dot = ref[0] * nx + ref[1] * ny + ref[2] * nz
    ux = ref[0] - dot * nx
    uy = ref[1] - dot * ny
    uz = ref[2] - dot * nz
    u_len = math.hypot(ux, math.hypot(uy, uz))
    if u_len < 1e-9:
        return None
    ux, uy, uz = ux / u_len, uy / u_len, uz / u_len

    vx = ny * uz - nz * uy
    vy = nz * ux - nx * uz
    vz = nx * uy - ny * ux

    return {
        "origin": (cx, cy, cz),
        "u_vec": (ux, uy, uz),
        "v_vec": (vx, vy, vz),
        "n_vec": (nx, ny, nz),
    }


def _to_local_2d(lframe, xyz):
    ox, oy, oz = lframe["origin"]
    ux, uy, uz = lframe["u_vec"]
    vx, vy, vz = lframe["v_vec"]
    dx, dy, dz = xyz[0] - ox, xyz[1] - oy, xyz[2] - oz
    return (
        dx * ux + dy * uy + dz * uz,
        dx * vx + dy * vy + dz * vz,
    )


def _from_local_2d(lframe, u, v):
    from PySide6.QtGui import QVector3D

    ox, oy, oz = lframe["origin"]
    ux, uy, uz = lframe["u_vec"]
    vx, vy, vz = lframe["v_vec"]
    return QVector3D(
        ox + u * ux + v * vx,
        oy + u * uy + v * vy,
        oz + u * uz + v * vz,
    )


def _signed_area_2d(coords):
    total = 0.0
    for index, (x, y) in enumerate(coords):
        nxt_x, nxt_y = coords[(index + 1) % len(coords)]
        total += x * nxt_y - nxt_x * y
    return total * 0.5


def _clean_ring_2d(coords):
    cleaned = []
    for point in coords or ():
        try:
            item = (float(point[0]), float(point[1]))
        except Exception:
            continue
        if not cleaned or math.hypot(
                item[0] - cleaned[-1][0], item[1] - cleaned[-1][1]) > 1e-12:
            cleaned.append(item)
    if len(cleaned) > 1 and math.hypot(
            cleaned[0][0] - cleaned[-1][0],
            cleaned[0][1] - cleaned[-1][1]) <= 1e-12:
        cleaned.pop()
    # Drop collinear middle points; they only stall ear clipping.
    changed = True
    while changed and len(cleaned) > 3:
        changed = False
        for index in range(len(cleaned)):
            prev = cleaned[index - 1]
            cur = cleaned[index]
            nxt = cleaned[(index + 1) % len(cleaned)]
            cross = ((cur[0] - prev[0]) * (nxt[1] - cur[1])
                     - (cur[1] - prev[1]) * (nxt[0] - cur[0]))
            if abs(cross) <= 1e-12:
                del cleaned[index]
                changed = True
                break
    return cleaned


def _cross_2d(a, b, c):
    return ((b[0] - a[0]) * (c[1] - a[1])
            - (b[1] - a[1]) * (c[0] - a[0]))


def _point_in_ring_2d(point, ring):
    x, y = point
    inside = False
    for index, (x1, y1) in enumerate(ring):
        x2, y2 = ring[(index + 1) % len(ring)]
        if abs(_cross_2d((x1, y1), (x2, y2), point)) <= 1e-12:
            if (min(x1, x2) - 1e-12 <= x <= max(x1, x2) + 1e-12
                    and min(y1, y2) - 1e-12 <= y <= max(y1, y2) + 1e-12):
                return True
        if (y1 > y) != (y2 > y):
            x_hit = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x_hit > x:
                inside = not inside
    return inside


def _segments_cross_2d(a, b, c, d):
    def orient(p, q, r):
        value = _cross_2d(p, q, r)
        if abs(value) <= 1e-12:
            return 0
        return 1 if value > 0 else -1

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    return o1 != o2 and o3 != o4 and 0 not in (o1, o2, o3, o4)


def _triangulate_face_2d(outer, holes):
    """Ear-clip a simple polygon (with holes) without any library.

    This is the Per-face fallback for environments without shapely:
    a plain hexagon must not depend on an optional package.
    """
    ring = _clean_ring_2d(outer)
    if len(ring) < 3 or abs(_signed_area_2d(ring)) <= 1e-12:
        return []
    if _signed_area_2d(ring) < 0:
        ring.reverse()

    pending_holes = []
    for hole in holes or ():
        cleaned = _clean_ring_2d(hole)
        if len(cleaned) >= 3 and abs(_signed_area_2d(cleaned)) > 1e-12:
            if _signed_area_2d(cleaned) > 0:
                cleaned.reverse()  # holes run clockwise
            pending_holes.append(cleaned)

    combined = list(ring)
    for hole in pending_holes:
        start = max(range(len(hole)), key=lambda i: hole[i][0])
        rotated = hole[start:] + hole[:start]
        anchor = rotated[0]
        best = None
        for index, candidate in enumerate(combined):
            if math.hypot(candidate[0] - anchor[0],
                          candidate[1] - anchor[1]) <= 1e-12:
                continue
            midpoint = ((candidate[0] + anchor[0]) * 0.5,
                        (candidate[1] + anchor[1]) * 0.5)
            if not _point_in_ring_2d(midpoint, ring):
                continue
            if any(_point_in_ring_2d(midpoint, other)
                   and abs(_signed_area_2d(other)) > 1e-12
                   and midpoint not in other
                   for other in pending_holes):
                # Midpoint strictly inside a hole cannot be a bridge.
                strictly = False
                for other in pending_holes:
                    probe = (midpoint[0] + 1e-9, midpoint[1] + 1e-9)
                    if _point_in_ring_2d(probe, other):
                        strictly = True
                        break
                if strictly:
                    continue
            blocked = False
            for source in [combined] + pending_holes:
                for edge_index, edge_a in enumerate(source):
                    edge_b = source[(edge_index + 1) % len(source)]
                    if edge_a in (candidate, anchor) or edge_b in (
                            candidate, anchor):
                        continue
                    if _segments_cross_2d(candidate, anchor, edge_a, edge_b):
                        blocked = True
                        break
                if blocked:
                    break
            if blocked:
                continue
            distance = math.hypot(candidate[0] - anchor[0],
                                  candidate[1] - anchor[1])
            if best is None or distance < best[0]:
                best = (distance, index)
        if best is None:
            return []
        index = best[1]
        bridge = [anchor] + rotated[1:] + [anchor, combined[index]]
        combined = combined[:index + 1] + bridge + combined[index + 1:]

    triangles = []
    guard = 0
    while len(combined) > 3:
        guard += 1
        if guard > 10000:
            return []
        clipped = False
        for index in range(len(combined)):
            prev = combined[index - 1]
            cur = combined[index]
            nxt = combined[(index + 1) % len(combined)]
            if _cross_2d(prev, cur, nxt) <= 1e-12:
                continue
            blocked = False
            for other_index, point in enumerate(combined):
                if other_index in (index, (index - 1) % len(combined),
                                   (index + 1) % len(combined)):
                    continue
                if point in (prev, cur, nxt):
                    continue
                if (_cross_2d(prev, cur, point) > 1e-12
                        and _cross_2d(cur, nxt, point) > 1e-12
                        and _cross_2d(nxt, prev, point) > 1e-12):
                    blocked = True
                    break
            if blocked:
                continue
            triangles.append((prev, cur, nxt))
            del combined[index]
            clipped = True
            break
        if not clipped:
            return []
    if len(combined) == 3 and abs(_signed_area_2d(combined)) > 1e-12:
        triangles.append(tuple(combined))
    return triangles


def _clip_strip_2d(coords, direction, start, end):
    """Sutherland-Hodgman clip of a convex piece to a gradient band."""
    result = list(coords)
    for limit, keep_above in ((start, True), (end, False)):
        if not result:
            break
        clipped = []
        for index, cur in enumerate(result):
            prev = result[index - 1]
            cur_value = cur[0] * direction[0] + cur[1] * direction[1]
            prev_value = prev[0] * direction[0] + prev[1] * direction[1]
            cur_in = cur_value >= limit - 1e-12 if keep_above else (
                cur_value <= limit + 1e-12)
            prev_in = prev_value >= limit - 1e-12 if keep_above else (
                prev_value <= limit + 1e-12)
            if cur_in != prev_in:
                span = cur_value - prev_value
                ratio = 0.0 if abs(span) <= 1e-15 else (
                    (limit - prev_value) / span)
                clipped.append((
                    prev[0] + (cur[0] - prev[0]) * ratio,
                    prev[1] + (cur[1] - prev[1]) * ratio,
                ))
            if cur_in:
                clipped.append(cur)
        result = clipped
    return _clean_ring_2d(result)


def _ellipse_points_2d(focus, radius_u, radius_v, angle_degrees=0.0,
                       segments=24):
    radians = math.radians(float(angle_degrees or 0.0))
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    points = []
    for index in range(segments):
        theta = 2.0 * math.pi * index / segments
        ru = radius_u * math.cos(theta)
        rv = radius_v * math.sin(theta)
        points.append((
            focus[0] + ru * cos_a - rv * sin_a,
            focus[1] + ru * sin_a + rv * cos_a,
        ))
    return points


def _clip_halfplane_2d(coords, edge_start, edge_end, keep_inside):
    """Clip a polygon by one edge half-plane of a CCW convex polygon."""
    result = []
    if not coords:
        return result
    ex = edge_end[0] - edge_start[0]
    ey = edge_end[1] - edge_start[1]

    def side(point):
        return ex * (point[1] - edge_start[1]) \
            - ey * (point[0] - edge_start[0])

    for index, cur in enumerate(coords):
        prev = coords[index - 1]
        cur_side, prev_side = side(cur), side(prev)
        cur_in = cur_side >= -1e-12 if keep_inside else cur_side <= 1e-12
        prev_in = prev_side >= -1e-12 if keep_inside else prev_side <= 1e-12
        if cur_in != prev_in:
            span = cur_side - prev_side
            ratio = 0.0 if abs(span) <= 1e-15 else -prev_side / span
            result.append((
                prev[0] + (cur[0] - prev[0]) * ratio,
                prev[1] + (cur[1] - prev[1]) * ratio,
            ))
        if cur_in:
            result.append(cur)
    return _clean_ring_2d(result)


def _clip_convex_2d(coords, convex):
    result = list(coords)
    for index, start in enumerate(convex):
        result = _clip_halfplane_2d(
            result, start, convex[(index + 1) % len(convex)], True)
        if not result:
            break
    return result


def _subtract_convex_2d(coords, convex):
    """Partition coords minus a convex polygon into polygon pieces."""
    pieces = []
    remainder = list(coords)
    for index, start in enumerate(convex):
        end = convex[(index + 1) % len(convex)]
        outside = _clip_halfplane_2d(remainder, start, end, False)
        if len(outside) >= 3 and abs(_signed_area_2d(outside)) > 1e-12:
            pieces.append(outside)
        remainder = _clip_halfplane_2d(remainder, start, end, True)
        if not remainder:
            break
    return pieces


def _ellipsoidal_subfaces(poly, triangles, bounds, settings, colors,
                          weights, opacity, lframe, Polygon, orient):
    """Per-face elliptical rings around the drag-pad focus."""
    min_u, min_v, max_u, max_v = bounds
    width = max(max_u - min_u, 1e-9)
    height = max(max_v - min_v, 1e-9)
    focus = _ellipsoidal_focus_point(bounds, settings)
    axis_vec = _axis_vector(settings, lframe["n_vec"])
    projection = (
        sum(axis_vec[i] * lframe["u_vec"][i] for i in range(3)),
        sum(axis_vec[i] * lframe["v_vec"][i] for i in range(3)),
    )
    if settings.get("surface_axis") == "Auto":
        # Auto orients by the face's local U, so Around and Along
        # still read differently instead of both staying circular.
        projection = (1.0, 0.0)
    angle = math.degrees(_ellipse_orientation(settings, projection))
    radius_major, radius_minor = _ellipse_radii(
        bounds, settings, projection)
    reverse = bool(settings.get("reverse_direction", False))
    band_count = int(settings.get("band_count", DEFAULT_BAND_COUNT))
    band_count = max(MIN_BAND_COUNT, min(MAX_BAND_COUNT, band_count))

    # Normalisation matching _ellipsoidal_value: farthest corner is 1.
    radians = math.radians(angle)
    cos_a, sin_a = math.cos(radians), math.sin(radians)

    def normalised_distance(u, v):
        du, dv = u - focus[0], v - focus[1]
        ru = du * cos_a + dv * sin_a
        rv = -du * sin_a + dv * cos_a
        return math.hypot(ru / radius_major, rv / radius_minor)

    farthest = max(
        normalised_distance(u, v)
        for u in (min_u, max_u) for v in (min_v, max_v))
    farthest = max(farthest, 1e-12)

    def ellipse_points(threshold):
        return _ellipse_points_2d(
            focus,
            threshold * farthest * radius_major,
            threshold * farthest * radius_minor,
            angle,
            segments=72 if poly is not None else 48,
        )

    specs = []
    previous_points = None
    previous_polygon = None
    for index in range(band_count):
        start_t = index / float(band_count)
        end_t = (index + 1) / float(band_count)
        raw = (index + 0.5) / float(band_count)
        if reverse:
            raw = 1.0 - raw
        color = _tone(raw, colors, weights)
        outer_points = ellipse_points(end_t)

        if poly is not None and Polygon is not None:
            ring = Polygon(outer_points)
            if previous_polygon is not None:
                ring = ring.difference(previous_polygon)
            previous_polygon = Polygon(outer_points)
            piece = poly.intersection(ring)
            for subpoly in _shapely_pieces(piece):
                oriented = orient(subpoly, sign=1.0) if orient else subpoly
                outer_3d = [
                    _from_local_2d(lframe, float(u), float(v))
                    for u, v in list(oriented.exterior.coords)[:-1]
                ]
                if len(outer_3d) < 3:
                    continue
                holes_3d = []
                for interior in oriented.interiors:
                    h3d = [
                        _from_local_2d(lframe, float(u), float(v))
                        for u, v in list(interior.coords)[:-1]
                    ]
                    if len(h3d) >= 3:
                        holes_3d.append(h3d)
                specs.append(
                    (outer_3d, holes_3d or None, color, opacity))
        else:
            # Pure-Python fallback: clip each face triangle by the
            # outer ellipse polygon, then partition out the inner one.
            for triangle in triangles:
                values = [
                    normalised_distance(u, v) / farthest
                    for u, v in triangle
                ]
                if max(values) < start_t - 1e-9:
                    continue
                clipped = _clip_convex_2d(list(triangle), outer_points)
                if len(clipped) < 3:
                    continue
                if previous_points is None:
                    pieces = [clipped]
                else:
                    pieces = _subtract_convex_2d(
                        clipped, previous_points)
                for piece_coords in pieces:
                    if len(piece_coords) < 3:
                        continue
                    if abs(_signed_area_2d(piece_coords)) <= 1e-12:
                        continue
                    outer_3d = [
                        _from_local_2d(lframe, float(u), float(v))
                        for u, v in piece_coords
                    ]
                    specs.append((outer_3d, None, color, opacity))
            previous_points = outer_points
    return specs



def _specs_from_region(region_points, poly, triangles, color, opacity,
                       lframe, Polygon, orient):
    """Intersect one band region (local 2D) with the face."""
    specs = []
    if poly is not None and Polygon is not None:
        try:
            region = Polygon(region_points)
            if not region.is_valid:
                region = region.buffer(0)
            piece = poly.intersection(region)
        except Exception:
            return specs
        for subpoly in _shapely_pieces(piece):
            oriented = orient(subpoly, sign=1.0) if orient else subpoly
            outer_3d = [
                _from_local_2d(lframe, float(u), float(v))
                for u, v in list(oriented.exterior.coords)[:-1]
            ]
            if len(outer_3d) < 3:
                continue
            holes_3d = []
            for interior in oriented.interiors:
                h3d = [
                    _from_local_2d(lframe, float(u), float(v))
                    for u, v in list(interior.coords)[:-1]
                ]
                if len(h3d) >= 3:
                    holes_3d.append(h3d)
            specs.append((outer_3d, holes_3d or None, color, opacity))
        return specs
    convex = list(region_points)
    if _signed_area_2d(convex) < 0:
        convex.reverse()
    for triangle in triangles:
        clipped = _clip_convex_2d(list(triangle), convex)
        if len(clipped) < 3:
            continue
        if abs(_signed_area_2d(clipped)) <= 1e-12:
            continue
        outer_3d = [
            _from_local_2d(lframe, float(u), float(v))
            for u, v in clipped
        ]
        specs.append((outer_3d, None, color, opacity))
    return specs


def _around_subfaces(poly, triangles, bounds, settings, colors,
                     weights, opacity, lframe, Polygon, orient):
    """Per-face angular bands sweeping around the chosen axis.

    The axis line passes through the pad focus when the pad is in
    use, otherwise through the face centre. Each band is the wedge
    of points whose angle around that line falls in the band range,
    intersected with the face. An axis lying in the face plane
    splits the face into its two sides, which is the honest limit
    of sweeping around an in-plane axis.
    """
    min_u, min_v, max_u, max_v = bounds
    if settings.get("use_visual_pad"):
        center = _ellipsoidal_focus_point(bounds, settings)
    else:
        center = ((min_u + max_u) * 0.5, (min_v + max_v) * 0.5)
    axis_vec = _axis_vector(settings, lframe["n_vec"])
    normal = lframe["n_vec"]
    u_vec, v_vec = lframe["u_vec"], lframe["v_vec"]
    ref = (1.0, 0.0, 0.0) if abs(axis_vec[0]) < 0.85 else (0.0, 1.0, 0.0)
    e1 = _normalise3(_cross3(axis_vec, ref))
    e2 = _cross3(axis_vec, e1)
    band_count = int(settings.get("band_count", DEFAULT_BAND_COUNT))
    band_count = max(MIN_BAND_COUNT, min(MAX_BAND_COUNT, band_count))
    reverse = bool(settings.get("reverse_direction", False))
    angle_offset = math.radians(float(settings.get("angle", 0.0)))
    far = math.hypot(max_u - min_u, max_v - min_v) * 3.0 + 1.0
    axis_dot_normal = sum(axis_vec[i] * normal[i] for i in range(3))

    def band_color(index):
        raw = (index + 0.5) / float(band_count)
        if reverse:
            raw = 1.0 - raw
        return _tone(raw, colors, weights)

    def boundary_direction(theta):
        radial = tuple(
            math.cos(theta) * e1[i] + math.sin(theta) * e2[i]
            for i in range(3))
        if abs(axis_dot_normal) <= 1e-9:
            return None
        t = -sum(radial[i] * normal[i] for i in range(3)) / axis_dot_normal
        direction = tuple(radial[i] + t * axis_vec[i] for i in range(3))
        local = (
            sum(direction[i] * u_vec[i] for i in range(3)),
            sum(direction[i] * v_vec[i] for i in range(3)),
        )
        length = math.hypot(local[0], local[1])
        if length <= 1e-12:
            return None
        return (local[0] / length, local[1] / length)

    specs = []
    if abs(axis_dot_normal) <= 1e-9:
        # Axis in the face plane: two half-faces, coloured by the
        # band each side's angle falls into.
        proj = (
            sum(axis_vec[i] * u_vec[i] for i in range(3)),
            sum(axis_vec[i] * v_vec[i] for i in range(3)),
        )
        side = (-proj[1], proj[0])
        for sign in (1.0, -1.0):
            rel = (sign * side[0], sign * side[1])
            world = tuple(
                rel[0] * u_vec[i] + rel[1] * v_vec[i] for i in range(3))
            angle = math.atan2(
                sum(world[i] * e2[i] for i in range(3)),
                sum(world[i] * e1[i] for i in range(3)))
            value = ((angle - angle_offset) % (2.0 * math.pi)) / (
                2.0 * math.pi)
            index = min(band_count - 1, int(value * band_count))
            # Half-plane polygon on this side of the axis line.
            along = (proj[0] * far, proj[1] * far)
            out = (sign * side[0] * far, sign * side[1] * far)
            region = [
                (center[0] - along[0], center[1] - along[1]),
                (center[0] + along[0], center[1] + along[1]),
                (center[0] + along[0] + out[0],
                 center[1] + along[1] + out[1]),
                (center[0] - along[0] + out[0],
                 center[1] - along[1] + out[1]),
            ]
            specs.extend(_specs_from_region(
                region, poly, triangles, band_color(index), opacity,
                lframe, Polygon, orient))
        return specs

    for index in range(band_count):
        start_theta = angle_offset + 2.0 * math.pi * index / band_count
        end_theta = angle_offset + 2.0 * math.pi * (index + 1) / band_count
        points = [center]
        steps = 6
        for step in range(steps + 1):
            theta = start_theta + (end_theta - start_theta) * step / steps
            direction = boundary_direction(theta)
            if direction is None:
                points = []
                break
            points.append((
                center[0] + direction[0] * far,
                center[1] + direction[1] * far,
            ))
        if len(points) < 3:
            continue
        specs.extend(_specs_from_region(
            points, poly, triangles, band_color(index), opacity,
            lframe, Polygon, orient))
    return specs


def _subdivide_face_gradient(face, matrix, settings, colors, weights, opacity):
    """Build banded sub-polygons inside a single face.

    Uses shapely when the environment provides it and falls back to a
    pure-Python triangulation plus band clipping when it does not, so
    Per-face gradient works on a plain hexagon either way.
    """
    try:
        Polygon, orient = _import_shapely()
    except Exception:
        Polygon = None
        orient = None

    lframe = _face_local_frame(face, matrix)
    if lframe is None:
        return []

    def loop_2d(loop):
        coords = []
        for vtx in loop:
            try:
                pos = getattr(vtx, "position", vtx)
                pt = _map_point(pos, matrix)
                coords.append(_to_local_2d(lframe, (
                    float(pt.x()), float(pt.y()), float(pt.z())
                )))
            except Exception:
                continue
        return coords

    outer = loop_2d(getattr(face, "loop", ()) or ())
    if len(outer) < 3:
        return []

    detect_empty_islands = bool(settings.get("detect_empty_islands", True))
    holes = []
    if detect_empty_islands:
        for hloop in list(getattr(face, "hole_loops", ()) or ()):
            hcoords = loop_2d(hloop)
            if len(hcoords) >= 3:
                holes.append(hcoords)

    poly = None
    if Polygon is not None:
        try:
            cand = Polygon(outer, holes)
            if cand.is_valid and cand.area > 1e-10:
                poly = cand
        except Exception:
            poly = None

        if poly is None:
            try:
                rep = Polygon(outer).buffer(0)
                if not rep.is_empty and rep.area > 1e-10:
                    for hcoords in holes:
                        try:
                            hpoly = Polygon(hcoords)
                            if hpoly.is_valid and hpoly.area > 1e-10:
                                rep = rep.difference(hpoly)
                        except Exception:
                            pass
                    if not rep.is_empty and rep.area > 1e-10:
                        poly = rep
            except Exception:
                poly = None

    triangles = []
    if poly is None:
        # No shapely (or shapely rejected the ring): triangulate the
        # face in pure Python and clip each triangle to its band.
        triangles = _triangulate_face_2d(outer, holes)
        if not triangles:
            return []

    if poly is not None:
        min_u, min_v, max_u, max_v = poly.bounds
    else:
        min_u = min(point[0] for point in outer)
        max_u = max(point[0] for point in outer)
        min_v = min(point[1] for point in outer)
        max_v = max(point[1] for point in outer)
    width = max(max_u - min_u, 1e-9)
    height = max(max_v - min_v, 1e-9)

    if settings.get("ellipsoidal_focus"):
        return _ellipsoidal_subfaces(
            poly, triangles, (min_u, min_v, max_u, max_v), settings,
            colors, weights, opacity, lframe, Polygon, orient)

    band_count = int(settings.get("band_count", DEFAULT_BAND_COUNT))
    band_count = max(MIN_BAND_COUNT, min(MAX_BAND_COUNT, band_count))

    tone_x = _clamp_tone(settings.get("tone_x", 0.5), 0.5)
    tone_y = _clamp_tone(settings.get("tone_y", 0.5), 0.5)
    use_visual_pad = bool(settings.get("use_visual_pad", False))
    reverse = bool(settings.get("reverse_direction", False))

    if settings.get("surface_direction") == "Around axis":
        return _around_subfaces(
            poly, triangles, (min_u, min_v, max_u, max_v), settings,
            colors, weights, opacity, lframe, Polygon, orient)

    # Along axis: bands advance along the chosen axis projected on
    # the face. The old code ignored direction and axis here and
    # always striped by the Angle field, so Along/Around and X/Y/Z
    # changed nothing in Per-face. Angle now rotates away from the
    # axis projection instead of replacing it.
    axis_vec = _axis_vector(
        settings,
        lframe["u_vec"] if width >= height else lframe["v_vec"])
    proj = (
        sum(axis_vec[i] * lframe["u_vec"][i] for i in range(3)),
        sum(axis_vec[i] * lframe["v_vec"][i] for i in range(3)),
    )
    proj_len = math.hypot(proj[0], proj[1])
    if settings.get("surface_axis") != "Auto" and proj_len <= 1e-9:
        # Along the face normal every point shares one coordinate:
        # the honest result is one uniform colour, visibly different
        # from Along X or Along Y on the same face.
        raw = 0.5
        if reverse:
            raw = 1.0 - raw
        color = _tone(raw, colors, weights)
        far = math.hypot(width, height) * 3.0 + 1.0
        region = [
            (min_u - far, min_v - far), (max_u + far, min_v - far),
            (max_u + far, max_v + far), (min_u - far, max_v + far),
        ]
        return _specs_from_region(
            region, poly, triangles, color, opacity, lframe, Polygon,
            orient)
    base_angle = math.atan2(proj[1], proj[0]) if proj_len > 1e-12 else 0.0
    radians = base_angle + math.radians(float(settings.get("angle", 0.0)))
    direction = (math.cos(radians), math.sin(radians))
    perpendicular = (-direction[1], direction[0])
    diagonal = math.hypot(width, height) * 2.0

    # Band limits from the face vertices themselves, so the gradient
    # spans the whole face at any angle instead of its bounding box.
    projections = [
        u * direction[0] + v * direction[1] for u, v in outer
    ]
    low, high = min(projections), max(projections)
    if high - low <= 1e-12:
        return []
    step = max((high - low) / band_count, 1e-9)

    subfaces_spec = []
    for index in range(band_count):
        raw = index / float(band_count - 1)
        if use_visual_pad:
            bias = _clamp_tone((tone_x + tone_y) * 0.5, 0.5)
            if abs(bias - 0.5) >= 1e-6:
                if raw <= bias:
                    raw = 0.5 * (raw / max(bias, 1e-6))
                else:
                    raw = 0.5 + 0.5 * ((raw - bias) / max(1.0 - bias, 1e-6))
        if reverse:
            raw = 1.0 - raw

        start = low + index * step
        end = start + step
        color = _tone(raw, colors, weights)

        if poly is None:
            for triangle in triangles:
                piece_coords = _clip_strip_2d(
                    triangle, direction, start, end)
                if len(piece_coords) < 3:
                    continue
                if abs(_signed_area_2d(piece_coords)) <= 1e-12:
                    continue
                outer_3d = [
                    _from_local_2d(lframe, float(u), float(v))
                    for u, v in piece_coords
                ]
                subfaces_spec.append(
                    (outer_3d, None, color, opacity))
            continue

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

        piece = poly.intersection(strip)

        for subpoly in _shapely_pieces(piece):
            oriented = orient(subpoly, sign=1.0)
            outer_3d = [
                _from_local_2d(lframe, float(u), float(v))
                for u, v in list(oriented.exterior.coords)[:-1]
            ]
            if len(outer_3d) < 3:
                continue
            holes_3d = []
            for interior in oriented.interiors:
                h3d = [
                    _from_local_2d(lframe, float(u), float(v))
                    for u, v in list(interior.coords)[:-1]
                ]
                if len(h3d) >= 3:
                    holes_3d.append(h3d)

            subfaces_spec.append((outer_3d, holes_3d or None, color, opacity))

    return subfaces_spec


def _execute_face_colors(viewport, face_colors, opacity):
    """Paint faces as one undo step, inside groups and components too.

    SetFaceColorCommand/SetFaceOpacityCommand store each face's previous
    value, so they undo correctly inside groups (SnapshotImport only
    records the loose geometry / current editing context). Faces are
    grouped by colour, one command per colour, all in one
    CompoundCommand. If those commands are unavailable, fall back to
    one SnapshotMutation per mesh, which likewise records that mesh.
    """
    if SetFaceColorCommand is not None and CompoundCommand is not None:
        by_color = {}
        for face, color, *_rest in face_colors:
            by_color.setdefault(tuple(color), []).append(face)
        cmds = [
            SetFaceColorCommand(faces, list(color))
            for color, faces in by_color.items()
        ]
        if SetFaceOpacityCommand is not None:
            cmds.append(SetFaceOpacityCommand(
                [face for face, _color, *_rest in face_colors], opacity))
        viewport.history.execute(CompoundCommand(cmds))
        return True
    if SnapshotMutation is not None and CompoundCommand is not None:
        by_mesh = {}
        for face, color, mesh in face_colors:
            by_mesh.setdefault(id(mesh), (mesh, []))[1].append(
                (face, color))

        def mutate(current_scene, pairs):
            for face, color in pairs:
                attrs = getattr(face, "attrs", None)
                if isinstance(attrs, dict):
                    attrs["color"] = tuple(
                        float(channel) for channel in color)
                    if opacity is None:
                        attrs.pop("opacity", None)
                    else:
                        attrs["opacity"] = float(opacity)
            current_scene.version = (
                getattr(current_scene, "version", 0) + 1)

        viewport.history.execute(CompoundCommand([
            SnapshotMutation(
                lambda sc, pairs=pairs: mutate(sc, pairs), mesh=mesh)
            for mesh, pairs in by_mesh.values()
        ]))
        return True
    return False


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

    settings = _clean_settings(settings)
    colors = [tuple(color) for color in settings["colors"]]
    weights = list(settings["weights"])

    opacity = (
        float(settings["opacity"])
        if settings["opacity"] < 0.999999
        else None
    )

    direction = settings["surface_direction"]
    axis_choice = settings["surface_axis"]
    reverse = bool(settings["reverse_direction"])
    scope = settings["surface_scope"]

    if scope == "Per-face gradient":
        try:
            per_face_specs = []
            for face, matrix, _centroid, mesh in items:
                if mesh is None:
                    continue
                specs = _subdivide_face_gradient(
                    face, matrix, settings, colors, weights, opacity
                )
                if specs:
                    per_face_specs.append((mesh, face, matrix, specs))
        except Exception as error:
            QMessageBox.warning(
                viewport.window(),
                PLUGIN_NAME,
                f"Could not generate per-face gradients:\n{error}",
            )
            return

        if not per_face_specs:
            QMessageBox.information(
                viewport.window(),
                PLUGIN_NAME,
                "No selected face could be subdivided for a per-face gradient.",
            )
            return

        applied = {"faces": 0, "pieces": 0}

        def mutate_per_face(current_scene, face_specs):
            for mesh, original_face, matrix, specs in face_specs:
                added = []
                for outer_3d, holes_3d, color, op in specs:
                    try:
                        local_outer = [
                            _unmap_point(point, matrix)
                            for point in outer_3d
                        ]
                        local_holes = None
                        if holes_3d:
                            local_holes = [
                                [_unmap_point(point, matrix)
                                 for point in hole]
                                for hole in holes_3d
                            ]
                        new_face = mesh.add_face(local_outer, local_holes)
                        attrs = getattr(new_face, "attrs", None)
                        if isinstance(attrs, dict):
                            attrs["color"] = tuple(
                                float(channel) for channel in color)
                            if op is None:
                                attrs.pop("opacity", None)
                            else:
                                attrs["opacity"] = float(op)
                        added.append(new_face)
                    except Exception:
                        continue

                if not added:
                    # Keep the original face: never delete it for a
                    # gradient that produced nothing.
                    continue

                removed = False
                try:
                    if hasattr(mesh, "remove_face"):
                        mesh.remove_face(original_face)
                        removed = original_face not in list(
                            getattr(mesh, "faces", ()) or ())
                except Exception:
                    removed = False
                if not removed and hasattr(mesh, "remove_face"):
                    # Roll the pieces back rather than doubling the face.
                    for new_face in added:
                        try:
                            mesh.remove_face(new_face)
                        except Exception:
                            pass
                    continue

                for new_face in added:
                    edges = list(getattr(new_face, "edges", ()) or ())
                    if edges:
                        for edge in edges:
                            _hide_edge(edge)
                    else:
                        _hide_mesh_edges(mesh)
                        break
                applied["faces"] += 1
                applied["pieces"] += len(added)

            current_scene.version = getattr(current_scene, "version", 0) + 1

        if SnapshotMutation is not None and CompoundCommand is not None:
            # SnapshotImport records only the loose geometry, so undo
            # inside a group kept every subdivided piece. One
            # SnapshotMutation per mesh, in a single CompoundCommand,
            # records each mesh and undoes in one step (grouped box
            # 120 -> 6 faces, loose box likewise).
            by_mesh = {}
            for spec in per_face_specs:
                by_mesh.setdefault(id(spec[0]), (spec[0], []))[1].append(
                    spec)
            viewport.history.execute(CompoundCommand([
                SnapshotMutation(
                    lambda sc, specs=specs: mutate_per_face(sc, specs),
                    mesh=mesh)
                for mesh, specs in by_mesh.values()
            ]))
        elif SnapshotImport is not None:
            # Older core without SnapshotMutation: loose geometry at
            # least still undoes; grouped undo needs the newer command.
            viewport.history.execute(SnapshotImport(
                lambda sc: mutate_per_face(sc, per_face_specs)))
        else:
            QMessageBox.warning(
                viewport.window(), PLUGIN_NAME,
                "Core history commands are unavailable.")
            return

        if viewport.history.last_error or not applied["faces"]:
            QMessageBox.warning(
                viewport.window(),
                PLUGIN_NAME,
                "Could not apply the per-face gradient. "
                "See the IngeTrazo error log.",
            )
            return

        notify = getattr(viewport, "notify_scene_changed", None)
        if callable(notify):
            notify()

        viewport.update()
        viewport.flash_status(
            f"Surface Paint: per-face gradient applied to "
            f"{applied['faces']} face(s).",
            4000,
        )
        return

    if len(items) == 1 and not settings.get("ellipsoidal_focus"):
        face, _matrix, _centroid, _mesh = items[0]
        value = 0.0 if reverse else 1.0
        color = _tone(value, colors, weights)
        if not _execute_face_colors(
                viewport, [(face, color, _mesh)], opacity):
            QMessageBox.warning(
                viewport.window(), PLUGIN_NAME,
                "Core history commands are unavailable.")
            return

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
            "Surface Paint: gradient applied to 1 face.", 4000)
        return

    if settings.get("ellipsoidal_focus"):
        # Focus position already encodes the pad; no midpoint bias.
        values = _ellipsoidal_across_values(items, settings)
    else:
        values = _surface_gradient_values(
            items, direction, False, axis_choice)
        values = [_bias_value(value, settings) for value in values]
    if reverse:
        values = [1.0 - value for value in values]
    face_colors = [
        (face, _tone(value, colors, weights), mesh)
        for (face, _matrix, _centroid, mesh), value in zip(items, values)
    ]
    if not _execute_face_colors(viewport, face_colors, opacity):
        QMessageBox.warning(
            viewport.window(), PLUGIN_NAME,
            "Core history commands are unavailable.")
        return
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
        f"Surface Paint: gradient applied to {len(items)} face(s).",
        4000,
    )


# ---------------------------------------------------------------------------
# Panel and tool registration.
#
# The uploaded file ended mid-string inside _apply_surface_gradient and
# contained no Tool subclass, no panel and no setup(), so the IngeTrazo
# loader had nothing to register. The block below restores that missing
# registration layer without changing the gradient helpers above.
# ---------------------------------------------------------------------------

try:
    from tools.base import Tool
except Exception:  # outside IngeTrazo: keep the module importable
    Tool = object

_APP = None
_PANEL = None


def _bias_value(raw, settings):
    if not settings.get("use_visual_pad"):
        return raw
    bias = _clamp_tone(
        (float(settings.get("tone_x", 0.5))
         + float(settings.get("tone_y", 0.5))) * 0.5, 0.5)
    if abs(bias - 0.5) < 1e-6:
        return raw
    if raw <= bias:
        return 0.5 * (raw / max(bias, 1e-6))
    return 0.5 + 0.5 * ((raw - bias) / max(1.0 - bias, 1e-6))


class GradientPaintTool(Tool):
    name = PLUGIN_NAME
    description = "Paint banded gradients on selected faces."
    uses_snap = False

    def __init__(self):
        pass

    def on_activate(self, viewport):
        if _APP is not None and _PANEL is not None:
            try:
                _APP.show_panel(_PANEL)
            except Exception:
                pass


def _build_panel(app):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QBrush, QColor, QLinearGradient, QPainter, QPen,
    )
    from PySide6.QtWidgets import (
        QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
        QFormLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
        QPushButton, QSpinBox, QVBoxLayout, QWidget,
    )

    class _GradientTonePad(QWidget):
        """Colour palette with a draggable X/Y tone handle.

        Adapted from the Croquis on Model gradient tone pad: the
        handle is where the midpoint blend sits across and down the
        palette. Dragging left or up lets the later colours take
        over sooner; dragging right or down holds the first colour
        longer. The preview samples the exact colours and weights
        chosen above.
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self._tone_x = 0.5
            self._tone_y = 0.5
            self._colors = [tuple(c) for c in DEFAULT_COLORS]
            self._weights = [1.0] * len(DEFAULT_COLORS)
            self._ellipsoidal = False
            self.on_drag = None
            self.setMinimumHeight(72)
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            self.setToolTip(
                "Drag the handle in any direction to move where the "
                "gradient midpoint sits: left or up lets the later "
                "colours take over sooner, right or down holds the "
                "first colour longer. With Ellipsoidal focus on, "
                "the handle is the elliptical centre. Dragging "
                "turns on Use focus / midpoint.")

        def tone(self):
            return self._tone_x, self._tone_y

        def set_tone(self, value_x, value_y=None, emit=False):
            tone_x = _clamp_tone(value_x, 0.5)
            tone_y = self._tone_y if value_y is None else _clamp_tone(
                value_y, 0.5)
            if abs(tone_x - self._tone_x) > 1e-9 or \
                    abs(tone_y - self._tone_y) > 1e-9:
                self._tone_x, self._tone_y = tone_x, tone_y
                self.update()
                if emit and callable(self.on_drag):
                    self.on_drag(tone_x, tone_y)

        def set_ellipsoidal(self, enabled):
            enabled = bool(enabled)
            if enabled != self._ellipsoidal:
                self._ellipsoidal = enabled
                self.update()

        def set_palette(self, colors, weights):
            cleaned = []
            for color in colors or []:
                try:
                    cleaned.append(tuple(
                        max(0.0, min(1.0, float(channel)))
                        for channel in color[:3]))
                except Exception:
                    continue
            if cleaned:
                self._colors = cleaned
            try:
                self._weights = [max(0.05, float(w)) for w in weights]
            except Exception:
                self._weights = [1.0] * len(self._colors)
            if len(self._weights) != len(self._colors):
                self._weights = [1.0] * len(self._colors)
            self.update()

        def _drag_to(self, x, y):
            width = max(1.0, float(self.width()))
            height = max(1.0, float(self.height()))
            self.set_tone(x / width, y / height, emit=True)

        def mousePressEvent(self, event):
            self._drag_to(float(event.position().x()),
                          float(event.position().y()))
            event.accept()

        def mouseMoveEvent(self, event):
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._drag_to(float(event.position().x()),
                              float(event.position().y()))
                event.accept()

        def paintEvent(self, _event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0),
                          max(1.0, self.height() - 1.0))
            mid_x = rect.left() + self._tone_x * rect.width()
            mid_y = rect.top() + self._tone_y * rect.height()
            if self._ellipsoidal:
                # Concentric elliptical preview around the focus.
                painter.setPen(QPen(QColor("#6b7280"), 1.0))
                painter.setBrush(QBrush(
                    QColor.fromRgbF(*_tone(
                        1.0, self._colors, self._weights)),
                    Qt.BrushStyle.SolidPattern))
                painter.drawRoundedRect(rect, 3.0, 3.0)
                painter.setPen(QPen(QColor("#6b7280"), 0.0))
                for step in range(24, -1, -1):
                    raw = step / 24.0
                    red, green, blue = _tone(
                        raw, self._colors, self._weights)
                    painter.setBrush(QBrush(
                        QColor.fromRgbF(red, green, blue),
                        Qt.BrushStyle.SolidPattern))
                    radius_x = max(1.0, raw * rect.width())
                    radius_y = max(1.0, raw * rect.height())
                    painter.drawEllipse(
                        QPointF(mid_x, mid_y), radius_x, radius_y)
            else:
                self._paint_linear(painter, rect, mid_x, mid_y)
            for pen in (QPen(QColor("#ffffff"), 3.0),
                        QPen(QColor("#20232a"), 1.0)):
                painter.setPen(pen)
                painter.drawLine(QPointF(mid_x, rect.top()),
                                 QPointF(mid_x, rect.bottom()))
                painter.drawLine(QPointF(rect.left(), mid_y),
                                 QPointF(rect.right(), mid_y))
            painter.setPen(QPen(QColor("#20232a"), 1.0))
            painter.setBrush(QBrush(QColor("#ffffff"),
                                    Qt.BrushStyle.SolidPattern))
            painter.drawEllipse(QPointF(mid_x, mid_y), 5.0, 5.0)
            painter.end()

        def _paint_linear(self, painter, rect, mid_x, mid_y):
            # Same shifted diagonal as the Croquis pad, so the
            # preview shows where the midpoint blend will sit.
            gradient = QLinearGradient(
                QPointF(mid_x - self._tone_x * rect.width(),
                        mid_y - self._tone_x * rect.height()),
                QPointF(mid_x + (1.0 - self._tone_x) * rect.width(),
                        mid_y + (1.0 - self._tone_x) * rect.height()))
            bias = _clamp_tone((self._tone_x + self._tone_y) * 0.5, 0.5)
            for step in range(25):
                raw = step / 24.0
                if abs(bias - 0.5) >= 1e-6:
                    if raw <= bias:
                        value = 0.5 * (raw / max(bias, 1e-6))
                    else:
                        value = 0.5 + 0.5 * (
                            (raw - bias) / max(1.0 - bias, 1e-6))
                else:
                    value = raw
                red, green, blue = _tone(
                    value, self._colors, self._weights)
                gradient.setColorAt(raw, QColor.fromRgbF(
                    red, green, blue))
            painter.setPen(QPen(QColor("#6b7280"), 1.0))
            painter.setBrush(QBrush(gradient))
            painter.drawRoundedRect(rect, 3.0, 3.0)


    panel = QWidget()
    panel.setWindowTitle(PLUGIN_NAME)
    root = QVBoxLayout(panel)
    root.setContentsMargins(8, 8, 8, 8)
    root.setSpacing(6)

    group = QGroupBox(PLUGIN_NAME)
    form = QFormLayout(group)
    root.addWidget(group)

    scope = QComboBox()
    scope.addItems(list(SURFACE_SCOPES))
    form.addRow("Surface scope", scope)

    direction = QComboBox()
    direction.addItems(list(SURFACE_DIRECTIONS))
    form.addRow("Surface direction", direction)

    axis = QComboBox()
    axis.addItems(list(SURFACE_AXES))
    form.addRow("Axis", axis)

    chosen = [tuple(color) for color in DEFAULT_COLORS]
    chosen_weights = [1.0, 1.0]
    color_rows = QVBoxLayout()
    color_rows.setContentsMargins(0, 0, 0, 0)
    color_rows.setSpacing(4)
    form.addRow("Colors", color_rows)
    add_color_button = QPushButton("Add color")
    form.addRow("", add_color_button)
    palette_sync = {"fn": lambda: None}
    rebuilding_colors = {"on": False}

    def rebuild_color_rows():
        rebuilding_colors["on"] = True
        try:
            while color_rows.count():
                item = color_rows.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
            for index in range(len(chosen)):
                row_widget = QWidget()
                row = QHBoxLayout(row_widget)
                row.setContentsMargins(0, 0, 0, 0)
                button = QPushButton("Color %d" % (index + 1))
                preview = QLabel()
                preview.setFixedWidth(30)
                red, green, blue = (
                    int(round(channel * 255)) for channel in chosen[index])
                preview.setStyleSheet(
                    "background-color: rgb(%d,%d,%d);"
                    " border: 1px solid #888;" % (red, green, blue))

                def pick(_checked=False, i=index):
                    r, g, bl = (
                        int(round(c * 255)) for c in chosen[i])
                    picked = QColorDialog.getColor(
                        QColor(r, g, bl), panel, "Color %d" % (i + 1))
                    if picked.isValid():
                        chosen[i] = (
                            picked.redF(), picked.greenF(), picked.blueF())
                        rebuild_color_rows()
                        palette_sync["fn"]()

                button.clicked.connect(pick)
                row.addWidget(button)
                row.addWidget(preview)
                weight = QDoubleSpinBox()
                weight.setRange(0.05, 20.0)
                weight.setSingleStep(0.05)
                weight.setValue(chosen_weights[index])

                def on_weight(value, i=index):
                    if not rebuilding_colors["on"]:
                        chosen_weights[i] = float(value)
                        palette_sync["fn"]()

                weight.valueChanged.connect(on_weight)
                row.addWidget(QLabel("Weight"))
                row.addWidget(weight)
                delete_button = QPushButton("Delete")
                delete_button.setEnabled(len(chosen) > MIN_COLORS)

                def delete_color(_checked=False, i=index):
                    if len(chosen) <= MIN_COLORS:
                        return
                    del chosen[i]
                    del chosen_weights[i]
                    rebuild_color_rows()
                    palette_sync["fn"]()

                delete_button.clicked.connect(delete_color)
                row.addWidget(delete_button)
                color_rows.addWidget(row_widget)
            add_color_button.setEnabled(len(chosen) < MAX_COLORS)
        finally:
            rebuilding_colors["on"] = False

    def add_color(_checked=False):
        if len(chosen) >= MAX_COLORS:
            return
        extra_index = len(chosen) - len(DEFAULT_COLORS)
        chosen.append(tuple(EXTRA_COLORS[extra_index % len(EXTRA_COLORS)]))
        chosen_weights.append(1.0)
        rebuild_color_rows()
        palette_sync["fn"]()

    add_color_button.clicked.connect(add_color)

    opacity = QSpinBox()
    opacity.setRange(5, 100)
    opacity.setValue(100)
    opacity.setSuffix(" %")
    form.addRow("Opacity", opacity)

    band_count = QSpinBox()
    band_count.setRange(MIN_BAND_COUNT, MAX_BAND_COUNT)
    band_count.setValue(DEFAULT_BAND_COUNT)
    form.addRow("Bands", band_count)

    angle = QDoubleSpinBox()
    angle.setRange(-180.0, 180.0)
    angle.setValue(0.0)
    angle.setSuffix(" deg")
    form.addRow("Angle", angle)

    reverse = QCheckBox("Reverse direction")
    form.addRow(reverse)
    islands = QCheckBox("Detect empty islands")
    islands.setChecked(True)
    form.addRow(islands)
    use_pad = QCheckBox("Use focus / midpoint")
    form.addRow(use_pad)
    ellipsoidal = QCheckBox("Ellipsoidal focus")
    ellipsoidal.setToolTip(
        "Paint by normalised elliptical distance from the drag-pad "
        "focus, inside Surface Paint. Along/Around axis and the "
        "chosen axis orient the ellipse while this is on.")
    form.addRow(ellipsoidal)

    tone_x = QSpinBox()
    tone_x.setRange(5, 95)
    tone_x.setValue(50)
    tone_x.setSuffix(" %")
    form.addRow("Focus X", tone_x)
    tone_y = QSpinBox()
    tone_y.setRange(5, 95)
    tone_y.setValue(50)
    tone_y.setSuffix(" %")
    form.addRow("Focus Y", tone_y)

    tone_pad = _GradientTonePad()
    form.addRow("Gradient tone X/Y (drag)", tone_pad)
    syncing_tone = {"on": False}

    def sync_palette():
        tone_pad.set_palette(list(chosen), list(chosen_weights))

    palette_sync["fn"] = sync_palette

    status = QLabel(
        "Select faces, then apply. Painting a component changes "
        "all its copies.")
    status.setWordWrap(True)

    def on_pad_drag(value_x, value_y):
        if not use_pad.isChecked():
            use_pad.setChecked(True)
        syncing_tone["on"] = True
        try:
            tone_x.setValue(int(round(value_x * 100)))
            tone_y.setValue(int(round(value_y * 100)))
        finally:
            syncing_tone["on"] = False
        label = ("Ellipsoidal focus" if ellipsoidal.isChecked()
                 else "Gradient tone")
        status.setText(
            "%s at %d %% / %d %%. Apply to use it."
            % (label, tone_x.value(), tone_y.value()))

    tone_pad.on_drag = on_pad_drag

    def on_tone_spin(_value):
        if not syncing_tone["on"]:
            tone_pad.set_tone(tone_x.value() / 100.0,
                              tone_y.value() / 100.0)

    tone_x.valueChanged.connect(on_tone_spin)
    tone_y.valueChanged.connect(on_tone_spin)

    def on_ellipsoidal_toggled(checked):
        if checked and not use_pad.isChecked():
            use_pad.setChecked(True)
        tone_pad.set_ellipsoidal(checked)
        status.setText(
            "Ellipsoidal focus on: drag the pad to place the centre."
            if checked else
            "Ellipsoidal focus off: Along/Around axis apply.")

    ellipsoidal.toggled.connect(on_ellipsoidal_toggled)
    rebuild_color_rows()
    sync_palette()

    settings_row = QHBoxLayout()
    save_button = QPushButton("Save settings")
    export_button = QPushButton("Export settings...")
    import_button = QPushButton("Import settings...")
    settings_row.addWidget(save_button)
    settings_row.addWidget(export_button)
    settings_row.addWidget(import_button)
    root.addLayout(settings_row)

    apply_button = QPushButton("Apply gradient")
    apply_button.setStyleSheet("font-weight: bold; padding: 8px;")
    root.addWidget(apply_button)
    root.addWidget(status)
    root.addStretch(1)

    def settings():
        return _clean_settings({
            "colors": [list(color) for color in chosen],
            "weights": list(chosen_weights),
            "opacity": opacity.value() / 100.0,
            "band_count": band_count.value(),
            "angle": angle.value(),
            "reverse_direction": reverse.isChecked(),
            "detect_empty_islands": islands.isChecked(),
            "use_visual_pad": use_pad.isChecked(),
            "ellipsoidal_focus": ellipsoidal.isChecked(),
            "tone_x": tone_x.value() / 100.0,
            "tone_y": tone_y.value() / 100.0,
            "surface_direction": direction.currentText(),
            "surface_axis": axis.currentText(),
            "surface_scope": scope.currentText(),
        })

    def apply_settings(raw):
        cleaned = _clean_settings(raw)
        chosen[:] = [tuple(color) for color in cleaned["colors"]]
        chosen_weights[:] = list(cleaned["weights"])
        rebuild_color_rows()
        opacity.setValue(int(round(cleaned["opacity"] * 100)))
        band_count.setValue(cleaned["band_count"])
        angle.setValue(cleaned["angle"])
        reverse.setChecked(cleaned["reverse_direction"])
        islands.setChecked(cleaned["detect_empty_islands"])
        use_pad.setChecked(cleaned["use_visual_pad"])
        ellipsoidal.setChecked(cleaned["ellipsoidal_focus"])
        tone_pad.set_ellipsoidal(cleaned["ellipsoidal_focus"])
        tone_x.setValue(int(round(cleaned["tone_x"] * 100)))
        tone_y.setValue(int(round(cleaned["tone_y"] * 100)))
        tone_pad.set_tone(cleaned["tone_x"], cleaned["tone_y"])
        direction.setCurrentText(cleaned["surface_direction"])
        axis.setCurrentText(cleaned["surface_axis"])
        scope.setCurrentText(cleaned["surface_scope"])
        sync_palette()
        return cleaned

    def current_scene():
        viewport = getattr(app, "viewport", None)
        return getattr(viewport, "scene", None)

    loaded_scene = {"id": None}

    def load_saved_settings(force=False):
        scene = current_scene()
        if scene is None:
            return False
        if not force and loaded_scene["id"] == id(scene):
            return False
        loaded_scene["id"] = id(scene)
        plugin_data = getattr(scene, "plugin_data", None)
        carrier = None
        if isinstance(plugin_data, dict):
            carrier = plugin_data.get(SETTINGS_KEY)
            if not isinstance(carrier, dict):
                # Settings saved before the gradient_paint id.
                carrier = plugin_data.get(LEGACY_SETTINGS_KEY)
        saved = carrier.get("settings") if isinstance(carrier, dict) else None
        if saved is None:
            apply_settings(_default_settings())
            return False
        try:
            apply_settings(saved)
        except Exception:
            apply_settings(_default_settings())
            return False
        status.setText("Saved settings loaded from this file.")
        return True

    def save_settings(_checked=False):
        scene = current_scene()
        if scene is None:
            status.setText("No file is available for saving settings.")
            return
        plugin_data = getattr(scene, "plugin_data", None)
        if not isinstance(plugin_data, dict):
            status.setText(
                "This file does not expose plugin data for settings.")
            return
        carrier = plugin_data.get(SETTINGS_KEY)
        if not isinstance(carrier, dict):
            carrier = {}
            plugin_data[SETTINGS_KEY] = carrier
        carrier["settings"] = settings()
        # Mirror under the legacy key so files stay readable by the
        # previous build; loading prefers the gradient_paint key.
        legacy = plugin_data.get(LEGACY_SETTINGS_KEY)
        if not isinstance(legacy, dict):
            legacy = {}
            plugin_data[LEGACY_SETTINGS_KEY] = legacy
        legacy["settings"] = carrier["settings"]
        loaded_scene["id"] = id(scene)
        status.setText(
            "Settings saved in this file. Save the file to keep them.")

    def export_settings(_checked=False):
        path, _filter = QFileDialog.getSaveFileName(
            panel, "Export gradient settings", "gradient_settings.json",
            "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(_settings_payload(settings()), handle, indent=2)
                handle.write("\n")
        except Exception as error:
            QMessageBox.warning(panel, PLUGIN_NAME, str(error))
            return
        status.setText("Settings exported.")

    def import_settings(_checked=False):
        path, _filter = QFileDialog.getOpenFileName(
            panel, "Import gradient settings", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            cleaned = _clean_settings(raw)
        except Exception as error:
            QMessageBox.warning(
                panel, PLUGIN_NAME,
                "Settings were not imported:\n%s" % (error,))
            status.setText("Import refused; current settings unchanged.")
            return
        apply_settings(cleaned)
        status.setText("Settings imported.")

    save_button.clicked.connect(save_settings)
    export_button.clicked.connect(export_settings)
    import_button.clicked.connect(import_settings)

    def apply_gradient(_checked=False):
        viewport = getattr(app, "viewport", None)
        if viewport is None:
            status.setText("No viewport available.")
            return
        if not _HISTORY_OK:
            QMessageBox.warning(
                panel, PLUGIN_NAME,
                "Core history commands are unavailable: "
                + _HISTORY_ERROR)
            return
        try:
            _apply_surface_gradient(viewport, settings())
            status.setText("Applied. See the viewport status line.")
        except Exception as error:
            QMessageBox.warning(panel, PLUGIN_NAME, str(error))

    apply_button.clicked.connect(apply_gradient)
    panel.refresh = lambda: load_saved_settings()
    panel.gradient_settings = settings
    panel.apply_gradient_settings = apply_settings
    load_saved_settings(force=True)
    return panel

def setup(app):
    global _APP, _PANEL
    _APP = app
    panel = _build_panel(app)
    _PANEL = panel
    dock = None
    for attempt in (
        lambda: app.add_panel(PLUGIN_NAME, panel),
        lambda: app.add_panel(PLUGIN_NAME, panel,
                              name=PLUGIN_ID),
    ):
        try:
            dock = attempt()
            break
        except Exception:
            continue
    if dock is None:
        raise RuntimeError("Could not create the Gradient Paint panel.")
    _PANEL = dock
    try:
        app.add_menu_action(
            PLUGIN_NAME + "...",
            lambda: app.show_panel(dock),
            tip="Paint banded gradients on selected faces.",
        )
    except Exception:
        pass
    return dock
