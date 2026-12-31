"""LibreOffice headless converter for legacy .ppt files and slide diagram rendering."""

import shutil
import subprocess
import tempfile
from pathlib import Path

MAC_LIBREOFFICE_PATH = "/Applications/LibreOffice.app/Contents/MacOS/soffice"


class LibreOfficeError(RuntimeError):
    """Raised when LibreOffice is missing, times out, or fails to convert a file."""


def find_libreoffice() -> str | None:
    """Return path to `soffice` / `libreoffice` binary if installed."""
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    if Path(MAC_LIBREOFFICE_PATH).is_file():
        return MAC_LIBREOFFICE_PATH
    return None


def _run_soffice_convert(
    input_path: Path,
    *,
    target_format: str,
    out_dir: Path,
    timeout_s: int = 120,
) -> Path:
    soffice = find_libreoffice()
    if not soffice:
        raise LibreOfficeError(
            "LibreOffice ('soffice') is not installed. "
            "Install it with `brew install --cask libreoffice`."
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="prepnexus_lo_profile_") as profile_dir:
        profile_uri = Path(profile_dir).resolve().as_uri()
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--norestore",
            "--convert-to",
            target_format,
            "--outdir",
            str(out_dir),
            str(input_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LibreOfficeError(
                f"LibreOffice conversion timed out after {timeout_s}s for '{input_path.name}'."
            ) from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise LibreOfficeError(
            f"LibreOffice failed (exit {proc.returncode}) converting '{input_path.name}': {err}"
        )

    expected = out_dir / f"{input_path.stem}.{target_format}"
    if not expected.is_file():
        raise LibreOfficeError(
            f"LibreOffice exited cleanly but did not produce '{expected}'."
        )
    return expected


def convert_ppt_to_pptx(
    ppt_path: str | Path,
    out_dir: str | Path,
    *,
    timeout_s: int = 120,
) -> Path:
    """Convert a legacy binary .ppt presentation into .pptx using LibreOffice."""
    return _run_soffice_convert(
        Path(ppt_path),
        target_format="pptx",
        out_dir=Path(out_dir),
        timeout_s=timeout_s,
    )


def render_presentation_slides(
    presentation_path: str | Path,
    *,
    slide_numbers: set[int] | None = None,
    dpi: int = 150,
    timeout_s: int = 120,
) -> dict[int, tuple[bytes, int, int]]:
    """Render selected (or all) slides of a PPT/PPTX to PNG bytes via LibreOffice + PyMuPDF.

    Returns a mapping `{1-based slide_number: (png_bytes, width_px, height_px)}`.
    """
    import pymupdf

    src = Path(presentation_path)
    rendered: dict[int, tuple[bytes, int, int]] = {}
    with tempfile.TemporaryDirectory(prefix="prepnexus_slides_pdf_") as tmp_dir:
        pdf_path = _run_soffice_convert(
            src,
            target_format="pdf",
            out_dir=Path(tmp_dir),
            timeout_s=timeout_s,
        )
        scale = dpi / 72.0
        matrix = pymupdf.Matrix(scale, scale)
        with pymupdf.open(str(pdf_path)) as pdf_doc:
            for idx, page in enumerate(pdf_doc):
                snum = idx + 1
                if slide_numbers is not None and snum not in slide_numbers:
                    continue
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                rendered[snum] = (pix.tobytes("png"), pix.width, pix.height)
    return rendered
