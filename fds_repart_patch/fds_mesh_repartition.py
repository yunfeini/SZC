"""Repartition a pre-meshed FDS input across an adjustable MPI rank grid.

The T1 ``demo_-_F10-F16`` case is stored as 12 pre-partitioned ``MESH`` blocks
arranged on a regular Cartesian grid (3 x-segments, 1 y-segment, 4 z-segments).
Those blocks carry fixed ``MPI_PROCESS=0..5`` labels, which forces a 6-rank run.

This module rewrites only the ``MESH`` records:

- Every block is interpreted as one cell on a 3D Cartesian *block grid*.
- A target rank count ``N`` is split into ``nx * ny * nz = N`` axis partitions.
- The existing axis segments are regrouped (and, when needed, re-split) so each
  rank receives a balanced, contiguous set of mesh blocks.
- New ``MESH`` lines are emitted with fresh ``IJK/XB/MPI_PROCESS`` values.

All other FDS records (OBST, VENT, SLCF, PL3D, ...) are preserved verbatim.
OBST/VENT/SLCF records in this case use coordinates, not MESH_ID references, so
re-meshing does not invalidate them. This guarantee is asserted by the caller
through :func:`case_is_repairable_by_coordinates`.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
import re
from pathlib import Path


_MESH_RE = re.compile(r"&MESH\b(?P<body>.*?)/", re.DOTALL)


@dataclass(frozen=True)
class MeshBlock:
    """One original FDS MESH block."""

    line: str
    ijk: tuple[int, int, int]
    xb: tuple[float, float, float, float, float, float]
    mpi_process: int | None

    @property
    def cells(self) -> int:
        return self.ijk[0] * self.ijk[1] * self.ijk[2]

    @property
    def bounds(self) -> tuple[float, float, float, float, float, float]:
        return self.xb


def _float(value: str) -> float:
    return float(value.strip().replace("D", "E").replace("d", "e"))


def parse_mesh_blocks(text: str) -> list[MeshBlock]:
    blocks: list[MeshBlock] = []
    for match in _MESH_RE.finditer(text):
        body = match.group("body")
        ijk_match = re.search(r"IJK\s*=\s*([^,]+),([^,]+),([^,]+)", body)
        xb_match = re.search(
            r"XB\s*=\s*([^,]+),([^,]+),([^,]+),([^,]+),([^,]+),([^,]+)", body
        )
        process_match = re.search(r"MPI_PROCESS\s*=\s*(\d+)", body)
        if not ijk_match or not xb_match:
            raise ValueError(f"cannot parse MESH line: {match.group(0)[:80]}")
        blocks.append(
            MeshBlock(
                line=match.group(0),
                ijk=tuple(int(value.strip()) for value in ijk_match.groups()),
                xb=tuple(_float(value) for value in xb_match.groups()),
                mpi_process=int(process_match.group(1)) if process_match else None,
            )
        )
    if not blocks:
        raise ValueError("no MESH records found in FDS input")
    return blocks


@dataclass(frozen=True)
class AxisSegment:
    """One existing segment along an axis, with uniform cell spacing."""

    cells: int
    lo: float
    hi: float

    @property
    def step(self) -> float:
        return (self.hi - self.lo) / self.cells


def _axis_segments(blocks: list[MeshBlock]) -> tuple[list[AxisSegment], list[AxisSegment], list[AxisSegment]]:
    """Unique ordered segments along each axis from all blocks."""
    xs: list[AxisSegment] = []
    ys: list[AxisSegment] = []
    zs: list[AxisSegment] = []
    for idx, store in enumerate((xs, ys, zs)):
        pairs = sorted({_axis_pair(block, idx) for block in blocks})
        for lo, hi in pairs:
            candidates = [block for block in blocks if _axis_pair(block, idx) == (lo, hi)]
            if not candidates:
                continue
            store.append(AxisSegment(cells=candidates[0].ijk[idx], lo=lo, hi=hi))
    return xs, ys, zs


def _axis_pair(block: MeshBlock, axis: int) -> tuple[float, float]:
    if axis == 0:
        return (block.xb[0], block.xb[1])
    if axis == 1:
        return (block.xb[2], block.xb[3])
    return (block.xb[4], block.xb[5])


def _balanced_split(segments: list[AxisSegment], parts: int) -> list[AxisSegment]:
    """Split an axis into ``parts`` contiguous groups with balanced cell counts.

    Splits may land inside a uniform segment; the returned segments are
    themselves uniform because the source segments are uniform.
    """
    if parts <= 0:
        raise ValueError("parts must be positive")
    total = sum(segment.cells for segment in segments)
    if total < parts:
        raise ValueError("cannot split an axis into more parts than cells")
    target = total / parts
    cuts: list[int] = []
    for index in range(1, parts):
        cuts.append(round(index * target))
    cuts.append(total)

    def coord_at(cell_index: int) -> float:
        remaining = cell_index
        for segment in segments:
            if remaining <= segment.cells:
                return segment.lo + remaining * segment.step
            remaining -= segment.cells
        return segments[-1].hi

    result: list[AxisSegment] = []
    prev = 0
    for cut in cuts:
        lo = coord_at(prev)
        hi = coord_at(cut)
        if cut > prev and hi - lo > 1e-12:
            result.append(AxisSegment(cells=cut - prev, lo=lo, hi=hi))
        prev = cut
    if len(result) != parts:
        raise ValueError("balanced split produced an unexpected partition count")
    return result


def _factor_triples(n: int) -> list[tuple[int, int, int]]:
    """All ordered triples ``(nx, ny, nz)`` whose product equals n."""
    triples: list[tuple[int, int, int]] = []
    for nx in range(1, n + 1):
        if n % nx:
            continue
        rest = n // nx
        for ny in range(1, rest + 1):
            if rest % ny:
                continue
            nz = rest // ny
            triples.append((nx, ny, nz))
    return triples


def _group_extents(
    segment_counts: list[int],
    segment_edges: list[float],
    group: list[int],
) -> tuple[int, list[float]]:
    """Combine a contiguous group of segments into one extent."""
    lo_index = 0
    for start in range(len(segment_counts)):
        match = segment_counts[start : start + len(group)] == group
        if match:
            lo_index = start
            break
    hi_index = lo_index + len(group) - 1
    total_cells = sum(group)
    lo = segment_edges[lo_index]
    hi = segment_edges[hi_index + 1]
    return total_cells, [lo, hi]


def _render_mesh_line(
    rank: int,
    serial: int,
    ijk: tuple[int, int, int],
    xb: tuple[float, float, float, float, float, float],
) -> str:
    ijk_text = ",".join(str(value) for value in ijk)
    xb_text = ",".join(_format_float(value) for value in xb)
    return (
        f"&MESH ID='Mesh-R{rank:02d}-{serial:02d}', "
        f"IJK={ijk_text}, "
        f"XB={xb_text}, "
        f"MPI_PROCESS={rank}/"
    )


def _format_float(value: float) -> str:
    if abs(value - round(value)) < 1e-12:
        return str(int(round(value)))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def build_repartition(
    text: str,
    target_ranks: int,
) -> tuple[str, dict[str, object]]:
    """Return a rewritten FDS text and a report payload."""
    if target_ranks <= 0:
        raise ValueError("target_ranks must be positive")

    blocks = parse_mesh_blocks(text)
    x_segments, y_segments, z_segments = _axis_segments(blocks)
    triples = _factor_triples(target_ranks)
    requested_axis = os.environ.get("FDS_REPART_AXIS", "").strip()
    if requested_axis:
        parts = tuple(int(value) for value in re.split(r"[x,\s]+", requested_axis))
        if len(parts) != 3 or min(parts) <= 0 or math.prod(parts) != target_ranks:
            raise ValueError(
                f"FDS_REPART_AXIS={requested_axis!r} must be three positive factors of {target_ranks}"
            )
        triples = [parts]

    best: tuple[float, tuple[int, int, int], list[AxisSegment], list[AxisSegment], list[AxisSegment]] | None = None
    for nx, ny, nz in triples:
        try:
            x_parts = _balanced_split(x_segments, nx)
            y_parts = _balanced_split(y_segments, ny)
            z_parts = _balanced_split(z_segments, nz)
        except ValueError:
            continue
        loads: list[int] = []
        for x_part in x_parts:
            for y_part in y_parts:
                for z_part in z_parts:
                    loads.append(x_part.cells * y_part.cells * z_part.cells)
        if not loads:
            continue
        imbalance = max(loads) / min(loads)
        candidate = (imbalance, (nx, ny, nz), x_parts, y_parts, z_parts)
        if best is None or candidate[0] < best[0]:
            best = candidate

    if best is None:
        raise ValueError(
            f"cannot decompose {target_ranks} ranks over the mesh cell grid"
        )

    imbalance, (nx, ny, nz), x_parts, y_parts, z_parts = best

    new_lines: list[str] = []
    assignment: list[dict[str, object]] = []
    rank = 0
    serial = 0
    loads: list[int] = []
    for x_part in x_parts:
        for y_part in y_parts:
            for z_part in z_parts:
                i = x_part.cells
                j = y_part.cells
                k = z_part.cells
                xb = (x_part.lo, x_part.hi, y_part.lo, y_part.hi, z_part.lo, z_part.hi)
                new_lines.append(_render_mesh_line(rank, serial, (i, j, k), xb))
                cells = i * j * k
                loads.append(cells)
                assignment.append(
                    {
                        "rank": rank,
                        "serial": serial,
                        "ijk": [i, j, k],
                        "xb": list(xb),
                        "cells": cells,
                    }
                )
                serial += 1
                rank += 1

    # Replace all original MESH lines with the new MESH block set.
    rewritten = _MESH_RE.sub("", text)
    insertion_index = rewritten.find("&TAIL")
    if insertion_index < 0:
        insertion_index = len(rewritten)
    mesh_text = "\n".join(new_lines) + "\n"
    rewritten = rewritten[:insertion_index] + mesh_text + rewritten[insertion_index:]

    report: dict[str, object] = {
        "workflow": "fds_mesh_repartition",
        "version": 1,
        "status": "planned",
        "target_ranks": target_ranks,
        "axis_partition": {"nx": nx, "ny": ny, "nz": nz},
        "rank_count": target_ranks,
        "mesh_count": len(new_lines),
        "total_cells": sum(loads),
        "min_rank_cells": min(loads),
        "max_rank_cells": max(loads),
        "imbalance_ratio": round(max(loads) / min(loads), 6),
        "assignment": assignment,
    }
    return rewritten, report


def _groups_to_edges(groups: list[list[int]], full_edges: list[float]) -> list[float]:
    """Compute segment boundary coordinates after grouping."""
    edges = [full_edges[0]]
    cursor = 0
    for group in groups:
        cursor += len(group)
        edges.append(full_edges[cursor])
    return edges


def case_is_repairable_by_coordinates(text: str) -> bool:
    """True when this FDS text contains no MESH_ID-referencing records.

    FDS records that can carry MESH_ID are VENT, OBST, DEVC, SLCF, PL3D, BNDF,
    HVAC, INIT, ZONE, and a few others. We only rewrite the case when none of
    those records uses MESH_ID. The current T1 case uses plain XB/PB/ID records.
    """
    for record in ("VENT", "OBST", "DEVC", "SLCF", "PL3D", "BNDF", "HVAC", "INIT", "ZONE"):
        for match in re.finditer(rf"&{record}\b(?P<body>.*?)/", text, re.DOTALL):
            if re.search(r"MESH_ID\s*=", match.group("body"), re.IGNORECASE):
                return False
    return True
