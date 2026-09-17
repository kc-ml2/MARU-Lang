# OCR pilot — single-sample runtime verified

`maru admin extract-file ... --ocr` first parses normally. Only PDF results marked
needs_ocr are retried using local PP-OCRv5 Korean. Formula OCR and VLM remain off.
Models must be prepared at `<filesystem.root>/cache/models` before execution:

```sh
KORDOC_MODEL_CACHE=/absolute/maru-root/cache/models \
  node /parser/node_modules/kordoc/dist/cli.js check-ocr-models
```

The preparation command downloads models and verifies their SHA-256. Extraction
runs with KORDOC_OFFLINE=1 and an explicit model cache path. Installed pilot
versions: kordoc 4.14.0, onnxruntime-node 1.24.3, sharp 0.35.0, @hyzyla/pdfium 2.1.13.
With npm --omit=optional, sharp's platform packages must be installed explicitly
(on this Linux x64 host: @img/sharp-linux-x64 0.35.0 and
@img/sharp-libvips-linux-x64 1.3.1). Models and dependencies are not in Docker yet.

OCR options and model-file hashes participate in the cache key. Failed OCR does
not publish a new source pointer. Search result extraction metadata distinguishes
ocr_enabled results; recognition accuracy is not guaranteed. Existing execution
limits apply, so large documents may time out.

Current validation: upgrading PDFium from 2.1.0 to exactly 2.1.13 resolved the
sample failure. kordoc calls page.getOriginalSize(), available in 2.1.13. Offline
OCR returned 479 UTF-8 bytes in about 1.1 seconds and search mapped a recognized
Korean term back to the original PDF. Warnings included OCR_APPLIED and OCR_LOW_CONF;
this verifies execution, not recognition accuracy. ocr_low_confidence is exposed
in extraction metadata. Dependency versions now participate in cache keys.
Standalone image OCR remains blocked pending separate validation. No bulk OCR run.
