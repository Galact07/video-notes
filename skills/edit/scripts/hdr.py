"""
HDR -> SDR handling (iPhone records HLG / Dolby Vision 8.4 by default; some cameras record HDR10/PQ).

Without tone mapping, HDR clips look grey and washed-out in an SDR (Instagram) edit.
  is_hdr(path)    -> "hlg" | "pq" | None     (from the stream's colour metadata; cached)
  vf(path)        -> "" or a filter chain (ends with a comma) to put FIRST in any -vf / filter graph for that file
Dolby Vision on iPhone has an HLG base layer, which is what ffmpeg decodes - handled as "hlg".
"""
import json
import subprocess
from functools import lru_cache
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
FP = "ffprobe"


@lru_cache(maxsize=256)
def is_hdr(path):
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=color_transfer,color_primaries,color_space", "-of", "json", str(path)],
                       capture_output=True, text=True)
    try:
        s = json.loads(r.stdout)["streams"][0]
    except Exception:
        return None
    trc = (s.get("color_transfer") or "").lower()
    if trc == "arib-std-b67":
        return "hlg"
    if trc == "smpte2084":
        return "pq"
    return None


# HLG/PQ (bt2020) -> linear light -> tone map -> bt709 SDR. mobius:0.5 is linear (exact) up to ~reference white and
# rolls off only real HDR highlights (sky, lamps). Tested: error 1.8 vs hable 18.9 (hable darkened the whole picture).
# npl: nominal peak luminance used to scale linear light; 203 nits is the HLG/PQ reference white.
_CHAIN = {
    "hlg": "zscale=tin=arib-std-b67:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=203,format=gbrpf32le,"
           "zscale=p=bt709,tonemap=tonemap=mobius:param=0.5:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,",
    "pq": "zscale=tin=smpte2084:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=203,format=gbrpf32le,"
          "zscale=p=bt709,tonemap=tonemap=mobius:param=0.5:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,",
}


def vf(path):
    kind = is_hdr(str(path))
    return _CHAIN[kind] if kind else ""
