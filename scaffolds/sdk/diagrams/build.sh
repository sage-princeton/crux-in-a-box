#!/usr/bin/env bash
# Purpose: Render the standalone TikZ research figures as PDFs and PNGs.
# Inputs: Optional figure filenames, such as 01-harness.tex. Defaults to every figure.
# Outputs: A one-page PDF and a PNG preview per successfully built figure.
# Side effects: Writes intermediates to build/ and publications to pdf/ and png/.

set -euo pipefail
cd "$(dirname "$0")"
if [[ -d /Library/TeX/texbin ]]; then
  export PATH="/Library/TeX/texbin:$PATH"
fi
for tool in latexmk pdflatex gs; do
  if ! command -v "$tool" >/dev/null; then
    echo "Missing $tool. Install TeX Live with TikZ, standalone, Latin Modern, latexmk and Ghostscript." >&2
    exit 1
  fi
done

mkdir -p build pdf png
figures=("$@")
if [[ $# -eq 0 ]]; then
  figures=(*.tex)
fi
for tex in "${figures[@]}"; do
  name=${tex%.tex}
  if ! latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build "$tex" >"build/$name.stdout" 2>&1; then
    tail -40 "build/$name.stdout" >&2
    exit 1
  fi
  gs -q -dBATCH -dNOPAUSE -sDEVICE=png16m -r155 -dTextAlphaBits=4 -dGraphicsAlphaBits=4 \
    -o "png/$name.png" "build/$name.pdf"
  cp "build/$name.pdf" "pdf/$name.pdf"
  echo "Built $name"
done
