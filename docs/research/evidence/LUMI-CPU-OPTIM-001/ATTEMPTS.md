# Quantized CPU research — attempts

Run 46453142078: publisher GGUF and runtime archive verified, server started and protected endpoints rejected unauthenticated requests. Failed tokenizer parity before generation.

Run 46463404973: all nine plain-text probe sequences exactly matched the reference. Special-token parsing differed on the literal Dagbani probe containing </s>: the GGUF runtime interprets it as token 128247 when special parsing is enabled; ordinary text tokenization matches. The complete diagnostic is retained. This does not establish universal tokenizer equivalence. Full rendered chat template parity remains mandatory.

The second run stopped at missing Jinja2 before any benchmark generation. Pin Jinja2 for the next attempt. No measured accuracy, latency or throughput yet; no production qualification.
