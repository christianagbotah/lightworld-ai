# Lightworld AI (working title)

Ghana-first AI research and commercial platform by Lightworld Technologies Ltd.
Our goal is to build a measurable Ghana-specialized, commercially deployable model and a multimodal product, progressively reducing reliance on external model providers.

This is an engineering foundation, not a trained model or production service.

## Start here
- [Architecture and guardrails](docs/ARCHITECTURE.md)
- [Execution backlog](docs/EXECUTION_BACKLOG.md)
- [Execution checkpoint](docs/CHECKPOINT.md)
- [Implementation brief for Z.ai](docs/IMPLEMENTATION_BRIEF.md)

Run the initial dependency-free test suite:
```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

No real customer records, credentials, copyrighted corpora, model weights or large datasets belong in Git. Model and data licenses must be reviewed before commercial use. No paid services or production deployments are authorized by this bootstrap.
