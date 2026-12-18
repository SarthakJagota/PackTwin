"""Build conceptual cylinder meshes from a PackTwin solver frame."""

from math import cos, sin, tau

import plotly.graph_objects as go

from .pack_comparison import DESIGNS

PACK_LAYOUT = "Pack layout"
GROUP_VIEW = "Inspect parallel group"
BASELINE_PARALLEL = DESIGNS["B0"].parallel
RADIUS = 0.38
HEIGHT = 2.32
CELL_SPACING = 1.33
GROUP_SPACING = 4.04
SEGMENTS = 20
ANGLES = tuple(index * tau / SEGMENTS for index in range(SEGMENTS))
ADDED_COLOR = "#d79028"
STRESS_COLOR = "#ad2948"
SELECTED_COLOR = "#097b73"


def peak_40a_frame(trace, case):
    """Use the earliest maximum at 40 A, ignoring floating-point noise on a plateau."""
    frames = (row for row in trace if row["phase"] == "discharge_40a")
    return max(frames, key=lambda row: round(row[f"{case}_highest_cell_current_a"], 12))


def _group_origin(group, close_up):
    if close_up:
        return 0.0, 0.0
    row, column = divmod(group - 1, 5)
    return column * GROUP_SPACING, row * GROUP_SPACING


def _cell_center(group, position, close_up):
    x, y = _group_origin(group, close_up)
    row, column = divmod(position - 1, 3)
    return x + column * CELL_SPACING, y + row * CELL_SPACING


def _cylinder(center_x, center_y):
    ring = [(center_x + RADIUS * cos(angle), center_y + RADIUS * sin(angle)) for angle in ANGLES]
    vertices = [(x, y, height) for height in (0.0, HEIGHT) for x, y in ring]
    vertices.extend(((center_x, center_y, 0.0), (center_x, center_y, HEIGHT)))
    faces = []
    for start in range(SEGMENTS):
        end = (start + 1) % SEGMENTS
        faces.extend((
            (start, end, end + SEGMENTS), (start, end + SEGMENTS, start + SEGMENTS),
            (2 * SEGMENTS, end, start), (2 * SEGMENTS + 1, start + SEGMENTS, end + SEGMENTS),
        ))
    return vertices, faces


def _add_ring(figure, center_x, center_y, color, name):
    angles = (*ANGLES, ANGLES[0])
    radius = RADIUS + 0.055
    figure.add_trace(go.Scatter3d(
        x=[center_x + radius * cos(angle) for angle in angles],
        y=[center_y + radius * sin(angle) for angle in angles], z=[HEIGHT + 0.025] * len(angles),
        mode="lines", line={"color": color, "width": 7}, hoverinfo="skip", showlegend=False, name=name,
    ))


def _outline_caps(figure, centers):
    x, y, z = [], [], []
    for center_x, center_y, _ in centers:
        for angle in (*ANGLES, ANGLES[0]):
            x.append(center_x + RADIUS * cos(angle))
            y.append(center_y + RADIUS * sin(angle))
            z.append(HEIGHT + 0.01)
        x.append(None)
        y.append(None)
        z.append(None)
    figure.add_trace(go.Scatter3d(
        x=x, y=y, z=z, mode="lines", line={"color": "#27465b", "width": 2},
        hoverinfo="skip", showlegend=False,
    ))


def pack_figure(design_id, currents, selected_group, view, *, stress, training_limit, peak_current):
    """Render group-by-position currents without changing the solver data."""
    design = DESIGNS[design_id]
    close_up = view == GROUP_VIEW
    groups = (selected_group,) if close_up else range(1, design.series + 1)
    vertices, faces, annotations, colors = [], [], [], []
    marks = []
    cell_centers = []
    for group in groups:
        for position in range(1, design.parallel + 1):
            current = float(currents[group - 1, position - 1])
            added = position > BASELINE_PARALLEL
            lower_r0 = stress and (group, position) == (1, 1)
            x, y = _cell_center(group, position, close_up)
            cell_vertices, cell_faces = _cylinder(x, y)
            offset = len(vertices)
            vertices.extend(cell_vertices)
            faces.extend(tuple(offset + index for index in face) for face in cell_faces)
            notes = [label for flag, label in ((added, "Added in A1"), (lower_r0, "Synthetic lower-R0 cell")) if flag]
            comment = "<br>" + "<br>".join(notes) if notes else ""
            annotations.extend([(group, position, current, comment)] * len(cell_vertices))
            color = ADDED_COLOR if added else SELECTED_COLOR if group == selected_group else "#7791aa"
            colors.extend([color] * len(cell_vertices))
            cell_centers.append((x, y, position))
            if lower_r0:
                marks.append((x, y, STRESS_COLOR, "Lower-R0 cell"))
            if added and close_up:
                marks.append((x, y, ADDED_COLOR, "Added in A1"))

    palette = {"vertexcolor": colors}
    if close_up:
        palette = {
            "intensity": [row[2] for row in annotations],
            "colorscale": "Viridis", "cmin": min(0.0, min(row[2] for row in annotations)),
            "cmax": max(training_limit, peak_current), "showscale": True,
            "colorbar": {"title": {"text": "Discharge<br>current (A)", "side": "top"}, "thickness": 12,
                         "len": 0.76, "tickformat": ".1f", "nticks": 6, "x": 0.98},
        }

    vx, vy, vz = zip(*vertices, strict=True)
    i, j, k = zip(*faces, strict=True)
    figure = go.Figure(go.Mesh3d(
        x=vx, y=vy, z=vz, i=i, j=j, k=k, customdata=annotations,
        hovertemplate="Group %{customdata[0]} · Position %{customdata[1]}<br>Simulated discharge: "
                      "%{customdata[2]:.3f} A%{customdata[3]}<extra></extra>",
        flatshading=True, lighting={"ambient": 0.65, "diffuse": 0.66, "specular": 0.13, "roughness": 0.8},
        lightposition={"x": 3, "y": -4, "z": 9}, name="Cells", **palette,
    ))
    for x, y, color, name in marks:
        _add_ring(figure, x, y, color, name)

    if close_up:
        _outline_caps(figure, cell_centers)
        figure.add_trace(go.Scatter3d(
            x=[x for x, _, _ in cell_centers], y=[y for _, y, _ in cell_centers],
            z=[HEIGHT + 0.17] * len(cell_centers), text=[str(position) for _, _, position in cell_centers],
            mode="text", textfont={"size": 14, "color": "#17324a"}, hoverinfo="skip", showlegend=False,
        ))
    else:
        x, y = _group_origin(selected_group, close_up=False)
        edge = CELL_SPACING * 2 + RADIUS + 0.11
        inset = RADIUS + 0.11
        figure.add_trace(go.Scatter3d(
            x=[x-inset, x+edge, x+edge, x-inset, x-inset], y=[y-inset, y-inset, y+edge, y+edge, y-inset],
            z=[0.02] * 5, mode="lines", line={"color": SELECTED_COLOR, "width": 5},
            hoverinfo="skip", showlegend=False, name=f"Selected group {selected_group}",
        ))
        group_centers = [_group_origin(group, close_up=False) for group in groups]
        figure.add_trace(go.Scatter3d(
            x=[x + CELL_SPACING for x, _ in group_centers], y=[y + CELL_SPACING for _, y in group_centers],
            z=[HEIGHT + 0.37] * len(group_centers), text=[f"G{group}" for group in groups], mode="text",
            textfont={"size": 12, "color": "#17324a"}, hoverinfo="skip", showlegend=False,
        ))

    camera = {"x": 0.96, "y": -1.37, "z": 2.10} if close_up else {"x": 0.78, "y": -1.20, "z": 1.66}
    axis = {"visible": False, "showbackground": False}
    figure.update_layout(
        height=410, margin={"l": 0, "r": 8, "b": 0, "t": 12}, paper_bgcolor="#ffffff",
        uirevision=f"{design_id}/{view}/{selected_group}", showlegend=False,
        scene={"xaxis": axis, "yaxis": axis, "zaxis": axis, "aspectmode": "data", "bgcolor": "#ffffff",
               "camera": {"eye": camera, "projection": {"type": "orthographic"}}},
        font={"color": "#17324a"}, hoverlabel={"bgcolor": "#17324a", "font_color": "#ffffff"},
    )
    return figure
