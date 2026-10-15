"""Command line: python cli.py <youtube-url-or-video-file> [--pptx] [--language Hindi]"""

import argparse
import os
import sys

from videonotes import pipeline


def main():
    ap = argparse.ArgumentParser(description="Turn a video into structured study notes (PDF).")
    ap.add_argument("source", help="YouTube (or other yt-dlp supported) link, or a local video file")
    ap.add_argument("--out", default="jobs/cli", help="working/output folder")
    ap.add_argument("--language", default="English", help="language to write the notes in")
    ap.add_argument("--pptx", action="store_true", help="also make a PowerPoint deck")
    args = ap.parse_args()

    is_file = os.path.exists(args.source)
    result = pipeline.run(url=None if is_file else args.source, file=args.source if is_file else None,
                          workdir=args.out, language=args.language, pptx=args.pptx)
    print("\nPDF:  ", os.path.abspath(result["pdf"]))
    if "pptx" in result:
        print("PPTX: ", os.path.abspath(result["pptx"]))


if __name__ == "__main__":
    sys.exit(main())
