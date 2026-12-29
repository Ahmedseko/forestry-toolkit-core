# Use of generative AI

**Most of this plugin, including code, tests, translations and documentation, was generated with AI coding
assistants** under the direction of the maintainer, Ahmed Seko. This file states that plainly so that users,
contributors, reviewers and funders can judge the work.

## What was used

| Tool | Model | Period | Work |
| --- | --- | --- | --- |
| Claude Code | Claude Opus 5.6 | December 2026 | audit of the two reference projects, plugin architecture, most modules, tests, Indonesian translation, documentation |
| Claude Code subagents | Claude Opus 5.6 | December 2026 | separate tool groups (inventory, fire, remote sensing, terrain, drone, monitoring, roads, quality control, scan digitizing) |
| Codex | GPT-6.3 (gpt-6.3-astra) | 27 December 2026 | safety review and hardening of the assistant and MCP layer, GPX import, GeoAI module, DEM unit handling, packaging script |
| Claude Code | Claude Sonnet 5.6 | 27 December 2026 onwards | completion, review, testing and documentation |
| Claude Code | Claude Sonnet 5.6 | 28 and 29 December 2026 | assistant and MCP upgrade, RustGIS and GeoLibre plugins, GUI checks, screenshots, gallery cards, evidence notes |
| OpenAI Codex | GPT-6 | 27 December 2026 | report isolation, raster cancellation, desktop and STAC checks, CI, package audit and release documentation |

The maintainer chose the scope and the specification. AI output was run and tested by the assistants; **a human
line-by-line review has not been completed**, and no independent security audit has been made. Test results show
that code does what the tests check, not that results are fit for a particular forest or decision.

Commits made by an AI assistant carry a `Co-Authored-By` line and a short note on how the assistant helped.

The README banner was adapted with OpenAI ImageGen from the maintainer’s artwork with permission.
The panel screenshots are actual QGIS captures. None of these images ships in the plugin ZIP.

## Reference projects

Ideas and some methods come from two earlier projects of the maintainer: Forestry Toolkit for ArcGIS Pro (MIT,
written with AI help) and LandTree Analyzer (no licence file). See [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Grant applications: a conflict to resolve before applying

The maintainer intends to prepare this project for international funding. As of 20 October 2026 the generative AI
policy of NLnet (version 2.0) states, for grant-funded work: *"It is not allowed to use generative AI for producing
artefacts of any kind, including code, design, and documentation"*, forbids generative AI in proposals and
interview answers, and requires applicants to **disclose when a proposal builds on an existing codebase that
already contains a significant amount of AI-generated code**. This repository does. Recommended per-commit
disclosure of model, version and a short description is followed here.

Consequences:

* Work done in this state cannot be claimed as grant-funded work under that policy, and funded work must be done
  without generative AI.
* Any application must disclose the content of this file. Whether such a codebase is acceptable has to be asked of
  the funder before applying.
* NLnet's GeoCommons call (first call opens 3 January 2027, deadline 3 March 2027 12:00 CET) states that AI-related
  projects are out of scope unless they have more than a million users. The assistant and MCP features are
  optional, but the project must be described truthfully.
* The proposal text and answers to the funder must be written by the applicant without AI.

Read the policy and the call text again before applying; they change. Sources: <https://nlnet.nl/foundation/policies/generativeAI/2.0/> and
<https://nlnet.nl/geocommons/>.
