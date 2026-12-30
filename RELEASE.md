# Pennant · Portfolio release 1.0.2

This release packages the existing ranking system with a shorter [project overview](README.md), [offline case study](portfolio/index.html), [one-page PDF](portfolio/case-study.pdf), [captioned demo](portfolio/demo.mp4), diagrams and [interview notes](INTERVIEW.md). Version 1.0.2 is the portfolio package version. The scoring model remains `49537c2c4d9a47e0`, run `2a99bd35e644b496`. Training inputs, rankings, deployment defaults and stored accounts are unchanged.

## Pick a format

- **Interview or application** — Share the PDF or video. For the interactive case study, keep the media and both SVGs beside `index.html`. The portfolio-only ZIP is designed for this use.
- **GitHub** — Extract the source ZIP into a clean directory. The project overview, technical notes, relative links, original data credits, model artifacts and CI workflows belong together. Use the short description and topics in [Interview preparation](INTERVIEW.md).
- **Local application** — Follow the [quick start](README.md#try-it-locally). Keep the original replay and optimized model results separate when presenting. The first uses the original September rankings. The optimized models are in Model lab.

## Reproduce the checks

1. Use the [Windows verification commands](README.md#verify-the-release) in a fresh copy. The isolated rebuild also checks the portfolio against the per-member predictions and cancellation dates. Run `python -B portfolio/check.py` for the shorter evidence and file check.
2. On Linux with Docker Compose, run `python3 -B container_checks.py` and `python3 -B scale_checks.py`. These create disposable stacks and test scoring, duplicate submissions, shared state, failover and rollback. See the [release verification guide](DEPLOYMENT.md#release-verification).
3. To use the optional prebuilt Linux image locally, load it with `docker load -i pennant-phase21-tested.tar.gz`, set `PENNANT_REVISION=phase21-tested` in the environment and follow [the Docker instructions](DEPLOYMENT.md). Use `docker compose up -d --no-build --wait` after preparing credentials. The proxy and database definitions are supplied in the source ZIP.
4. Compare file hashes to the release folder’s `SHA256SUMS.txt` using `Get-FileHash` or `sha256sum`. Run `sha256sum -c SHA256SUMS.txt` from that folder with all files present.

## Publication and deployment

The local bundle is ready for review. No GitHub release, public hosting, external notification or customer campaign is part of this build. The project has no assumed public repository URL or project-wide open-source license. Dataset credit and third-party notices remain in the source.

Before any public rollout, choose the destination, review access and publishing terms, and configure the protected production environment. Keep tokens, account files, generated databases under `data/phase14` and `data/phase15`, backups and private logs out of source control. Verify hosted readiness, routing, alerts, backup restoration and rollback in that environment. The scale rehearsal uses one database and cannot establish database high availability.

## Interpretation

The comparison uses fictional data and overlapping subscriber histories. The September replay is retrospective. Neither the ranking results nor the synthetic experiments establish a causal reduction in churn. The next useful evaluation is a fresh time period followed by a randomized outreach study.
