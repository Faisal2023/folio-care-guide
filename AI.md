# Model and development disclosure

The project was implemented with OpenAI Codex assistance, including architecture, code, fixture generation, test execution, debugging, documentation and a scripted Chromium walkthrough. The human submitter should review the implementation, reproduce the results and describe personal contributions accurately.

## Runtime AI

There is no generative prompt, remote LLM request or API key for inference. Tesseract performs English OCR. MiniLM is a sentence encoder. The [Xenova quantized export](https://huggingface.co/Xenova/all-MiniLM-L6-v2) of [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) runs via ONNX Runtime. The model and tokenizer downloads are checked against [SHA-256 digests](checksums). Review upstream licenses, including PyMuPDF's AGPL/commercial licensing, before distribution or proprietary use.

[The alias list and model inputs](intelligence.py) define behavior. Example label inputs include “supplier”, “invoice number” and “sales tax”. Exact aliases take precedence. A short unknown colon-separated label such as “vendor company” is matched to the closest label by masked mean pooling, L2 normalization and cosine similarity. A score above 0.76 allows the source value through with a review warning. This threshold is heuristic and does not represent a probability. Conflicting field values become null. The model never generates invoice amounts. Line items use column names and text patterns. OCR results always require checking. Manual confirmation clears extraction warnings and reruns arithmetic checks.

## Development request

The user provided a five-day AI engineer assignment and asked for a fully functional production-ready document intelligence system with step-by-step instructions. The requested scope included PDF/image/spreadsheet ingestion, AI extraction, validation, PDF-to-PDF and PDF-to-Excel verification, REST APIs, search, React, tests, measured evaluation and a recorded walkthrough. The follow-up requested per-user security, concurrent load testing, a 1,000-page scan test and updated deployment instructions. Codex implemented and tested those changes. No private financial dataset was supplied. All examples are synthetic.
