"""Validated, cached diagram rendering with priority: mmdc -> Graphviz -> Pillow structured spec -> text.

Does NOT assume Pillow can parse arbitrary Mermaid syntax: Pillow renders strictly from
a validated `StructuredDiagramSpec` (predefined flowchart or sequence layouts only).
"""

from dataclasses import dataclass, field
import hashlib
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from backend.app.core.logging import get_logger

logger = get_logger(__name__)

DEFAULT_RENDER_TIMEOUT_SECONDS = 15.0
_ALLOWED_HEADERS = ("flowchart", "graph", "sequencediagram")
_FORBIDDEN_DIRECTIVE_RE = re.compile(r"%%\{|click\s+|href\s*=|javascript:", re.IGNORECASE)
_FLOW_NODE_EDGE_RE = re.compile(
    r'^\s*([A-Za-z0-9_]+)(?:\["([^"]+)"\]|\[([^\]]+)\])?\s*(?:-->|->)\s*'
    r'([A-Za-z0-9_]+)(?:\["([^"]+)"\]|\[([^\]]+)\])?\s*$'
)
_FLOW_NODE_ONLY_RE = re.compile(r'^\s*([A-Za-z0-9_]+)(?:\["([^"]+)"\]|\[([^\]]+)\])\s*$')
_SEQ_PARTICIPANT_RE = re.compile(r"^\s*participant\s+([A-Za-z0-9_]+)(?:\s+as\s+(.+))?\s*$", re.I)
_SEQ_MSG_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*(-->>|->>|-->|->)\s*([A-Za-z0-9_]+)\s*:\s*(.+?)\s*$")


@dataclass(frozen=True)
class StructuredDiagramSpec:
    """Shared validated representation used by Graphviz and Pillow fallback renderers."""

    kind: Literal["flowchart", "sequence"]
    nodes: dict[str, str] = field(default_factory=dict)  # id -> label
    edges: list[tuple[str, str]] = field(default_factory=list)
    participants: list[tuple[str, str]] = field(default_factory=list)  # (id, label)
    messages: list[tuple[str, str, str, bool]] = field(default_factory=list)  # (src, dst, label, dashed)


@dataclass(frozen=True)
class DiagramRenderResult:
    cache_key: str
    png_bytes: bytes | None
    width_px: int | None
    height_px: int | None
    renderer_used: str  # mmdc | graphviz | pillow_fallback | text_fallback | cache
    fallback_text: str
    warnings: list[str] = field(default_factory=list)


def compute_diagram_hash(spec: str) -> str:
    normalized = "\n".join(line.rstrip() for line in spec.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def validate_mermaid_spec(spec: str) -> tuple[bool, str | None]:
    """Validate Mermaid header and reject unsafe or empty specs prior to rendering."""
    cleaned = spec.strip()
    if not cleaned:
        return False, "Empty diagram specification."
    if len(cleaned) > 12000:
        return False, "Diagram specification exceeds safe size limit."
    if _FORBIDDEN_DIRECTIVE_RE.search(cleaned):
        return False, "Diagram contains disallowed directive or link."
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    header = first_line.split()[0].lower() if first_line else ""
    if header not in _ALLOWED_HEADERS:
        return False, f"Unsupported diagram header '{header}'."
    return True, None


def parse_structured_spec(mermaid_spec: str) -> StructuredDiagramSpec | None:
    """Parse supported predefined flowchart or sequenceDiagram subsets into StructuredDiagramSpec."""
    lines = [ln.strip() for ln in mermaid_spec.strip().splitlines() if ln.strip() and not ln.strip().startswith("%%")]
    if not lines:
        return None
    header = lines[0].split()[0].lower()

    if header == "sequencediagram":
        participants_map: dict[str, str] = {}
        order: list[str] = []
        messages: list[tuple[str, str, str, bool]] = []
        for ln in lines[1:]:
            mp = _SEQ_PARTICIPANT_RE.match(ln)
            if mp:
                pid = mp.group(1)
                lbl = (mp.group(2) or pid).strip()
                if pid not in participants_map:
                    order.append(pid)
                participants_map[pid] = lbl
                continue
            mm = _SEQ_MSG_RE.match(ln)
            if mm:
                src, arrow, dst, msg = mm.group(1), mm.group(2), mm.group(3), mm.group(4).strip()
                for pid in (src, dst):
                    if pid not in participants_map:
                        order.append(pid)
                        participants_map[pid] = pid
                messages.append((src, dst, msg, arrow.startswith("--")))
                continue
            return None  # Unknown syntax -> do not guess
        if not messages or len(order) > 8 or len(messages) > 16:
            return None
        return StructuredDiagramSpec(
            kind="sequence",
            participants=[(pid, participants_map[pid]) for pid in order],
            messages=messages,
        )

    if header in ("flowchart", "graph"):
        nodes: dict[str, str] = {}
        edges: list[tuple[str, str]] = []
        for ln in lines[1:]:
            me = _FLOW_NODE_EDGE_RE.match(ln)
            if me:
                s_id, s_l1, s_l2, d_id, d_l1, d_l2 = me.groups()
                nodes[s_id] = (s_l1 or s_l2 or nodes.get(s_id) or s_id).strip()
                nodes[d_id] = (d_l1 or d_l2 or nodes.get(d_id) or d_id).strip()
                edges.append((s_id, d_id))
                continue
            mn = _FLOW_NODE_ONLY_RE.match(ln)
            if mn:
                nid, l1, l2 = mn.groups()
                nodes[nid] = (l1 or l2 or nid).strip()
                continue
            return None  # Unknown syntax -> do not guess
        if not nodes or len(nodes) > 16:
            return None
        return StructuredDiagramSpec(kind="flowchart", nodes=nodes, edges=edges)

    return None


def _build_text_fallback(title: str, spec: str, structured: StructuredDiagramSpec | None) -> str:
    if structured is not None and structured.kind == "sequence":
        steps = [f"{s} -> {d}: {m}" for s, d, m, _ in structured.messages]
        return f"Diagram ({title}): " + "; ".join(steps)
    if structured is not None and structured.kind == "flowchart" and structured.edges:
        steps = [
            f"{structured.nodes.get(s, s)} -> {structured.nodes.get(d, d)}"
            for s, d in structured.edges
        ]
        return f"Diagram ({title}): " + "; ".join(steps)
    compact = " | ".join(ln.strip() for ln in spec.splitlines() if ln.strip())[:300]
    return f"Diagram ({title}): {compact}"


def _render_via_mmdc(spec: str, *, timeout_seconds: float) -> bytes | None:
    mmdc = shutil.which("mmdc")
    if not mmdc:
        return None
    with tempfile.TemporaryDirectory(prefix="prepnexus_mmdc_") as tmp:
        src = Path(tmp) / "diagram.mmd"
        out = Path(tmp) / "diagram.png"
        src.write_text(spec, encoding="utf-8")
        try:
            proc = subprocess.run(
                [mmdc, "-i", str(src), "-o", str(out), "-b", "white", "-s", "2"],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            if proc.returncode == 0 and out.is_file() and out.stat().st_size > 0:
                return out.read_bytes()
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("mmdc rendering failed: %s", type(exc).__name__)
    return None


def _render_via_graphviz(structured: StructuredDiagramSpec, *, timeout_seconds: float) -> bytes | None:
    dot_bin = shutil.which("dot")
    if not dot_bin or structured.kind != "flowchart":
        return None
    lines = [
        "digraph G {",
        '  graph [rankdir=TB, bgcolor="white", pad=0.3, dpi=150];',
        '  node [shape=box, style="rounded,filled", fillcolor="#EEF2FF", color="#3730A3", fontname="Helvetica", fontsize=11];',
        '  edge [color="#4F46E5", penwidth=1.4];',
    ]
    for nid, lbl in structured.nodes.items():
        safe = lbl.replace('"', "'")[:52]
        lines.append(f'  "{nid}" [label="{safe}"];')
    for s, d in structured.edges:
        lines.append(f'  "{s}" -> "{d}";')
    lines.append("}")
    try:
        proc = subprocess.run(
            [dot_bin, "-Tpng"],
            input="\n".join(lines).encode("utf-8"),
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("Graphviz rendering failed: %s", type(exc).__name__)
    return None


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _render_pillow_fallback(structured: StructuredDiagramSpec) -> bytes:
    """Render clean, deterministic PNGs strictly for validated flowchart or sequence layouts."""
    font = _load_font(15)
    font_bold = _load_font(16)

    if structured.kind == "sequence":
        n_part = max(1, len(structured.participants))
        n_msg = len(structured.messages)
        col_w = 240
        pad_x = 60
        width = max(560, pad_x * 2 + n_part * col_w)
        top_y = 78
        step_y = 66
        height = max(240, top_y + (n_msg + 1) * step_y + 44)

        img = Image.new("RGB", (width, height), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        centers: dict[str, int] = {}
        for i, (pid, label) in enumerate(structured.participants):
            cx = pad_x + i * col_w + col_w // 2
            centers[pid] = cx
            box_w, box_h = 160, 42
            draw.rounded_rectangle(
                [cx - box_w // 2, 22, cx + box_w // 2, 22 + box_h],
                radius=8,
                fill=(238, 242, 255),
                outline=(55, 48, 163),
                width=2,
            )
            draw.text((cx, 43), label[:20], fill=(30, 27, 75), font=font_bold, anchor="mm")
            # Dashed lifeline
            for y in range(68, height - 24, 14):
                draw.line([(cx, y), (cx, min(y + 8, height - 24))], fill=(156, 163, 175), width=2)

        for idx, (src, dst, msg, dashed) in enumerate(structured.messages):
            y = top_y + (idx + 1) * step_y
            sx = centers[src]
            dx = centers[dst]
            color = (79, 70, 229)
            if dashed:
                step = 12 if dx > sx else -12
                x = sx
                while (dx > sx and x < dx) or (dx < sx and x > dx):
                    nx = min(x + 7, dx) if dx > sx else max(x - 7, dx)
                    draw.line([(x, y), (nx, y)], fill=color, width=2)
                    x += step
            else:
                draw.line([(sx, y), (dx, y)], fill=color, width=3)
            # Arrowhead
            direction = 1 if dx >= sx else -1
            draw.polygon(
                [(dx, y), (dx - direction * 11, y - 6), (dx - direction * 11, y + 6)],
                fill=color,
            )
            mid_x = (sx + dx) // 2
            draw.rectangle([mid_x - 78, y - 28, mid_x + 78, y - 8], fill=(255, 255, 255))
            draw.text((mid_x, y - 18), msg[:26], fill=(17, 24, 39), font=font, anchor="mm")

        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    # Flowchart vertical layout
    node_ids = list(structured.nodes.keys())
    box_w, box_h = 360, 56
    gap_y = 44
    pad_x, pad_y = 80, 36
    width = box_w + pad_x * 2
    height = pad_y * 2 + len(node_ids) * box_h + max(0, len(node_ids) - 1) * gap_y
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    positions: dict[str, tuple[int, int, int, int]] = {}
    for i, nid in enumerate(node_ids):
        x0 = pad_x
        y0 = pad_y + i * (box_h + gap_y)
        x1 = x0 + box_w
        y1 = y0 + box_h
        positions[nid] = (x0, y0, x1, y1)
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=10,
            fill=(238, 242, 255),
            outline=(55, 48, 163),
            width=2,
        )
        label = structured.nodes[nid][:42]
        draw.text(((x0 + x1) // 2, (y0 + y1) // 2), label, fill=(30, 27, 75), font=font_bold, anchor="mm")

    cx = width // 2
    for s, d in structured.edges:
        if s not in positions or d not in positions:
            continue
        _sx0, sy0, _sx1, sy1 = positions[s]
        _dx0, dy0, _dx1, dy1 = positions[d]
        if dy0 >= sy1:
            draw.line([(cx, sy1), (cx, dy0 - 2)], fill=(79, 70, 229), width=3)
            draw.polygon([(cx, dy0), (cx - 7, dy0 - 11), (cx + 7, dy0 - 11)], fill=(79, 70, 229))
        else:
            # Back/jump edge drawn cleanly on the right margin
            rx = pad_x + box_w + 30
            sy_mid = (sy0 + sy1) // 2
            dy_mid = (dy0 + dy1) // 2
            draw.line([(pad_x + box_w, sy_mid), (rx, sy_mid), (rx, dy_mid), (pad_x + box_w, dy_mid)], fill=(107, 114, 128), width=2)

    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class DiagramRenderer:
    """Renders Mermaid specs with content-hash caching and safe renderer priority."""

    def __init__(self, *, timeout_seconds: float = DEFAULT_RENDER_TIMEOUT_SECONDS) -> None:
        self.timeout_seconds = timeout_seconds
        self._cache: dict[str, DiagramRenderResult] = {}

    def render(self, spec: str, *, title: str = "Diagram") -> DiagramRenderResult:
        cache_key = compute_diagram_hash(spec)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return DiagramRenderResult(
                cache_key=cache_key,
                png_bytes=cached.png_bytes,
                width_px=cached.width_px,
                height_px=cached.height_px,
                renderer_used="cache",
                fallback_text=cached.fallback_text,
                warnings=list(cached.warnings),
            )

        warnings: list[str] = []
        valid, err = validate_mermaid_spec(spec)
        if not valid:
            res = DiagramRenderResult(
                cache_key=cache_key,
                png_bytes=None,
                width_px=None,
                height_px=None,
                renderer_used="text_fallback",
                fallback_text=f"Diagram ({title}) could not be rendered: {err}",
                warnings=[err or "invalid_syntax"],
            )
            self._cache[cache_key] = res
            return res

        structured = parse_structured_spec(spec)
        fallback_text = _build_text_fallback(title, spec, structured)

        # Priority 1: Mermaid CLI (mmdc)
        png = _render_via_mmdc(spec, timeout_seconds=self.timeout_seconds)
        renderer = "mmdc"

        # Priority 2: Graphviz (for supported flowchart/graph specs)
        if png is None and structured is not None:
            png = _render_via_graphviz(structured, timeout_seconds=self.timeout_seconds)
            renderer = "graphviz"

        # Priority 3: Pillow fallback strictly for predefined validated layouts
        if png is None and structured is not None:
            try:
                png = _render_pillow_fallback(structured)
                renderer = "pillow_fallback"
            except Exception as exc:
                warnings.append(f"pillow_fallback_failed:{type(exc).__name__}")
                png = None

        if png is not None:
            with Image.open(BytesIO(png)) as im:
                w, h = im.size
            res = DiagramRenderResult(
                cache_key=cache_key,
                png_bytes=png,
                width_px=w,
                height_px=h,
                renderer_used=renderer,
                fallback_text=fallback_text,
                warnings=warnings,
            )
        else:
            warnings.append("no_renderer_available_for_syntax")
            res = DiagramRenderResult(
                cache_key=cache_key,
                png_bytes=None,
                width_px=None,
                height_px=None,
                renderer_used="text_fallback",
                fallback_text=fallback_text,
                warnings=warnings,
            )

        self._cache[cache_key] = res
        return res
