# Pennant · Portfolio release 1.0.2

This release packages the existing ranking system with a shorter [project overview](README.md), [offline case study](portfolio/index.html), [one-page PDF](portfolio/case-study.pdf), [captioned demo](portfolio/demo.mp4), diagrams and [interview notes](INTERVIEW.md). Version 1.0.2 is the portfolio package version. The scoring model remains `49537c2c4d9a47e0`, run `2a99bd35e644b496`. Training inputs, rankings, deployment defaults and stored accounts are unchanged.

## Pick a format

- **Interview or application** — Share the PDF or video. For the interactive case study, keep the media and both SVGs beside `index.html`. The portfolio-only ZIP is designed for this use.
- **GitHub** — Extract the source ZIP into a clean directory. The project overview, technical notes, relative links, original data credits, model artifacts and CI workflows belong together. Use the short description and topics in [Interview preparation](INTERVIEW.md).
- **Local application** — Follow the [quick start](README.md#try-it-locally). Keep the original replay and optimized model results separate when presenting. The first uses the original September rankings. The optimized models are in Model lab.

## Reproduce the checks

1. Use the [Windows verification commands](README.md#verify-the-release) in a fresh copy. The isolated rebuild also checks the portfolio against the per-member predictions and cancellation dates. Run `python -B portfolio/check.py` for the shorter evidence and file check.
2. On Linux with Docker Compose, run `python3 -B container_checks.py` and `python3 -B scale_checks.py`. These create disposable stacks and test scoring, duplicate submissions, shared state, failover and rollback. See the [release verification guide](DEPLOYMENT.md#release-verification).
3. To run the container, build from the included Dockerfile and follow [the Docker instructions](DEPLOYMENT.md). The repository also includes the proxy and database configuration.
4. Download the [portfolio ZIP and checksums](https://github.com/mahajansahil026/pennant-retention/releases/tag/v1.0.2) into one directory. Compare `Get-FileHash pennant-portfolio.zip` with `SHA256SUMS.txt` or use `sha256sum -c SHA256SUMS.txt`.

## Publication and deployment

The [public case study](https://mahajansahil026.github.io/pennant-retention/) runs entirely in the browser. It includes the same six files as the offline portfolio. GitHub serves these from the `gh-pages` branch. The [source repository](https://github.com/mahajansahil026/pennant-retention) includes the code, data, trained models, tests and documentation. Dataset credit and third-party notices remain in the source. No project-wide open-source license has been added.

The [Render demo](https://pennant-retention.onrender.com/) runs application revision [c12502e](https://github.com/mahajansahil026/pennant-retention/commit/c12502e) with sign-in required. The free service uses temporary storage. See the [live checks](VERIFICATION.md#render-demo) for scope and limitations. Credentials, runtime databases, audit logs and backups stay outside the repository. Deployments are manual.

## Interpretation

The comparison uses fictional data and overlapping subscriber histories. The September replay is retrospective. Neither the ranking results nor the synthetic experiments establish a causal reduction in churn. The next useful evaluation is a fresh time period followed by a randomized outreach study.
