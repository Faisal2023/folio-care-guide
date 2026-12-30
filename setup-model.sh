#!/bin/sh
set -eu
mkdir -p model
for file in tokenizer.json onnx/model_quantized.onnx; do
 curl --retry 3 -fsSL "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/main/$file" -o "model/${file##*/}"
done
sha256sum -c checksums
